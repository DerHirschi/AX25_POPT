"""
DAMA slave: which master do we obey? (PLAN_PROTOKOLL P7a; DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md 8.4, 8.11.1/2;
decisions N14, N21: auto slave off by default, fixed masters per port, protection against over-reach, no fake slave)

Tk-free model, no device and no thread of its own (like port_group.py). The port thread feeds every received
frame (rx_frame) and asks active()/master(); P7b holds back our own frames while a master is active.
P7a decides; P7b (DamaSlavePortMixin, below) holds our frames back while a master is active.

A DAMA master clears bit 0x20 of the source SSID in all its frames (codec: frame conf key 'dama'). A heard master
only becomes OUR master when all criteria hold (8.11.1):
1. other direction proven (mandatory): it answered or addressed one of our calls (UA/DM to us, an I or S frame to
   us = it acknowledges our frames, a poll = command with P to us). Listening alone never counts.
2. minimum activity: at least min_frames DAMA frames from it within window_s.
3. distance (P181 / PRIO 46, ax25/reach_proof.distance_reason, the same rule as the autorouting): at most
   dama_max_km away (0 = no limit, the default); a master without locator passes only with dama_unknown_ok
   (default on). Own locator from the station settings, the master's from the UserDB, looked up once per master.
4. loss: no frame from it for lost_s -> slave mode off, back to CSMA, the next master of the list.
Mode (dama_slave_mode): 'off' (default), 'fixed' (only the masters in the list), 'auto' (the list first, then
unknown masters with all criteria). The first master of the list that meets the criteria is active; back to a
more preferred one only after it met them for back_s without a break (no flapping, 8.11.2).
Rejected masters are listed with the reason ("heard, not taken: ...") for the diagnosis.
"""
import logging
import threading
import time
from collections import deque

from fnc.ax25_fnc import reverse_uid
from cfg.log_helpers import log_throttled
from ax25.ax25_ports.dama_const import DAMA_SLAVE_MODES, DAMA_SLAVE_DEFAULTS, DAMA_SLAVE_RANGES  # noqa: F401 (R60)
from ax25.ax25_ports.dama_const import DAMA_SLAVE_MAX_KM_RANGE
from ax25.reach_proof import (PROOF_FLAGS, default_locate, distance_km, distance_reason,  # noqa: F401 (P181)
                              is_proof_frame)

logger = logging.getLogger(__name__)

_LIMITS = DAMA_SLAVE_RANGES
RANGES = _LIMITS     # public: cfg/schema reads the limits from here (one source, DEV-Config SC2)
CANDIDATES_MAX = 50


def normalize_dama_slave_cfg(cfg) -> dict:
    """ never raises: unknown mode -> 'off', numbers clamped, masters as upper-case calls without duplicates """
    out = dict(DAMA_SLAVE_DEFAULTS)
    out['dama_masters'] = []
    if not isinstance(cfg, dict):
        return out
    mode = str(cfg.get('dama_slave_mode', 'off')).strip().lower()
    out['dama_slave_mode'] = mode if mode in DAMA_SLAVE_MODES else 'off'
    masters = cfg.get('dama_masters') or []
    if isinstance(masters, str):
        masters = masters.replace(',', ' ').split()
    for call in masters if isinstance(masters, (list, tuple)) else []:
        call = str(call).strip().upper()
        if call and call not in out['dama_masters']:
            out['dama_masters'].append(call)
    for key, (low, high) in _LIMITS.items():
        default = DAMA_SLAVE_DEFAULTS[key]
        value = cfg.get(key, default)
        if isinstance(value, bool):
            value = default
        try:
            value = type(default)(value)
        except (TypeError, ValueError):
            value = default
        if value != value:      # NaN
            value = default
        out[key] = min(high, max(low, value))
    km = cfg.get('dama_max_km', DAMA_SLAVE_DEFAULTS['dama_max_km'])
    km = km if type(km) is int else DAMA_SLAVE_DEFAULTS['dama_max_km']
    out['dama_max_km'] = min(DAMA_SLAVE_MAX_KM_RANGE[1], max(DAMA_SLAVE_MAX_KM_RANGE[0], km))
    unknown_ok = cfg.get('dama_unknown_ok', DAMA_SLAVE_DEFAULTS['dama_unknown_ok'])
    out['dama_unknown_ok'] = unknown_ok if isinstance(unknown_ok, bool) else DAMA_SLAVE_DEFAULTS['dama_unknown_ok']
    return out


class _Candidate:
    def __init__(self, call):
        self.call = call
        self.frames = deque(maxlen=200)     # times of its DAMA frames
        self.last = 0.0
        self.proof = 0.0                    # time of the last proof of the other direction
        self.ok_since = None                # criteria met without a break since
        self.polls = 0
        self.km = None                      # distance in km, None = unknown
        self.km_known = False               # looked up (once, only while a distance rule is set)


class DamaSlave:
    audit = None                    # B28: callable(kind, text) or None, set by the port

    def __init__(self, cfg=None, own_calls=(), clock=time.monotonic, locate=default_locate):
        self._lock = threading.Lock()
        self._clock = clock
        self._locate = locate       # call -> (own_locator, its_locator); tests replace it
        self.cfg = normalize_dama_slave_cfg(cfg)
        self.own_calls = {str(c).upper() for c in own_calls}
        self._cand = {}         # call -> _Candidate
        self._master = None     # call of the active master
        self._since = 0.0
        self.events = deque(maxlen=100)     # (time, kind, call, detail)
        self.polls_rx = 0

    def set_cfg(self, cfg, own_calls=None):
        with self._lock:
            self.cfg = normalize_dama_slave_cfg(cfg)
            if own_calls is not None:
                self.own_calls = {str(c).upper() for c in own_calls}
            self._select(self._clock())

    # ---- input
    def rx_frame(self, conf: dict, now=None) -> bool:
        """ every received frame (frame conf of the codec). True if it was a poll of our active master to us.
            A command with P to us repeated by our active master as digi (via_rep) is a poll too: the master polls
            digi links without the DAMA bit, their frames carry the caller as source (P11b review, 3b). """
        if self.cfg['dama_slave_mode'] == 'off':
            return False
        if not conf.get('dama'):
            return self._rx_via_master(conf)
        now = self._clock() if now is None else now
        call = str(conf.get('from_call_str', '')).upper()
        if not call:
            return False
        to_us = bool(conf.get('to_us')) or str(conf.get('to_call_str', '')).upper() in self.own_calls
        flag = conf.get('ctl_flag', '')
        poll = to_us and bool(conf.get('ctl_cmd')) and bool(conf.get('ctl_pf'))
        with self._lock:
            cand = self._cand.get(call)
            if cand is None:
                if len(self._cand) >= CANDIDATES_MAX:
                    oldest = min(self._cand.values(), key=lambda c: c.last)
                    del self._cand[oldest.call]
                cand = self._cand[call] = _Candidate(call)
            cand.frames.append(now)
            cand.last = now
            if is_proof_frame(flag, to_us) or poll:
                cand.proof = now
            if poll:
                cand.polls += 1
            self._select(now)
            is_poll = poll and call == self._master
            if is_poll:
                self.polls_rx += 1
            return is_poll

    def _rx_via_master(self, conf: dict) -> bool:
        via = str(conf.get('via_rep', '') or '').upper()
        to_us = bool(conf.get('to_us')) or str(conf.get('to_call_str', '')).upper() in self.own_calls
        if not via or not (to_us and conf.get('ctl_cmd') and conf.get('ctl_pf')):
            return False
        with self._lock:
            if via != self._master:
                return False
            self.polls_rx += 1
            return True

    # ---- state
    def _meets(self, cand, now) -> str:
        """ '' if all criteria hold, else the reason """
        if now - cand.last > self.cfg['dama_lost_s']:
            return 'lost'
        if not cand.proof or now - cand.proof > self.cfg['dama_lost_s']:
            return 'no answer to us'
        recent = sum(1 for t in cand.frames if now - t <= self.cfg['dama_window_s'])
        if recent < self.cfg['dama_min_frames']:
            return 'too few frames'
        return self._distance(cand)

    def _distance(self, cand) -> str:
        """ criterion 3: '' or the reason; without a rule (max 0, unknown ok) no lookup at all """
        if not self.cfg['dama_max_km'] and self.cfg['dama_unknown_ok']:
            return ''
        if not cand.km_known:
            cand.km_known = True
            try:
                cand.km = distance_km(*self._locate(cand.call))
            except Exception:       # noqa: BLE001  a broken lookup: distance unknown, never a crash in the port thread
                cand.km = None
        return distance_reason(cand.km, self.cfg['dama_max_km'], self.cfg['dama_unknown_ok'])

    def _select(self, now):
        mode = self.cfg['dama_slave_mode']
        listed = self.cfg['dama_masters']
        ok = []
        for cand in self._cand.values():
            reason = self._meets(cand, now)
            if not reason and mode == 'fixed' and cand.call not in listed:
                reason = 'not in the master list'
            if reason:
                cand.ok_since = None
                continue
            if cand.ok_since is None:
                cand.ok_since = now
            ok.append(cand)
        if mode == 'off' or not ok:
            self._set_master(None, now, 'no master meets the criteria' if mode != 'off' else 'off')
            return
        rank = {call: i for i, call in enumerate(listed)}
        ok.sort(key=lambda c: (rank.get(c.call, len(listed)), -c.last))
        best = ok[0]
        current = self._cand.get(self._master) if self._master else None
        if current is not None and current in ok and best is not current:
            better = rank.get(best.call, len(listed)) < rank.get(current.call, len(listed))
            if not better or now - best.ok_since < self.cfg['dama_back_s']:
                return          # stay (hysteresis)
        self._set_master(best.call, now, 'criteria met')

    def _set_master(self, call, now, why):
        if call == self._master:
            return
        old = self._master
        self._master = call
        self._since = now
        self.events.append((now, 'master', call or '', f'{old or "-"} -> {call or "-"}: {why}'))
        if self.audit is not None:          # B28: the audit window
            try:
                self.audit('dama_master', f'{old or "-"} -> {call or "-"}: {why}')
            except Exception:       # noqa: BLE001  never on the slave's path
                pass

    def active(self, now=None) -> bool:
        return self.master(now) is not None

    def master(self, now=None):
        """ call of the active master or None (re-checked: loss after lost_s without frames) """
        if self.cfg['dama_slave_mode'] == 'off':
            return None
        now = self._clock() if now is None else now
        with self._lock:
            self._select(now)
            return self._master

    def snapshot(self, now=None) -> dict:
        now = self._clock() if now is None else now
        with self._lock:
            self._select(now)
            heard = []
            for cand in sorted(self._cand.values(), key=lambda c: -c.last):
                reason = self._meets(cand, now)
                if not reason and self.cfg['dama_slave_mode'] == 'fixed' and cand.call not in self.cfg['dama_masters']:
                    reason = 'not in the master list'
                heard.append(dict(call=cand.call, last_s=round(now - cand.last, 1), polls=cand.polls,
                                  proof=bool(cand.proof), active=cand.call == self._master,
                                  reason=reason))
            return dict(now=now, mode=self.cfg['dama_slave_mode'], master=self._master,
                        active_s=round(now - self._since, 1) if self._master else 0.0,
                        active_until_s=round(self.cfg['dama_lost_s'] - (now - self._cand[self._master].last), 1)
                        if self._master else 0.0,
                        polls_rx=self.polls_rx, heard=heard, events=list(self.events)[-20:])


# ---------------------------------------------------------------------------------------------------------------
# Port hooks (PLAN_PROTOKOLL P7b). AX25Port inherits the mixin and calls _dama_init() (port start), _dama_rx(frame)
# (start of rx_handler), _dama_may_send(conn, frames) (per connection in _tx_connection_buf) and
# _dama_others_may_send() (UI, digi, pipe, RX echo). Without a port key nothing is held back.
DAMA_POLL_WINDOW_S = 1.0        # TNN DAMA-Tout default: the master waits 1 s of silence, then the next user
DAMA_CSMA_FLAGS = ('SABM', 'SABME', 'DISC')     # link setup/teardown by CSMA (8.11.2: a master polls links only)


def dama_conn_key(connections, conn) -> str:
    """ key of conn in the port's connections dict. The key is the addr_uid of the link's frames (remote:own),
        conn.uid of an incoming link is the other way round (own:remote): never compare conn.uid with a key. """
    connections = connections or {}
    uid = str(getattr(conn, 'uid', ''))
    for key in (uid, reverse_uid(uid)):
        if connections.get(key) is conn:
            return key
    for key, other in list(connections.items()):
        if other is conn:
            return key
    return uid


def dama_frame_key(connections, ax25_frame) -> str:
    """ key in the port's connections dict of the link a received frame belongs to (either direction) """
    connections = connections or {}
    uid = str(getattr(ax25_frame, 'addr_uid', ''))
    if uid in connections:
        return uid
    return reverse_uid(uid)


def dama_cfg_from_port(port_cfg) -> dict:
    """ port keys parm_dama_* -> DamaSlave cfg """
    port_cfg = port_cfg if isinstance(port_cfg, dict) else {}
    return normalize_dama_slave_cfg({key: port_cfg[f'parm_{key}'] for key in DAMA_SLAVE_DEFAULTS
                                     if f'parm_{key}' in port_cfg})


class DamaSlavePortMixin:
    """ DAMA slave behaviour of a port: while a master is active, our frames go only after his poll """

    def _dama_init(self, own_calls=()):
        """ own_calls: list or callable (asked only when the slave is on) """
        cfg = dama_cfg_from_port(getattr(self, '_port_cfg', None))
        self._dama = None
        if cfg['dama_slave_mode'] != 'off':
            self._dama = DamaSlave(cfg, own_calls=own_calls() if callable(own_calls) else own_calls)
            from ax25.ax25_ports import port_events  # lazy: this module stays pure (ring holds a lock)
            self._dama.audit = port_events.recorder(getattr(self, 'port_id', -1))
        self._dama_polled = {}          # connections key -> time of the master's poll
        self._dama_any_poll = 0.0
        self._dama_held = 0
        self._dama_access_on = False    # KISS persistence 255 / slot 0 sent (P7d)

    def _dama_rx(self, ax25_frame):
        dama = getattr(self, '_dama', None)
        if dama is None:
            return
        try:
            self._dama_rx_frame(dama, ax25_frame)
        except Exception as ex:     # never end the port thread (DEV-AX25 B-0255 review, digi report M1)
            log_throttled(logger, logging.WARNING,
                          ('dama_s_rx', getattr(self, 'port_id', None), type(ex).__name__),
                          f"Port {getattr(self, 'port_id', '?')}: DAMA slave RX: {ex!r}")

    def _dama_rx_frame(self, dama, ax25_frame):
        try:
            ctl = ax25_frame.ctl_byte
            conf = dict(from_call_str=ax25_frame.from_call.call_str, to_call_str=ax25_frame.to_call.call_str,
                        ctl_flag=ctl.flag, ctl_cmd=ctl.cmd, ctl_pf=ctl.pf, dama=bool(getattr(ax25_frame, 'dama_hint', False)))
            repeated = [v.call_str for v in (getattr(ax25_frame, 'via_calls', None) or []) if v.c_bit]
            conf['via_rep'] = repeated[-1] if repeated else ''
        except AttributeError:
            return
        conns = getattr(self, 'connections', None) or {}
        uid = dama_frame_key(conns, ax25_frame)
        conf['to_us'] = uid in conns        # also links/aliases of other calls
        if dama.rx_frame(conf):
            now = dama._clock()
            self._dama_polled[uid] = now
            self._dama_any_poll = now

    def _dama_blocked(self) -> str:
        """ reason why the slave stays off although configured, '' if none """
        if getattr(self, 'port_group', None) is not None:
            # port group: connection frames go out over the primary, the hold here would be per member
            # (DEV-AX25, B-0255 review): not released for group members yet
            return 'port group (not checked yet)'
        return ''

    def _dama_master(self):
        dama = getattr(self, '_dama', None)
        if dama is None or self._dama_blocked():
            return None
        master = dama.master()
        self._dama_access(master is not None)
        return master

    def _dama_access(self, active: bool):
        """ P7d (8.4, named radio change): while a master is active the TNC sends at once when it may (KISS
            persistence 255, slot time 0) - the master's poll is the channel access. Back to the port values
            when the master is lost. Only on change; a port without KISS parameters (set_kiss_access missing or
            parm_kiss_set_param off) is left as it is. """
        if active == self._dama_access_on:
            return
        self._dama_access_on = active
        setter = getattr(self, 'set_kiss_access', None)
        if setter is None:
            return
        cfg = getattr(self, '_port_cfg', None) or {}
        from ax25.ax25_ports.port_limits import KISS_DEFAULTS as KD
        pers, slot = (255, 0) if active else (cfg.get('parm_kiss_Pers', KD['parm_kiss_Pers']),
                                              cfg.get('parm_kiss_Slot', KD['parm_kiss_Slot']))
        try:
            sent = setter(pers, slot)
        except Exception as ex:
            log_throttled(logger, logging.WARNING,
                          ('dama_s_kiss', getattr(self, 'port_id', None), type(ex).__name__),
                          f"Port {getattr(self, 'port_id', '?')}: DAMA slave KISS access: {ex!r}")
            sent = False
        self._dama.events.append((self._dama._clock(), 'kiss', '', f'pers {pers} slot {slot}'
                                  + ('' if sent else ' (not sent)')))

    def _dama_may_send(self, conn, frames) -> bool:
        """ True: the frames of this connection may go now. Held back: T1 rests (pushed on), nothing is lost. """
        if self._dama_master() is None:
            return True
        now = self._dama._clock()
        polled = self._dama_polled.pop(dama_conn_key(getattr(self, 'connections', None), conn), None)
        if polled is not None and now - polled <= DAMA_POLL_WINDOW_S:
            return True
        if frames and all(getattr(f.ctl_byte, 'flag', '') in DAMA_CSMA_FLAGS for f in frames):
            return True
        if getattr(conn, 't1', 0):
            conn.t1 = max(conn.t1, time.time() + DAMA_POLL_WINDOW_S)
        self._dama_held += 1
        return False

    def _dama_others_may_send(self) -> bool:
        """ UI (beacons), digi, pipe, RX echo: only right after a poll of our master (N14 question 23) """
        if self._dama_master() is None:
            return True
        return self._dama._clock() - self._dama_any_poll <= DAMA_POLL_WINDOW_S

    def dama_snapshot(self):
        dama = getattr(self, '_dama', None)
        if dama is None:
            return None
        snap = dama.snapshot()
        snap['held'] = self._dama_held
        snap['blocked'] = self._dama_blocked()
        return snap
