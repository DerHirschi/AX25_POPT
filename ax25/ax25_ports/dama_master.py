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
import time
from collections import OrderedDict, deque

DAMA_MASTER_DEFAULTS = dict(
    dama_tout_s=1.0,            # TNN DAMA-Tout 100 = 1 s (0-10 s)
    dama_max_prio=15,           # longest poll interval of an idle user, s
    dama_idle_after_s=600.0,    # no data both ways for this long ...
    dama_idle_poll_s=60.0,      # ... then only every 60 s
    dama_pause_every_s=30.0,    # silent window for new connects
    dama_n2=10,                 # polls without answer -> drop
    dama_max_poll_violations=0,  # 0 = only count
    dama_mc_rotation=True,      # multi connect: one link per station and round
)
_LIMITS = dict(dama_tout_s=(0.0, 10.0), dama_max_prio=(1, 60), dama_idle_after_s=(10.0, 86400.0),
               dama_idle_poll_s=(1.0, 600.0), dama_pause_every_s=(0.0, 3600.0), dama_n2=(1, 100),
               dama_max_poll_violations=(0, 1000))
EVENTS_MAX = 500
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
        self._next_pause = clock() + self.cfg['dama_pause_every_s'] if self.cfg['dama_pause_every_s'] else None
        self.paused = False             # sysop: master paused (no polls)
        self.events = deque(maxlen=EVENTS_MAX)
        self._poll_airtime_s = 0.0      # last estimated airtime of an empty poll (for the load estimate)

    def set_cfg(self, cfg):
        self.cfg = normalize_dama_master_cfg(cfg)

    def _event(self, now, kind, call='', detail=''):
        self.events.append((now, kind, call, detail))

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
        for user in self.users.values():
            interval = max(self._interval(user, now), self.cfg['dama_tout_s'], 0.1)
            load += 2 * self._poll_airtime_s / interval
        return round(min(load, 1.0), 3)

    def snapshot(self, now=None) -> dict:
        now = self._clock() if now is None else now
        times = list(self.cycle_times)
        return dict(current=self.current, cycle_no=self.cycle_no, paused=self.paused,
                    cycle_time_s=dict(last=round(times[-1], 1) if times else 0.0,
                                      avg=round(sum(times) / len(times), 1) if times else 0.0,
                                      max=round(max(times), 1) if times else 0.0),
                    users=[u.as_dict(now) for u in self.users.values()], poll_load=self.poll_load(now),
                    channel_busy_est_until_s=round(max(0.0, self._busy_until - now), 1),
                    events=list(self.events)[-50:])
