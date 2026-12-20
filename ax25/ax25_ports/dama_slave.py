"""
DAMA slave: which master do we obey? (PLAN_PROTOKOLL P7a; DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md 8.4, 8.11.1/2;
decisions N14, N21: auto slave off by default, fixed masters per port, protection against over-reach, no fake slave)

Tk-free model, no device and no thread of its own (like port_group.py). The port thread feeds every received
frame (rx_frame) and asks active()/master(); P7b holds back our own frames while a master is active.
This step only decides; nothing changes on air yet.

A DAMA master clears bit 0x20 of the source SSID in all its frames (codec: frame conf key 'dama'). A heard master
only becomes OUR master when all criteria hold (8.11.1):
1. other direction proven (mandatory): it answered or addressed one of our calls (UA/DM to us, an I or S frame to
   us = it acknowledges our frames, a poll = command with P to us). Listening alone never counts.
2. minimum activity: at least min_frames DAMA frames from it within window_s.
3. distance: optional, later (locator source with DEV-UserDB / the reachability block of DEV-NetRom).
4. loss: no frame from it for lost_s -> slave mode off, back to CSMA, the next master of the list.
Mode (dama_slave_mode): 'off' (default), 'fixed' (only the masters in the list), 'auto' (the list first, then
unknown masters with all criteria). The first master of the list that meets the criteria is active; back to a
more preferred one only after it met them for back_s without a break (no flapping, 8.11.2).
Rejected masters are listed with the reason ("heard, not taken: ...") for the diagnosis.
"""
import threading
import time
from collections import deque

DAMA_SLAVE_MODES = ('off', 'fixed', 'auto')
DAMA_SLAVE_DEFAULTS = dict(
    dama_slave_mode='off',
    dama_masters=[],            # calls with SSID, first = preferred
    dama_min_frames=3,          # criterion 2: frames ...
    dama_window_s=60.0,         # ... within this time
    dama_lost_s=120.0,          # criterion 4
    dama_back_s=300.0,          # hysteresis back to a more preferred master
)
_LIMITS = dict(dama_min_frames=(1, 100), dama_window_s=(5.0, 3600.0), dama_lost_s=(10.0, 3600.0),
               dama_back_s=(0.0, 86400.0))
PROOF_FLAGS = ('UA', 'DM', 'I', 'RR', 'RNR', 'REJ', 'SREJ')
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
    return out


class _Candidate:
    def __init__(self, call):
        self.call = call
        self.frames = deque(maxlen=200)     # times of its DAMA frames
        self.last = 0.0
        self.proof = 0.0                    # time of the last proof of the other direction
        self.ok_since = None                # criteria met without a break since
        self.polls = 0


class DamaSlave:
    def __init__(self, cfg=None, own_calls=(), clock=time.monotonic):
        self._lock = threading.Lock()
        self._clock = clock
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
        """ every received frame (frame conf of the codec). True if it was a poll of our active master to us. """
        if self.cfg['dama_slave_mode'] == 'off' or not conf.get('dama'):
            return False
        now = self._clock() if now is None else now
        call = str(conf.get('from_call_str', '')).upper()
        if not call:
            return False
        to_us = str(conf.get('to_call_str', '')).upper() in self.own_calls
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
            if to_us and (flag in PROOF_FLAGS or poll):
                cand.proof = now
            if poll:
                cand.polls += 1
            self._select(now)
            is_poll = poll and call == self._master
            if is_poll:
                self.polls_rx += 1
            return is_poll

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
        return ''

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
            return dict(mode=self.cfg['dama_slave_mode'], master=self._master,
                        active_s=round(now - self._since, 1) if self._master else 0.0,
                        active_until_s=round(self.cfg['dama_lost_s'] - (now - self._cand[self._master].last), 1)
                        if self._master else 0.0,
                        polls_rx=self.polls_rx, heard=heard, events=list(self.events)[-20:])
