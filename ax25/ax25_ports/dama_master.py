"""
DAMA master: poll scheduler (PLAN_PROTOKOLL P11a; DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md 8.4, N14/N21 answers 22-24:
channel use estimated from bytes/baud + TXD + tail by default, hardware feedback where there is one)

Tk-free model, no device and no thread of its own (like port_group.py / dama_slave.py). This step only decides
who is polled when; the port hook (P11b) sends the frames. Nothing changes on air yet.

Algorithm as TNN l2dama.c, with the changes of 8.4 ("Master (X8b)"):
- the users (links) in ORDER OF ARRIVAL; one user per step: with data from us -> our I frames (P in the last),
  without -> RR command with P. The window of a user closes at once with his final (F) answer, else after
  tout_s of SILENCE (the timer runs only while the channel is free: end of our own estimated airtime + tout_s).
- empty polls age the user: poll interval 1, 2, ... max_prio s; after idle_after_s without data both ways only
  every idle_poll_s. Data (either way) brings him back to 0 (polled in every round).
- n2 polls without an answer -> the link is dropped (TNN: N2 halved on DAMA ports, here the caller's value).
  A user without answer is due again in the next round; every unanswered poll counts to n2 (8.4).
- multi connect: per station (call without SSID check: the full call) one link per round.
- pause for new connects: every pause_every_s one silent window of tout_s (stations send SABM by CSMA).
- users that poll by themselves (command with P while not polled) are counted; max_poll_violations > 0 ->
  'drop' after that many (0 = only count).
- statistics per round (cycle time last/avg/max) and a poll load estimate: share of channel time used by EMPTY
  polls (§3.0: 10 idle users at 15 s on 1200 Bd ~ 57 % without aging -> the reason aging is a must).
"""
import logging
import time
from collections import OrderedDict, deque

from ax25.ax25_l3.eax_config import dama_master_wanted
from ax25.ax25_ports.dama_slave import dama_conn_key, dama_frame_key
from ax25.ax25_ports import port_events
from cfg.log_helpers import log_throttled
from ax25.ax25_ports.dama_const import DAMA_MASTER_DEFAULTS, DAMA_MASTER_RANGES  # noqa: F401 (R60)

logger = logging.getLogger(__name__)

_LIMITS = DAMA_MASTER_RANGES
RANGES = _LIMITS     # public: cfg/schema reads the limits from here (one source, DEV-Config SC2)
EVENTS_MAX = 500
DAMA_TX_DONE_GRACE_S = 10.0     # real TX end expected (6PACK) but never reported: the window closes this much later
USER_STATES = ('wartet', 'gepollt', 'sendet', 'inaktiv', 'getrennt')


def normalize_dama_master_cfg(cfg) -> dict:
    """ never raises; numbers clamped to the TNN ranges """
    out = dict(DAMA_MASTER_DEFAULTS)
    cfg = cfg if isinstance(cfg, dict) else {}
    for key, default in DAMA_MASTER_DEFAULTS.items():
        value = cfg.get(key, default)
        if isinstance(default, bool):
            out[key] = value if isinstance(value, bool) else default
            continue
        if isinstance(value, bool):
            value = default
        try:
            value = type(default)(value)
        except (TypeError, ValueError):
            value = default
        if value != value:      # NaN
            value = default
        low, high = _LIMITS[key]
        out[key] = min(high, max(low, value))
    return out


class DamaUser:
    """ one link (uid) of a station (call) """
    __slots__ = ('uid', 'call', 'state', 'empty_polls', 'next_poll_at', 'tries', 'polls', 'frames_rx', 'frames_tx',
                 'bytes_rx', 'bytes_tx', 'violations', 'last_activity', 'arrived', 'had_data')

    def __init__(self, uid, call, now):
        self.uid = uid
        self.call = call
        self.state = 'wartet'
        self.empty_polls = 0
        self.next_poll_at = now
        self.tries = 0
        self.polls = 0
        self.frames_rx = self.frames_tx = self.bytes_rx = self.bytes_tx = 0
        self.violations = 0
        self.last_activity = now
        self.arrived = now
        self.had_data = False           # data either way in the current window

    def as_dict(self, now):
        return dict(uid=self.uid, call=self.call, state=self.state, prio=self.empty_polls,
                    next_poll_in_s=round(max(0.0, self.next_poll_at - now), 1), tries=self.tries, polls=self.polls,
                    frames_rx=self.frames_rx, frames_tx=self.frames_tx, bytes_rx=self.bytes_rx, bytes_tx=self.bytes_tx,
                    violations=self.violations, active_s=round(now - self.last_activity, 1))


class DamaMaster:
    def __init__(self, cfg=None, clock=time.monotonic):
        self._clock = clock
        self.cfg = normalize_dama_master_cfg(cfg)
        self.users = OrderedDict()      # uid -> DamaUser, order of arrival
        self.current = None             # uid whose window is open
        self._deadline = 0.0            # window closes (timeout) at
        self._busy_until = 0.0          # channel busy (our TX estimate or heard traffic) until
        self._served = set()            # calls served in this round (multi connect)
        self._last_index = -1
        self.cycle_no = 0
        self._cycle_start = clock()
        self.cycle_times = deque(maxlen=100)
        # real end of our transmission (6PACK TX counter, P10): the window timeout counts from there
        self.tx_feedback = False
        self._tx_wait = False
        self._est_end = 0.0
        self._heard_until = 0.0
        self.tx_end_err = deque(maxlen=50)     # real minus estimated end of our transmissions, s
        self._next_pause = clock() + self.cfg['dama_pause_every_s'] if self.cfg['dama_pause_every_s'] else None
        self.paused = False             # sysop: master paused (no polls)
        self.events = deque(maxlen=EVENTS_MAX)
        self._poll_airtime_s = 0.0      # last estimated airtime of an empty poll (for the load estimate)

    def set_cfg(self, cfg):
        self.cfg = normalize_dama_master_cfg(cfg)

    AUDIT_KINDS = ('violation', 'drop')   # B28: also into the audit window (audit set by the port)
    audit = None                    # callable(kind, text) or None

    def _event(self, now, kind, call='', detail=''):
        self.events.append((now, kind, call, detail))
        # violation: only the first of a station (one sending without poll per frame would fill the ring)
        if kind in self.AUDIT_KINDS and self.audit is not None and (kind != 'violation' or detail == '1'):
            try:
                self.audit('dama_' + kind, f'{call} {detail}'.strip())
            except Exception:       # noqa: BLE001  the poll cycle never dies on its audit note
                pass

    # ---- links
    def add_link(self, uid, call, now=None):
        now = self._clock() if now is None else now
        if uid not in self.users:
            self.users[uid] = DamaUser(uid, str(call).upper(), now)
            self._event(now, 'join', call, uid)

    def remove_link(self, uid, now=None):
        now = self._clock() if now is None else now
        user = self.users.pop(uid, None)
        if user is not None:
            self._event(now, 'leave', user.call, uid)
        if self.current == uid:
            self.current = None

    # ---- channel
    def channel_busy(self, until):
        """ our own TX (estimate) or traffic heard: the silence timer runs only after it """
        self._busy_until = max(self._busy_until, until)
        if self.current is not None:
            self._deadline = max(self._deadline, until + self.cfg['dama_tout_s'])

    def heard(self, now=None):
        """ a frame heard on the channel: the next poll only after dama_tout_s of silence (TNN DAMA-Tout; also
            after a final: frames may still follow, DEV-AX25 review P11b answer 2) """
        now = self._clock() if now is None else now
        self.channel_busy(now)
        self._heard_until = now + self.cfg['dama_tout_s']
        self._busy_until = max(self._busy_until, self._heard_until)

    def tx_done(self, now=None):
        """ the TNC reports the real end of our transmission (6PACK TX counter, P10). It replaces the airtime
            estimate: the next step and the window timeout (dama_tout_s) count from here. Without it (TNC never
            reports) the window closes DAMA_TX_DONE_GRACE_S after the estimate. """
        now = self._clock() if now is None else now
        if not self._tx_wait:
            return
        self._tx_wait = False
        self.tx_end_err.append(now - self._est_end)
        self._busy_until = max(now, self._heard_until)
        if self.current is not None:
            self._deadline = now + self.cfg['dama_tout_s']

    def _interval(self, user, now):
        if now - user.last_activity >= self.cfg['dama_idle_after_s']:
            return self.cfg['dama_idle_poll_s']
        return float(min(user.empty_polls, self.cfg['dama_max_prio']))

    # ---- scheduler
    def next_step(self, has_data=lambda uid: False, now=None):
        """ what to send now: None (wait), ('pause', seconds) or ('poll', uid, with_data).
            The caller sends the frames, then calls polled(uid, airtime_s). Timeouts are handled here. """
        now = self._clock() if now is None else now
        drops = self._check_timeout(now)
        if drops:
            return ('drop', drops[0])
        if self.paused or self.current is not None or now < self._busy_until:
            return None
        if self._next_pause is not None and now >= self._next_pause:
            # keep the rhythm (the pause waits for an open window), but never a backlog of pauses
            self._next_pause = max(self._next_pause + self.cfg['dama_pause_every_s'], now + self.cfg['dama_tout_s'])
            self._busy_until = now + self.cfg['dama_tout_s']
            self._event(now, 'pause', '', f"{self.cfg['dama_tout_s']:.1f} s")
            return ('pause', self.cfg['dama_tout_s'])
        user = self._pick(now, has_data)
        if user is None:
            return None
        return ('poll', user.uid, bool(has_data(user.uid)))

    def _pick(self, now, has_data):
        """ round robin in order of arrival; a round ends at the end of the list (TNN: end of the table) """
        uids = list(self.users)
        if not uids:
            return None

        def due(user):
            return has_data(user.uid) or user.next_poll_at <= now

        def free(user):
            return not (self.cfg['dama_mc_rotation'] and user.call in self._served)

        for index in range(self._last_index + 1, len(uids)):
            user = self.users[uids[index]]
            if free(user) and due(user):
                self._last_index = index
                return user
        if not any(due(self.users[uid]) for uid in uids):
            return None         # nobody due: the round goes on (no empty rounds)
        self._new_round(now)
        for index, uid in enumerate(uids):
            user = self.users[uid]
            if free(user) and due(user):
                self._last_index = index
                return user
        return None

    def _new_round(self, now):
        self._served = set()
        self._last_index = -1
        self.cycle_no += 1
        self.cycle_times.append(now - self._cycle_start)
        self._cycle_start = now
        self._event(now, 'cycle_end', '', f"{self.cycle_times[-1]:.1f} s")

    def polled(self, uid, airtime_s=0.0, frames=1, nbytes=0, with_data=False, now=None):
        """ the caller has sent the poll (or our I frames with P) to uid; airtime_s: its estimate """
        now = self._clock() if now is None else now
        user = self.users.get(uid)
        if user is None:
            return
        user.state = 'gepollt'
        user.polls += 1
        user.frames_tx += frames
        user.bytes_tx += nbytes
        user.had_data = bool(with_data)
        if with_data:
            user.last_activity = now
        elif airtime_s:
            self._poll_airtime_s = airtime_s
        self._served.add(user.call)
        self.current = uid
        self._busy_until = max(self._busy_until, now + airtime_s)
        self._deadline = now + airtime_s + self.cfg['dama_tout_s']
        if self.tx_feedback:
            self._tx_wait = True
            self._est_end = now + airtime_s
            self._deadline += DAMA_TX_DONE_GRACE_S
        self._event(now, 'poll', user.call, f"{'I' if with_data else 'RR'} {frames}")

    def rx(self, uid, final=False, poll=False, info_frames=0, nbytes=0, now=None):
        """ a frame of one of our links. final: response with F (answer to our poll); poll: command with P (the user
            polls by himself while not polled: counted). Returns 'drop' when the violations exceed the limit. """
        now = self._clock() if now is None else now
        user = self.users.get(uid)
        if user is None:
            return None
        user.frames_rx += 1
        user.bytes_rx += nbytes
        if info_frames:
            user.last_activity = now
            user.had_data = True
            user.state = 'sendet'
            if self.current != uid:
                # his frames after the final (one burst) or unasked: active, polled in the next round
                user.empty_polls = 0
                user.next_poll_at = min(user.next_poll_at, now)
        if poll and self.current != uid:
            user.violations += 1
            self._event(now, 'violation', user.call, f'{user.violations}')
            limit = self.cfg['dama_max_poll_violations']
            if limit and user.violations >= limit:
                self._event(now, 'drop', user.call, 'polls by itself')
                return 'drop'
        if final and self.current == uid:
            self._answer(user, now)
        return None

    def _answer(self, user, now):
        user.tries = 0
        user.empty_polls = 0 if user.had_data else user.empty_polls + 1
        user.next_poll_at = now + self._interval(user, now)
        user.state = 'inaktiv' if now - user.last_activity >= self.cfg['dama_idle_after_s'] else 'wartet'
        self._event(now, 'answer', user.call, f'next in {user.next_poll_at - now:.0f} s')
        self.current = None

    def _check_timeout(self, now):
        if self.current is None or now < self._deadline:
            return []
        user = self.users.get(self.current)
        self.current = None
        if user is None:
            return []
        user.tries += 1
        self._event(now, 'timeout', user.call, f'{user.tries}/{self.cfg["dama_n2"]}')
        if user.tries >= self.cfg['dama_n2']:
            user.state = 'getrennt'
            self._event(now, 'drop', user.call, 'no answer')
            return [user.uid]
        user.state = 'wartet'
        user.next_poll_at = now        # due again in the next round (counts to n2)
        self._served.discard(user.call)
        return []

    # ---- diagnosis
    def poll_load(self, now=None) -> float:
        """ estimated share of channel time for EMPTY polls (+ answer, about the same size) """
        now = self._clock() if now is None else now
        if not self._poll_airtime_s:
            return 0.0
        load = 0.0
        for user in list(self.users.values()):
            interval = max(self._interval(user, now), self.cfg['dama_tout_s'], 0.1)
            load += 2 * self._poll_airtime_s / interval
        return round(min(load, 1.0), 3)

    def snapshot(self, now=None) -> dict:
        now = self._clock() if now is None else now
        times = list(self.cycle_times)
        users = list(self.users.values())     # one C-level copy: the port thread may add/remove users meanwhile
        return dict(now=now, current=self.current, cycle_no=self.cycle_no, paused=self.paused,
                    cycle_time_s=dict(last=round(times[-1], 1) if times else 0.0,
                                      avg=round(sum(times) / len(times), 1) if times else 0.0,
                                      max=round(max(times), 1) if times else 0.0),
                    users=[u.as_dict(now) for u in users], poll_load=self.poll_load(now),
                    channel_busy_est_until_s=round(max(0.0, self._busy_until - now), 1),
                    tx_feedback=self.tx_feedback,
                    tx_end_err_s=dict(last=round(self.tx_end_err[-1], 2) if self.tx_end_err else 0.0,
                                      avg=round(sum(self.tx_end_err) / len(self.tx_end_err), 2)
                                      if self.tx_end_err else 0.0, n=len(self.tx_end_err)),
                    events=list(self.events)[-50:])


# ---------------------------------------------------------------------------------------------------------------
# Port hooks (PLAN_PROTOKOLL P11b, planung/PROTOKOLL/P11B_HAKEN.md). AX25Port inherits the mixin and calls
# _dama_master_init() (port start), _dama_m_rx(frame) (rx_handler), _dama_m_step() (_tx_handler, before the
# connections), _dama_m_may_send(conn, frames) (per connection in _tx_connection_buf) and _dama_m_others_may_send()
# (UI, digi, pipe, RX echo). Off unless parm_dama_master is True (KOORDINATION-9: off by default, warning: PoPT
# then controls foreign stations).
DAMA_T1_REST_S = 5.0                            # T1 pushed on while the cycle does its work
DAMA_M_CSMA_FLAGS = ('SABM', 'SABME', 'DISC', 'UA', 'DM', 'FRMR')     # link setup/teardown answers at once


def dama_master_cfg_from_port(port_cfg) -> dict:
    """ port keys parm_dama_* (master part) -> DamaMaster cfg """
    port_cfg = port_cfg if isinstance(port_cfg, dict) else {}
    return normalize_dama_master_cfg({key: port_cfg[f'parm_{key}'] for key in DAMA_MASTER_DEFAULTS
                                      if f'parm_{key}' in port_cfg})


def _raw_waiting(conn) -> bool:
    """ data not yet cut into I frames: AX25Conn._is_tx_buffer() (raw buffer, PRP remote, L3 buffer) """
    waiting = getattr(conn, '_is_tx_buffer', None)
    try:
        return bool(waiting()) if callable(waiting) else False
    except Exception as ex:
        # the station is then taken for empty and not polled for its data: the link stalls, so say why
        log_throttled(logger, logging.WARNING, ('dama_m_raw_waiting', type(ex).__name__),
                      f'DAMA master: tx buffer check of {getattr(conn, "uid", "?")} failed: {ex!r}',
                      exc_info=True)
        return False


def _dama_m_marks(conn) -> bool:
    """ frames of this link carry the DAMA bit: not on digi links, whose frames have the caller as source
        (a slave would take him for a second master); they are polled all the same (DEV-AX25 review P11b, 3b) """
    if getattr(conn, 'is_digi', False):
        return False
    digi_call = getattr(conn, 'digi_call', '')
    return not digi_call or str(getattr(conn, 'my_call_str', '')) == str(digi_call)


def _frame_bytes(frame) -> int:
    """ size on air before encoding: addresses + control (+ PID) + info """
    via = len(getattr(frame, 'via_calls', None) or [])
    ctl = getattr(frame, 'ctl_byte', None)
    size = 14 + 7 * via + (2 if getattr(ctl, 'modulo', 8) == 128 and getattr(ctl, 'flag', '') in
                           ('I', 'RR', 'RNR', 'REJ', 'SREJ') else 1)
    if getattr(ctl, 'pid', False):
        size += 1
    return size + len(getattr(frame, 'payload', b'') or b'')


class DamaMasterPortMixin:
    """ DAMA master behaviour of a port: one link at a time is polled, everybody else waits """

    def _dama_master_init(self):
        cfg = getattr(self, '_port_cfg', None) or {}
        self._dama_m = None
        self._dama_m_open = None        # connections key whose frames may go now (one batch per poll)
        self._dama_m_quiet_until = 0.0  # pause window: UI/digi/... may go
        self._dama_m_idle = True        # nobody due: UI/digi/... may go
        if cfg.get('parm_dama_master', False) is not True:
            return
        if not dama_master_wanted(cfg):
            logger.warning(f"Port {getattr(self, 'port_id', '?')}: DAMA master and slave both set - "
                           f"the slave wins, master off")
            return
        self._dama_m = DamaMaster(dama_master_cfg_from_port(cfg))
        self._dama_m.tx_feedback = bool(getattr(self, 'DAMA_TX_FEEDBACK', False))   # port reports the real TX end
        self._dama_m.audit = port_events.recorder(getattr(self, 'port_id', -1))     # B28: audit window
        logger.warning(f"Port {getattr(self, 'port_id', '?')}: DAMA MASTER ON - PoPT controls the stations "
                       f"on this channel (only with the consent of its users); EAX.25 (modulo 128) off")

    def _dama_m_blocked(self) -> str:
        if getattr(self, 'port_group', None) is not None:
            return 'port group (not checked yet)'
        return ''

    def _dama_m_active(self) -> bool:
        return getattr(self, '_dama_m', None) is not None and not self._dama_m_blocked()

    def _dama_m_airtime(self, nbytes: int) -> float:
        from ax25.ax25_ports.port_group import estimate_airtime, port_tx_fec
        cfg = getattr(self, '_port_cfg', None) or {}
        return estimate_airtime(nbytes, cfg.get('parm_baud', 1200), txd_ms=cfg.get('parm_kiss_TXD', 30) * 10,
                                tail_ms=cfg.get('parm_kiss_Tail', 15) * 10, fec=port_tx_fec(self))

    def _dama_m_sync(self):
        """ links of the cycle = established connections (S5+); T1 rests on them """
        master = self._dama_m
        conns = getattr(self, 'connections', None) or {}
        rest = time.time() + DAMA_T1_REST_S
        for uid, conn in list(conns.items()):
            if getattr(conn, 'l3_state_id', 0) >= 5:
                if uid not in master.users:
                    master.add_link(uid, getattr(conn, 'to_call_str', '') or str(uid).split(':')[-1])
                if getattr(conn, 't1', 0):
                    conn.t1 = max(conn.t1, rest)
        for uid in list(master.users):
            conn = conns.get(uid)
            if conn is None or getattr(conn, 'l3_state_id', 0) < 5:
                master.remove_link(uid)

    def _dama_m_has_data(self, uid) -> bool:
        conn = (getattr(self, 'connections', None) or {}).get(uid)
        return conn is not None and bool(conn.tx_buf_2send or conn.tx_buf_unACK or _raw_waiting(conn))

    @staticmethod
    def _dama_m_prepare(conn, with_data: bool) -> list:
        """ our turn on this link: I frames up to k with P in the last, else one S frame as command with P """
        if with_data:
            if not conn.tx_buf_2send and _raw_waiting(conn):
                conn.build_I_fm_raw_buf()
            if not conn.tx_buf_2send and conn.tx_buf_unACK:
                conn.resend_unACK_buf()     # not acknowledged after his last answer: lost
        i_frames = [f for f in conn.tx_buf_2send if f.ctl_byte.flag == 'I']
        if i_frames:
            for frame in i_frames:
                frame.ctl_byte.pf = False
            i_frames[-1].ctl_byte.pf = True
            i_frames[-1].ctl_byte.cmd = True
        else:
            s_frames = [f for f in conn.tx_buf_ctl if f.ctl_byte.flag in ('RR', 'RNR', 'REJ')]
            if s_frames:
                s_frames[-1].ctl_byte.cmd = True
                s_frames[-1].ctl_byte.pf = True
            else:
                conn.send_RR(pf_bit=True, cmd_bit=True)
        return list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)

    def _dama_m_drop(self, uid, why):
        conn = (getattr(self, 'connections', None) or {}).get(uid)
        self._dama_m.remove_link(uid)
        logger.info(f"Port {getattr(self, 'port_id', '?')}: DAMA master drops {uid}: {why}")
        if conn is not None:
            try:
                conn.conn_disco()
            except Exception as ex:
                log_throttled(logger, logging.WARNING,
                              ('dama_m_drop', getattr(self, 'port_id', None), type(ex).__name__),
                              f"Port {getattr(self, 'port_id', '?')}: DAMA master drop {uid}: {ex!r}")

    def _dama_m_step(self):
        if not self._dama_m_active():
            return
        try:
            self._dama_m_sync()
            master = self._dama_m
            step = master.next_step(has_data=self._dama_m_has_data)
            self._dama_m_idle = step is None and master.current is None
            if step is None:
                return
            if step[0] == 'drop':
                self._dama_m_drop(step[1], 'no answer (N2)')
            elif step[0] == 'pause':
                self._dama_m_quiet_until = master._clock() + step[1]
            elif step[0] == 'poll':
                uid, with_data = step[1], step[2]
                conn = self.connections[uid]
                frames = self._dama_m_prepare(conn, with_data)
                nbytes = sum(_frame_bytes(f) for f in frames)
                n_i = len([f for f in frames if f.ctl_byte.flag == 'I'])
                master.polled(uid, airtime_s=self._dama_m_airtime(nbytes), frames=len(frames), nbytes=nbytes,
                              with_data=bool(n_i))
                conn.t2 = 0
                self._dama_m_open = uid
        except Exception as ex:     # never end the port thread
            log_throttled(logger, logging.WARNING,
                          ('dama_m_step', getattr(self, 'port_id', None), type(ex).__name__),
                          f"Port {getattr(self, 'port_id', '?')}: DAMA master step: {ex!r}")

    def _dama_m_may_send(self, conn, frames) -> bool:
        if not self._dama_m_active():
            return True
        uid = dama_conn_key(getattr(self, 'connections', None), conn)     # conn.uid is reversed on incoming links
        mark = _dama_m_marks(conn)
        if uid == self._dama_m_open:
            self._dama_m_open = None
            for frame in frames:
                frame.dama_master = mark        # encoder: bit 0x20 of the source SSID cleared
            return True
        if frames and all(getattr(f.ctl_byte, 'flag', '') in DAMA_M_CSMA_FLAGS for f in frames):
            for frame in frames:
                frame.dama_master = mark
            return True
        return False

    def _dama_m_others_may_send(self) -> bool:
        if not self._dama_m_active():
            return True
        return self._dama_m_idle or self._dama_m._clock() < self._dama_m_quiet_until

    def _dama_m_rx(self, ax25_frame):
        if not self._dama_m_active():
            return
        try:
            master = self._dama_m
            master.heard()                              # the silence timer starts again
            uid = dama_frame_key(getattr(self, 'connections', None), ax25_frame)
            if uid not in master.users:
                return
            ctl = ax25_frame.ctl_byte
            nbytes = len(getattr(ax25_frame, 'payload', b'') or b'')
            if master.rx(uid, final=bool(not ctl.cmd and ctl.pf), poll=bool(ctl.cmd and ctl.pf),
                         info_frames=1 if ctl.flag == 'I' else 0, nbytes=nbytes) == 'drop':
                self._dama_m_drop(uid, 'polls by itself')
        except Exception as ex:
            log_throttled(logger, logging.WARNING,
                          ('dama_m_rx', getattr(self, 'port_id', None), type(ex).__name__),
                          f"Port {getattr(self, 'port_id', '?')}: DAMA master RX: {ex!r}")

    def _dama_m_tx_done(self):
        """ called by ports that know the real end of their transmission (DAMA_TX_FEEDBACK, 6PACK) """
        if not self._dama_m_active():
            return
        try:
            self._dama_m.tx_done()
        except Exception as ex:
            log_throttled(logger, logging.WARNING,
                          ('dama_m_tx_done', getattr(self, 'port_id', None), type(ex).__name__),
                          f"Port {getattr(self, 'port_id', '?')}: DAMA master TX done: {ex!r}")

    def dama_master_snapshot(self):
        if getattr(self, '_dama_m', None) is None:
            return None
        snap = self._dama_m.snapshot()
        snap['blocked'] = self._dama_m_blocked()
        return snap
