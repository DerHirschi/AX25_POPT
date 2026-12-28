"""
Receive quality per station from the console lines of a managed Dire Wolf (doc/protokolle/DW_EMPFANGSGUETE.md).

Dire Wolf writes before every received frame a level line and then the receive line of that frame:

    MD1ABC audio level = 50(24/25)    _|||||___                level line, plain AX.25 (4 spaces)
    MD1ABC audio level = 50(24/25)   FX.25   00000____         level line, FX.25 (3 spaces, 'FX.25', 3 spaces)
    Digipeater MD1DIG audio level = 50(24/25)    _|||||___     heard from a digipeater (also 'WIDE2 (probably
                                                               MD1DIG)'); the sample goes to MD1DIG
    [0.2] MD1ABC>MD1DEF:(UI cmd)<...>                          receive line [channel.subchannel]

Between them only the three 'Audio input level is too high' lines may stand (spec 3.3). A level line counts only
when the very next other line is the receive line of the same station (spec 4); nothing is guessed. The field after
the level has one character per parallel decoder (Dire Wolf User Guide 7.2): plain AX.25 '|' no error, ':' one bit
fixed, '_' this decoder failed; FX.25 / IL2P a digit = symbols corrected, '+' more than 9 (multi_modem.c), '_'
nothing. A field with any other character keeps the level but gives no FEC sample (spec 3.1).

Pure and Tk-free: RxMatcher turns lines into samples, RxAggregate keeps per (call, port) rings with at most one
entry per minute and kind (spec 5). Wiring to the port and to peer_params is done by the callers.
"""
import collections
import re
import threading
import time
from typing import Callable, Dict, NamedTuple, Optional, Tuple

from cfg.logger_config import logger
from core.ext_process.ext_const import DW_HEAD_TIME, STATE_STARTING

_CALL = r'[A-Z0-9]{1,6}(?:-[0-9]{1,2})?'
# spec 3.1 (ASCII digits only, level 0..999): 4 spaces before the field, or 3 spaces, the mode (FX.25 / IL2P) and
# 3 spaces. The field is taken loose (1..16 characters without space or line end) and checked by _FIELD_RE.
_LEVEL_RE = re.compile(r'^(?:Digipeater (' + _CALL + r')(?: \(probably (' + _CALL + r')\))? |(' + _CALL + r') )'
                       r'audio level = ([0-9]{1,3})\(([0-9]{1,3})/([0-9]{1,3})\)'
                       r'(?: {4}| {3}(FX\.25|IL2P) {3})([^ \r\n]{1,16})\Z', re.ASCII)
_FIELD_RE = re.compile(r'^[0-9_|:.+]{1,16}\Z', re.ASCII)
# spec 3.2: [K.S] SRC>DST[,DIGI[*]]...: ('[K.S TIME]' with '-T', DW_HEAD_TIME)
_RX_RE = re.compile(r'^\[([0-9]{1,2})\.([0-9]{1,2})' + DW_HEAD_TIME + r'\] (' + _CALL + r')>(' + _CALL + r')'
                    r'((?:,' + _CALL + r'\*?)*):', re.ASCII)
# spec 3.3: known filler between level and receive line (spelling as Dire Wolf writes it)
LEVEL_HIGH_LINES = (
    'Audio input level is too high. This may cause distortion and reduced decode performance.',
    'Solution is to decrease the audio input level.',
    'Setting audio input level so most stations are around 50 will provide good dyanmic range.',
)
FILLER_MAX = 3
# spec 3.4: own FX.25 transmission fell back to plain AX.25
_FX25_TOO_LONG_RE = re.compile(r'^FX\.25\[([0-9]{1,2})\]: Frame length of ([0-9]{1,5}) \+ overhead is too large '
                               r'to encode\.\Z', re.ASCII)
_FX25_FALLBACK = 'Unable to send FX.25.  Falling back to regular AX.25.'

FEC_PLAIN = 0
FEC_FX25 = 1
FEC_IL2P = 2                # no rx_fec sample (the share is FX.25 against plain AX.25), only the MH mark

LEVEL_RANGE = (0, 999)
MINUTE_S = 60.0             # spec 5: at most one ring entry per minute and kind
RING_LEN = 32               # = UserDB.peer_params_model.RING_LEN
RXQ_MAX_CALLS = 2000        # spec 5: entries kept in memory, the oldest 'last' goes
FLUSH_S = 600.0             # spec 5: part records to peer_params at most every 10 min, and at the end


class Sample(NamedTuple):
    """ one received frame with its level line (spec 4) """
    call: str
    channel: int
    level: int
    fec: Optional[int]      # FEC_PLAIN, FEC_FX25, FEC_IL2P, None = unknown ('-q x' or a field not understood)
    field: str              # raw decoder field (spec 3.1), '' when not understood
    t: float


def parse_level(line: str):
    """ (call, level, m, s, fec, field) of a level line, else None. call is the station heard: for the
        'Digipeater' form the 'probably' call, else the digipeater's name """
    lv = parse_level_ex(line)
    return None if lv is None else lv[:6]


def parse_level_ex(line: str):
    """ as parse_level plus digi (None, or the name in the via list that the receive line must carry with '*')
        and bad (the field had a character outside spec 3.1) """
    m = _LEVEL_RE.match(str(line).rstrip('\r\n'))
    if not m:
        return None
    digi_name, probably, direct = m.group(1), m.group(2), m.group(3)
    call = direct or probably or digi_name
    mode, field = m.group(7), m.group(8)
    fec = {'FX.25': FEC_FX25, 'IL2P': FEC_IL2P}.get(mode, FEC_PLAIN)
    bad = not _FIELD_RE.match(field)
    if bad:
        fec, field = None, ''           # spec 3.1: keep the level, no FEC sample
    return (call, int(m.group(4)), int(m.group(5)), int(m.group(6)), fec, field,
            digi_name if direct is None else None, bad)


def parse_rx(line: str):
    """ (channel, subchannel, src, dst, via tuple, heard via digipeater) of a receive line, else None """
    m = _RX_RE.match(str(line).rstrip('\r\n'))
    if not m:
        return None
    via = tuple(v for v in m.group(5).split(',') if v)
    return int(m.group(1)), int(m.group(2)), m.group(3), m.group(4), via, any(v.endswith('*') for v in via)


def field_counts(field: str) -> Dict[str, int]:
    """ raw statistics of the field (spec 3.1): length and counts of '_', '|', ':', '.', '+' and digits;
        fixed = sum of the digits ('+' counted as 10, more than 9 by multi_modem.c) """
    return {'len': len(field), 'none': field.count('_'), 'bar': field.count('|'), 'colon': field.count(':'),
            'dot': field.count('.'), 'plus': field.count('+'), 'digit': sum(c.isdigit() for c in field),
            'fixed': sum(int(c) for c in field if c.isdigit()) + 10 * field.count('+')}


def quiet_args(argv) -> Dict[str, bool]:
    """ what a command line suppresses: {'level': '-q' with 'h', 'fx25': '-q' with 'x', 'decode': '-q' with 'd'}
        ('decode' is needed, spec 6: without it a decoded APRS text could become a line of its own) """
    args = [str(a) for a in argv or ()]
    letters = ''
    for i, arg in enumerate(args):
        if arg == '-q' and i + 1 < len(args):
            letters += args[i + 1]
        elif arg.startswith('-q') and len(arg) > 2:
            letters += arg[2:]
    return {'level': 'h' in letters, 'fx25': 'x' in letters, 'decode': 'd' in letters}


class RxMatcher:
    """ lines of ONE instance in their order -> samples (spec 4). on_sample(Sample), on_hint(kind, channel). """

    def __init__(self, on_sample: Callable[[Sample], None], on_hint: Optional[Callable[[str, int], None]] = None,
                 fec_known: bool = True):
        self._on_sample = on_sample
        self._on_hint = on_hint
        self._fec_known = fec_known         # False with '-q x': FX.25 cannot be seen, fec is None
        self._slot = None                   # (call, level, fec, field, t) of the last level line
        self._filler = 0
        self.stats = collections.Counter()  # matched, unmatched, other_src, via_digi, digi, bad_field

    def feed(self, line: str, t: Optional[float] = None) -> Optional[Sample]:
        text = str(line).rstrip('\r\n')
        t = time.monotonic() if t is None else t
        if text in LEVEL_HIGH_LINES:
            if text == LEVEL_HIGH_LINES[0]:
                self._hint('level_high', -1)
            if self._slot is not None:
                self._filler += 1
                if self._filler > FILLER_MAX:
                    self._drop('unmatched')
            return None
        lv = parse_level_ex(text)
        if lv is not None:
            if self._slot is not None:
                self._drop('unmatched')
            call, level, _m, _s, fec, field, digi, bad = lv
            if bad:
                self.stats['bad_field'] += 1
            self._slot = (call, level, fec if self._fec_known else None, field, t, digi)
            self._filler = 0
            return None
        m = _FX25_TOO_LONG_RE.match(text)
        if m:
            self._hint('fx25_too_long', int(m.group(1)))
        rx = parse_rx(text) if self._slot is not None else None
        if self._slot is None:
            return None
        if rx is None:
            self._drop('unmatched')
            return None
        call, level, fec, field, t0, digi = self._slot
        self._slot = None
        channel, _sub, src, _dst, via, via_digi = rx
        if digi is None:
            if via_digi:                    # a direct level line, but the frame came through a digipeater
                self.stats['via_digi'] += 1
                return None
            if src != call:
                self.stats['other_src'] += 1
                return None
        else:
            heard = [v[:-1] for v in via if v.endswith('*')]
            if not heard or heard[-1] != digi:      # spec 4: the last repeated name must be the one in the line
                self.stats['other_src'] += 1
                return None
            self.stats['digi'] += 1
        self.stats['matched'] += 1
        sample = Sample(call, channel, level, fec, field, t0)
        self._on_sample(sample)
        return sample

    def _drop(self, why):
        self._slot = None
        self._filler = 0
        self.stats[why] += 1

    def _hint(self, kind, channel):
        self.stats['hint_' + kind] += 1
        if self._on_hint is not None:
            self._on_hint(kind, channel)


class _Entry:
    __slots__ = ('rings', 'minute', 'last', 'first', 'fields', 'last_level', 'last_fec', 'sent')

    def __init__(self, t):
        self.rings = {'rx_level': collections.deque(maxlen=RING_LEN), 'rx_fec': collections.deque(maxlen=RING_LEN)}
        self.minute = {}            # kind -> (minute number, [values])
        self.first = self.last = t
        self.fields = collections.Counter()
        self.last_level = None
        self.last_fec = None
        self.sent = {'rx_level': -1, 'rx_fec': -1}     # kind -> last minute handed to peer_params


def _median(values):
    v = sorted(values)
    n = len(v)
    if not n:
        return None
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


def _pct(values, p):
    v = sorted(values)
    return v[min(len(v) - 1, int(p * len(v)))] if v else None


class RxAggregate:
    """ per (call, port): rings of minute medians (spec 5), raw field counts, last values for the MH.
        Thread safe. clock: wall time (Unix s) for 'last' and the minute buckets. """

    def __init__(self, max_calls: int = RXQ_MAX_CALLS, clock: Callable[[], float] = time.time):
        self._max = max(1, int(max_calls))
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: 'collections.OrderedDict[Tuple[str, object], _Entry]' = collections.OrderedDict()
        self.version = 0            # + 1 with every sample: the MH asks again only after a change

    def add(self, port, sample: Sample):
        level = min(LEVEL_RANGE[1], max(LEVEL_RANGE[0], int(sample.level)))
        now = self._clock()
        key = (sample.call, port)
        with self._lock:
            e = self._entries.pop(key, None) or _Entry(now)
            self._entries[key] = e                      # newest last
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)
            e.last = now
            e.last_level, e.last_fec = level, sample.fec
            e.fields.update(field_counts(sample.field))
            e.fields['frames'] += 1
            if sample.fec == FEC_IL2P:
                e.fields['il2p'] += 1
            self.version += 1
            self._put(e, 'rx_level', level, now)
            if sample.fec in (FEC_PLAIN, FEC_FX25):         # IL2P and unknown: no FX.25 share sample
                self._put(e, 'rx_fec', sample.fec, now)

    @staticmethod
    def _put(e, kind, value, now):
        """ one ring entry per minute: the minute's median, replaced while the minute lasts """
        minute = int(now // MINUTE_S)
        cur = e.minute.get(kind)
        ring = e.rings[kind]
        if cur is not None and cur[0] == minute:
            cur[1].append(value)
            ring[-1] = (_median(cur[1]), now)
        else:
            e.minute[kind] = (minute, [value])
            ring.append((value, now))

    def summary(self, call: str, port) -> Optional[dict]:
        """ derived values, never stored (spec 5): rx_level med/lo/hi/n/last, rx_fec share, last values """
        with self._lock:
            e = self._entries.get((call, port))
            if e is None:
                return None
            levels = [v for v, _t in e.rings['rx_level']]
            fecs = [v for v, _t in e.rings['rx_fec']]
            return {'call': call, 'port': port, 'first_seen': e.first, 'last_seen': e.last,
                    'rx_level': {'med': _median(levels), 'lo': _pct(levels, 0.1), 'hi': _pct(levels, 0.9),
                                 'n': len(levels)},
                    'rx_fec': {'fx25_share': (sum(fecs) / len(fecs)) if fecs else None, 'n': len(fecs)},
                    'last_level': e.last_level, 'last_fec': e.last_fec, 'field': dict(e.fields),
                    'rx_il2p': {'n': e.fields['il2p'], 'frames': e.fields['frames']}}

    def cells(self, port=None, limit: int = 500) -> Tuple[int, list]:
        """ (version, [{call, port, last_level, last_fec}]) for the MH list, newest first, at most limit;
            port None: every port """
        out = []
        with self._lock:
            for (call, p), e in reversed(self._entries.items()):
                if port is not None and p != port:
                    continue
                if len(out) >= limit:
                    break
                out.append({'call': call, 'port': p, 'last_level': e.last_level, 'last_fec': e.last_fec})
            return self.version, out

    def take_new(self, final: bool = False) -> list:
        """ samples of finished minutes not handed out yet, per entry: [(call, port, {kind: [(ts, value), ...]})].
            The running minute may still change its median, so it goes only with final=True (PoPT ends). Each
            minute is handed out once: a part record never repeats a sample (spec 5). """
        now_min = int(self._clock() // MINUTE_S)
        out = []
        with self._lock:
            for (call, port), e in self._entries.items():
                part = {}
                for kind, ring in e.rings.items():
                    rows = []
                    for value, ts in ring:
                        minute = int(ts // MINUTE_S)
                        if minute > e.sent[kind] and (final or minute < now_min):
                            rows.append((ts, value))
                    if rows:
                        e.sent[kind] = int(rows[-1][0] // MINUTE_S)
                        part[kind] = rows
                if part:
                    out.append((call, port, part))
        return out

    def __len__(self):
        with self._lock:
            return len(self._entries)


def port_for(port_cfgs: dict, instance: str, channel: int):
    """ the PoPT port bound to this instance and KISS channel (spec 4 point 4), else None. A Multi-CH slave has
        its own channel and is found by it. """
    hits = [pid for pid, cfg in (port_cfgs or {}).items()
            if isinstance(cfg, dict) and instance and cfg.get('parm_ext_instance', '') == instance
            and int(cfg.get('parm_kiss_channel', 0) or 0) == int(channel)]
    return min(hits) if hits else None


class _Ignore:
    """ stands in for the matcher of an instance that may not be read (spec 6) """
    stats = collections.Counter()

    @staticmethod
    def feed(line, t=None):
        return None


class RxQualityService:
    """ one log listener for all managed instances: a matcher per instance, samples into one RxAggregate.
        port_cfgs: callable -> {port_id: cfg}. Instance hints (spec 5) per instance, counted, newest time. """

    def __init__(self, manager, port_cfgs: Callable[[], dict], aggregate: Optional[RxAggregate] = None,
                 clock: Callable[[], float] = time.monotonic, make_part=None, submit=None,
                 flush_s: float = FLUSH_S):
        self._manager = manager
        self._make_part = make_part         # UserDB.peer_params.rx_part (DEV-UserDB/AX25), loaded on first use
        self._submit = submit               # ax25.ax25_l3.peer_params.submit: the one peer_params writer
        self._flush_s = float(flush_s)
        self._stop = threading.Event()
        self._th = None
        self._no_api = False
        self._port_cfgs = port_cfgs
        self.aggregate = aggregate if aggregate is not None else RxAggregate()
        self._clock = clock
        self._lock = threading.Lock()
        self._matchers: Dict[str, RxMatcher] = {}
        self._hints: Dict[str, Dict[str, list]] = {}    # instance -> kind -> [count, last time, channel]
        self._attached = False

    def start(self) -> bool:
        if self._manager is None or self._attached:
            return False
        self._manager.add_log_listener(self._on_line)
        add_state = getattr(self._manager, 'add_state_listener', None)
        if callable(add_state):
            add_state(self._on_state)
        self._attached = True
        if self._flush_s > 0:
            self._stop.clear()
            self._th = threading.Thread(target=self._run, name='rx_quality_flush', daemon=True)
            self._th.start()
        return True

    def stop(self, timeout: float = 2.0):
        """ detach, end the flush thread, hand out the running minute too (PoPT ends) """
        if self._attached and self._manager is not None:
            self._manager.remove_log_listener(self._on_line)
            remove_state = getattr(self._manager, 'remove_state_listener', None)
            if callable(remove_state):
                remove_state(self._on_state)
        self._attached = False
        self._stop.set()
        th, self._th = self._th, None
        if th is not None and th is not threading.current_thread():
            th.join(timeout)
        self.flush(final=True)

    def _run(self):
        while not self._stop.wait(self._flush_s):
            self.flush()

    def _api(self):
        if self._make_part is None or self._submit is None:
            try:
                from UserDB.peer_params import rx_part
                from ax25.ax25_l3.peer_params import submit
            except ImportError as ex:
                if not self._no_api:
                    self._no_api = True
                    logger.info(f"ExtProc: receive quality not stored (peer_params without rx_part: {ex})")
                return None, None
            self._make_part = self._make_part or rx_part
            self._submit = self._submit or submit
        return self._make_part, self._submit

    def flush(self, final: bool = False) -> int:
        """ part records of the finished minutes to the peer_params writer; returns how many were handed on """
        make_part, submit = self._api()
        if make_part is None:
            return 0
        n = 0
        for call, port, part in self.aggregate.take_new(final=final):
            try:
                rec = make_part(call, port, rx_level=part.get('rx_level', ()), rx_fec=part.get('rx_fec', ()))
                if rec:
                    submit(rec)
                    n += 1
            except Exception as ex:     # one bad entry must not stop the others nor the thread
                logger.debug(f"ExtProc: receive quality of {call} port {port} not stored: {ex!r}")
        return n

    def _matcher(self, name: str) -> RxMatcher:
        with self._lock:
            m = self._matchers.get(name)
            if m is None:
                inst = self._manager.get_instance(name) if self._manager is not None else None
                argv = getattr(getattr(inst, 'spec', None), 'argv', None) or ()
                quiet = quiet_args(argv)
                hints = self._hints.setdefault(name, {})
                if not quiet['decode']:
                    m = _Ignore()                       # spec 6 rule 1: no '-q d', no samples
                    hints['no_quiet_decode'] = [1, self._clock(), -1]
                else:
                    m = RxMatcher(lambda smp, n=name: self._on_sample(n, smp),
                                  lambda k, ch, n=name: self._on_hint(n, k, ch), fec_known=not quiet['fx25'])
                self._matchers[name] = m
                for kind in ('level', 'fx25'):
                    if quiet[kind]:
                        hints['no_' + kind] = [1, self._clock(), -1]
            return m

    def _on_state(self, name: str, state: str):
        """ R72 hunt: a new process may have a new command line (with or without '-q d'): its matcher is built
            from it again. Without this the matcher of the first start stayed until PoPT ended - an instance
            changed to log decoded text without '-q d' would still be read (spec 6 rule 1) """
        if state == STATE_STARTING:
            self.forget_instance(name)

    def _on_line(self, name: str, line: str):
        self._matcher(name).feed(line, self._clock())

    def _on_sample(self, name: str, sample: Sample):
        try:
            port = port_for(self._port_cfgs() if self._port_cfgs else {}, name, sample.channel)
        except Exception:       # a config read must never stop the reader thread; no sample then
            port = None
        if port is not None:
            self.aggregate.add(port, sample)

    def _on_hint(self, name: str, kind: str, channel: int):
        with self._lock:
            h = self._hints.setdefault(name, {}).setdefault(kind, [0, 0.0, channel])
            h[0] += 1
            h[1] = self._clock()
            h[2] = channel

    def hints(self, name: str) -> Dict[str, Tuple[int, float, int]]:
        """ {kind: (count, last time, channel)}: level_high, fx25_too_long, no_level ('-q h'), no_fx25 ('-q x'),
            no_quiet_decode (no '-q d': the instance is not read) """
        with self._lock:
            return {k: tuple(v) for k, v in self._hints.get(name, {}).items()}

    def forget_instance(self, name: str):
        """ instance removed or its command line changed: the next line builds a new matcher """
        with self._lock:
            self._matchers.pop(name, None)
            self._hints.pop(name, None)
