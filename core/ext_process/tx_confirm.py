"""
TX confirmation from a Dire Wolf that PoPT started itself (R41, stage 1: source 'ptt').

Spec: doc/protokolle/TX_BESTAETIGUNG.md. Measured with Dire Wolf 1.6 and 1.7 (berichte/R41_TX_BESTAETIGUNG_SKIZZE.md):
with the command line option '-d o' Dire Wolf logs

    PTT 0 = 1                                       transmitter on (start of TXD)
    [0L] MD1ABC>MD2ABC:(I cmd, n(s)=0, n(r)=0, p=0, pid=0xf0)text
                                                    a frame of the queue goes into this transmission
    PTT 0 = 0                                       transmitter off: the transmission has ended

'[chL]' lines come at the start of a transmission, for all its frames at once; 'PTT ch = 0' is the real end.
Half duplex: the peer cannot answer before that, so the end of the burst is the end for each of its frames.

The port tells the tracker every frame it writes to Dire Wolf (expect(), with the AX.25 bytes); the tracker
matches the '[chL]' lines in order and closes the burst at 'PTT ch = 0'. Nothing is ever guessed: a frame that
does not match cleanly, or gets no confirmation in time, is reported with source 'none' and the caller keeps
today's behaviour (T1 from handing over). After MAX_FAIL failures in a row the tracker switches itself off
until reset() (port restart). A failure is a frame the channel sent around (transmissions came, it was not in
them) or a burst without PTT off; a frame that only waited for a busy channel is 'none' but no failure, and if
it is sent later ('late') that proves the matching works.

Threads: feed() is called from the reader thread of the instance (manager log listener), expect() and
pop_confirms() from the port thread; one lock. No Tk, stdlib only (Python >= 3.8).
"""
import re
import threading
import time
from collections import deque
from typing import Callable, List, NamedTuple, Optional, Tuple

from cfg.logger_config import logger
from core.ext_process.ext_const import DW_HEAD_TIME, STATE_RUNNING
from core.ext_process.timing_advice import TimingLog

SOURCE_PTT  = 'ptt'         # end of the transmission measured (Dire Wolf's PTT off)
SOURCE_NONE = 'none'        # no confirmation (time out, no clean match, tracker off): today's behaviour

BASE_TIMEOUT_S = 5.0        # per frame on top of 2x its air time and the frames before it
MAX_FAIL       = 3          # frames without confirmation in a row -> tracker off until reset()
MAX_PENDING    = 256        # frames waiting per tracker; more = the confirmation does not work here
MAX_HOLD_S     = 120.0      # a busy channel (DCD) holds a frame's time limit at most this long in all

# ASCII digits only, channel 0..99 (Dire Wolf has fewer)
_PTT_RE = re.compile(r'^PTT ([0-9]{1,2}) = ([01])[ \t]*\Z', re.ASCII)
_DCD_RE = re.compile(r'^DCD ([0-9]{1,2}) = ([01])[ \t]*\Z', re.ASCII)
_TX_RE  = re.compile(r'^\[([0-9]{1,2})([LH])' + DW_HEAD_TIME + r'\] (.*)\Z', re.ASCII)   # '-T': time
_MON_RE = re.compile(r'^([A-Z0-9]{1,6}(?:-\d{1,2})?)>([A-Z0-9]{1,6}(?:-\d{1,2})?)((?:,[A-Z0-9]{1,6}(?:-\d{1,2})?\*?)*):'
                     r'(.*)\Z', re.DOTALL | re.ASCII)
_CTL_RE = re.compile(r'^\((\w+) (cmd|res)(?:, n\(s\)=(\d+))?(?:, n\(r\)=(\d+))?(?:, [pf]=([01]))?', re.ASCII)

_U_TYPES = {0x2F: 'SABM', 0x6F: 'SABME', 0x43: 'DISC', 0x0F: 'DM', 0x63: 'UA', 0x87: 'FRMR', 0x03: 'UI',
            0xE3: 'TEST', 0xAF: 'XID'}
_S_TYPES = ('RR', 'RNR', 'REJ', 'SREJ')


class FrameKey(NamedTuple):
    """ what Dire Wolf shows of a frame it sends; ns/nr/pf None = not shown / not known """
    src: str
    dst: str
    via: Tuple[str, ...]
    ftype: str
    cr: str                 # 'cmd', 'res' or '' (not shown: UI with plain text)
    ns: Optional[int] = None
    nr: Optional[int] = None
    pf: Optional[int] = None

    def matches(self, other: 'FrameKey') -> bool:
        if (self.src, self.dst, self.via, self.ftype) != (other.src, other.dst, other.via, other.ftype):
            return False
        for a, b in ((self.cr, other.cr), (self.ns, other.ns), (self.nr, other.nr), (self.pf, other.pf)):
            if a not in (None, '') and b not in (None, '') and a != b:
                return False
        return True


class Confirm(NamedTuple):
    frame_id: object
    t_end: Optional[float]  # time.monotonic() of the end of sending, None with SOURCE_NONE
    source: str


def _call(addr: bytes) -> str:
    call = bytes(b >> 1 for b in addr[:6]).decode('ascii', 'replace').strip()
    ssid = (addr[6] >> 1) & 0x0F
    return f'{call}-{ssid}' if ssid else call


def key_from_bytes(frame: bytes, modulo: int = 8) -> Optional[FrameKey]:
    """ FrameKey of an AX.25 frame as the port writes it (no KISS framing, no FCS). None = not decodable """
    data = bytes(frame)
    if len(data) < 15:
        return None
    addrs, pos = [], 0
    while pos + 7 <= len(data):
        addrs.append(data[pos:pos + 7])
        pos += 7
        if addrs[-1][6] & 0x01:
            break
    else:
        return None
    if len(addrs) < 2 or pos >= len(data):
        return None
    dst, src = addrs[0], addrs[1]
    d_c, s_c = bool(dst[6] & 0x80), bool(src[6] & 0x80)
    cr = 'cmd' if d_c and not s_c else 'res' if s_c and not d_c else ''
    via = tuple(_call(a) for a in addrs[2:])
    ctl = data[pos]
    ns = nr = None
    if ctl & 0x01 == 0:                                         # I frame
        ftype = 'I'
        if modulo == 128 and pos + 1 < len(data):
            ctl2 = data[pos + 1]
            ns, nr, pf = ctl >> 1, ctl2 >> 1, ctl2 & 0x01
        else:
            ns, nr, pf = (ctl >> 1) & 7, (ctl >> 5) & 7, (ctl >> 4) & 1
    elif ctl & 0x03 == 0x01:                                    # S frame
        ftype = _S_TYPES[(ctl >> 2) & 3]
        if modulo == 128 and pos + 1 < len(data):
            ctl2 = data[pos + 1]
            nr, pf = ctl2 >> 1, ctl2 & 0x01
        else:
            nr, pf = (ctl >> 5) & 7, (ctl >> 4) & 1
    else:                                                       # U frame
        ftype = _U_TYPES.get(ctl & ~0x10 & 0xFF, 'U?')
        pf = (ctl >> 4) & 1
    return FrameKey(_call(src), _call(dst), via, ftype, cr, ns, nr, pf)


def parse_line(line: str):
    """ ('ptt', channel, on) | ('dcd', channel, on) | ('tx', channel, FrameKey) | None (any other line, also
        '[chH]': Dire Wolf's own digipeats are no frames of PoPT) """
    text = str(line).strip()
    m = _PTT_RE.match(text)
    if m:
        return 'ptt', int(m.group(1)), m.group(2) == '1'
    m = _DCD_RE.match(text)
    if m:
        return 'dcd', int(m.group(1)), m.group(2) == '1'
    m = _TX_RE.match(text)
    if not m or m.group(2) != 'L':
        return None
    mon = _MON_RE.match(m.group(3))
    if not mon:
        return None
    via = tuple(v.rstrip('*') for v in mon.group(3).split(',') if v)
    rest = mon.group(4)
    ctl = _CTL_RE.match(rest)
    if ctl:
        ftype, cr = ctl.group(1), ctl.group(2)
        ns, nr, pf = (int(g) if g is not None else None for g in ctl.group(3, 4, 5))
    else:
        ftype, cr, ns, nr, pf = 'UI', '', None, None, None    # Dire Wolf shows a UI frame as its text
    return 'tx', int(m.group(1)), FrameKey(mon.group(1), mon.group(2), via, ftype, cr, ns, nr, pf)


def _fits(keys, shown: FrameKey) -> bool:
    return any(k.matches(shown) for k in keys)


class _Pending:
    __slots__ = ('frame_id', 'keys', 'deadline', 'since', 'on_air', 'missed', 'held', 'nbytes')

    def __init__(self, frame_id, keys, deadline, since, nbytes=0):
        self.frame_id = frame_id
        self.nbytes = nbytes    # the AX.25 bytes handed over (P99 (2): air time of the transmission)
        self.keys = keys        # the readings of the frame Dire Wolf may show (two at modulo 128)
        self.deadline = deadline
        self.since = since
        self.on_air = False
        self.missed = False     # a transmission of the channel began after it was written, without it
        self.held = 0.0         # seconds its time limit was held by a busy channel (DCD)


class TxConfirm:
    """ one tracker per port (one Dire Wolf radio channel = the port's KISS channel) """

    def __init__(self, channel: int = 0, name: str = '', clock: Callable[[], float] = time.monotonic,
                 base_timeout_s: float = BASE_TIMEOUT_S, max_fail: int = MAX_FAIL):
        self.channel = int(channel)
        self.name = name
        self._clock = clock
        self._base = float(base_timeout_s)
        self._max_fail = int(max_fail)
        self._lock = threading.Lock()
        self._pending = deque()
        self._out = []
        self._fails = 0
        self._ptt_on = False
        self._ptt_on_t = 0.0
        self._dcd_since = None                      # another station's carrier since (time.monotonic())
        self._dcd_start = None                      # start of that carrier (channel busy, spec 5c)
        self._expired = deque(maxlen=32)            # keys of frames that ran out of time while waiting
        self.enabled = True
        self.stats = dict(ptt=0, none=0, foreign=0, busy=0, late=0, stray=0)
        self.timing = TimingLog(self.channel)       # P99 (2): transmissions, carriers, stations (timing_advice)
        self._sig = {'ptt': None, 'dcd': None}      # P182 status: (on, since monotonic, changes); None = no line yet
        self.on_sig = None      # P182 A: fn(kind 'ptt'|'dcd'|'gone', on, t) per change, the TX lock (tx_confirm_port)

    def reset(self):
        """ port restart: start again, switched on, nothing pending (the caller dropped its frames) """
        with self._lock:
            self._pending.clear()
            self._out = []
            self._fails = 0
            self._ptt_on = False
            self._dcd_since = None
            self._dcd_start = None
            self._expired.clear()
            self.enabled = True
            self._sig = {'ptt': None, 'dcd': None}

    def instance_gone(self):
        """ the instance stopped or crashed (state listener): its last 'DCD n = 1' or 'PTT n = 1' has no end any
            more - the channel is not known busy and no transmission runs (a restart of Dire Wolf before the port
            notices must not hold T1 for a carrier of the dead process, up to MAX_HOLD_S). Frames on the air stay
            as they are: their time limit decides (never guessed) """
        with self._lock:
            self._dcd_since = None
            self._dcd_start = None
            self._ptt_on = False
            self._sig = {'ptt': None, 'dcd': None}      # the state of a dead process is not known
            self._tell('gone', None, self._clock())     # P182 A: its Dire Wolf cannot transmit (fail open)

    def expect(self, frame_id, frame_bytes: bytes, airtime_s: float = 0.0, modulo: int = 8) -> bool:
        """ the port wrote this frame to Dire Wolf. False = no confirmation will come (tracker off,
            frame not decodable, too many waiting): the caller keeps today's behaviour for it """
        key = key_from_bytes(frame_bytes, modulo)
        keys = (key,)
        if key is not None and modulo == 128:
            # Dire Wolf tells modulo 8 from 128 by the frame's contents (measured right with 1.6, but a guess):
            # its line is taken if it fits the modulo 128 OR the modulo 8 reading of the same bytes
            alt = key_from_bytes(frame_bytes, 8)
            keys = (key, alt) if alt is not None else keys
        now = self._clock()
        with self._lock:
            if not self.enabled or key is None or len(self._pending) >= MAX_PENDING:
                return False
            start = max(now, self._pending[-1].deadline - self._base) if self._pending else now
            deadline = start + self._base + 2.0 * max(0.0, float(airtime_s))
            self._pending.append(_Pending(frame_id, keys, deadline, now, len(frame_bytes or b'')))
            return True

    def feed(self, line: str, t: Optional[float] = None):
        """ one log line of the instance (reader thread); t = when it was read (time.monotonic()) """
        parsed = parse_line(line)
        if parsed is None:
            if self.enabled:
                self.timing.note_line(line, self._clock() if t is None else t)
            return
        if parsed[1] != self.channel:
            return
        t = self._clock() if t is None else t
        with self._lock:
            if not self.enabled:
                return
            if parsed[0] in ('dcd', 'ptt'):
                self._note_sig(parsed[0], bool(parsed[2]), t)
            if parsed[0] == 'dcd':
                self._hold(t)
                self.timing.note_dcd(parsed[2], t)
                self._dcd_since = t if parsed[2] else None
                if not parsed[2]:
                    self._dcd_start = None
                elif self._dcd_start is None:
                    self._dcd_start = t
                return
            # only Dire Wolf's own order counts: 'PTT n = 1', the frames of the transmission, 'PTT n = 0'.
            # A line out of that order (stray) is ignored: such a line from the air (text of a decoded packet)
            # must neither end a transmission nor put a frame on the air (security review SECURITY>DIREWOLF-1)
            if parsed[0] == 'ptt':
                if parsed[2]:
                    self._ptt_on = True
                    self._ptt_on_t = t
                elif self._ptt_on:
                    self._ptt_on = False
                    self._close_burst(t)
                else:
                    self.stats['stray'] += 1
                return
            if not self._ptt_on:
                self.stats['stray'] += 1
                return
            self._on_air(parsed[2])

    def _on_air(self, key: FrameKey):
        items = list(self._pending)
        for idx, item in enumerate(items):
            if not item.on_air and _fits(item.keys, key):
                break
        else:
            for old in self._expired:
                if _fits(old, key):                 # ours, but sent after its time limit (busy channel):
                    self._expired.remove(old)       # the format and the matching work
                    self.stats['late'] += 1
                    self._fails = 0
                    return
            self.stats['foreign'] += 1              # another KISS client, a beacon: not ours
            return
        # frames before it that still wait did not go out in order: no clean match for them, never guessed
        self._pending = deque(it for j, it in enumerate(items) if j >= idx or it.on_air)
        item.on_air = True
        for skipped in [it for j, it in enumerate(items) if j < idx and not it.on_air]:
            self._fail(skipped)

    def _close_burst(self, t: float):
        for item in self._pending:
            if not item.on_air and item.since < self._ptt_on_t:
                item.missed = True
        done = [it for it in self._pending if it.on_air]
        if not done:
            return
        self._pending = deque(it for it in self._pending if not it.on_air)
        self.timing.note_burst(min(it.since for it in done), self._ptt_on_t, t, sum(it.nbytes for it in done),
                               len(done))
        for item in done:
            self._out.append(Confirm(item.frame_id, t, SOURCE_PTT))
        self.stats['ptt'] += len(done)
        self._fails = 0

    def _timeout(self, item: _Pending):
        """ no confirmation in time. A failure only if the channel sent without it (or PTT off never came);
            with no transmission at all the frame still waits for the channel: SOURCE_NONE, tracker stays on """
        if item.on_air or item.missed:
            self._fail(item)
            return
        self._out.append(Confirm(item.frame_id, None, SOURCE_NONE))
        self.stats['none'] += 1
        self.stats['busy'] += 1
        self._expired.append(item.keys)

    def _fail(self, item: _Pending):
        self._out.append(Confirm(item.frame_id, None, SOURCE_NONE))
        self.stats['none'] += 1
        self._fails += 1
        if self._fails >= self._max_fail and self.enabled:
            self.enabled = False
            logger.info(f"TX confirmation {self.name}: {self._fails} frames without confirmation in a row - "
                        f"off until the port restarts (T1 as before)")
            while self._pending:
                rest = self._pending.popleft()
                self._out.append(Confirm(rest.frame_id, None, SOURCE_NONE))
                self.stats['none'] += 1

    def _hold(self, now: float):
        """ a busy channel (carrier of another station) holds the time limits of the frames still waiting:
            they cannot go out before it is free. At most MAX_HOLD_S per frame (a stuck DCD never hangs) """
        since = self._dcd_since
        if since is None or now <= since:
            return
        for item in self._pending:
            if not item.on_air and item.held < MAX_HOLD_S:
                add = min(now - since, MAX_HOLD_S - item.held)
                item.deadline += add
                item.held += add
        self._dcd_since = now

    def pop_confirms(self, now: Optional[float] = None) -> List[Confirm]:
        """ port thread: the confirmations since the last call, frames past their time limit as SOURCE_NONE """
        now = self._clock() if now is None else now
        with self._lock:
            self._hold(now)
            while self._pending and self._pending[0].deadline <= now:
                self._timeout(self._pending.popleft())
            for item in [it for it in self._pending if it.deadline <= now]:
                if item in self._pending:           # _fail() may have switched off and emptied the list
                    self._pending.remove(item)
                    self._timeout(item)
            out, self._out = self._out, []
        return out

    def is_waiting(self, frame_id) -> Optional[bool]:
        """ True: written, not yet on the air (no '[kL]' line: still at the TNC); False: on the air, end not yet
            confirmed; None: not known here (confirmed, 'none', never expected, tracker off). For the T1 hold
            (spec section 5 rule 6): port thread, takes the lock, no I/O """
        with self._lock:
            if not self.enabled:
                return None
            for item in self._pending:
                if item.frame_id == frame_id:
                    return not item.on_air
            return None

    def channel_busy(self, now: Optional[float] = None) -> Optional[float]:
        """ spec 5c (P99 B): seconds the channel has been busy with another station's carrier ('DCD n = 1' of
            Dire Wolf), or None: free, not known (tracker off) or busy longer than MAX_HOLD_S (a stuck DCD is
            not trusted). Port thread, takes the lock, no I/O """
        now = self._clock() if now is None else now
        with self._lock:
            start = self._dcd_start
            if not self.enabled or start is None:
                return None
            busy = max(0.0, now - start)
            return busy if busy <= MAX_HOLD_S else None

    def _note_sig(self, kind: str, on: bool, t: float):
        """ P182: the level Dire Wolf reports for PTT / DCD (also a stray PTT line: the status shows what Dire Wolf
            says, the matching of frames above stays strict); lock held """
        old = self._sig.get(kind)
        if old is None:
            self._sig[kind] = (on, t, 0)
        elif old[0] != on:
            self._sig[kind] = (on, t, old[2] + 1)
        else:
            return
        self._tell(kind, on, t)

    def _tell(self, kind: str, on, t: float):
        """ P182 A: the TX lock hears the change (its own lock only, never this tracker's: no lock order) """
        fn = self.on_sig
        if fn is None:
            return
        try:
            fn(kind, on, t)
        except Exception as ex:     # noqa: BLE001  a broken listener never stops the tracker
            logger.debug(f"TX confirmation {self.name}: TX lock source: {ex!r}")

    def signals(self, now: Optional[float] = None) -> dict:
        """ P182 status: {'ptt'|'dcd': (on, seconds since the last change, changes) or None (no line of Dire Wolf
            since the start of the instance or of the port, or tracker off)}. No I/O """
        now = self._clock() if now is None else now
        with self._lock:
            if not self.enabled:
                return {'ptt': None, 'dcd': None}
            return {k: (None if v is None else (v[0], max(0.0, now - v[1]), v[2])) for k, v in self._sig.items()}

    def waiting_ids(self) -> list:
        """ frame_ids written and not yet on the air, oldest first (tracker off: []) """
        with self._lock:
            if not self.enabled:
                return []
            return [it.frame_id for it in self._pending if not it.on_air]

    def pending(self) -> int:
        with self._lock:
            return len(self._pending)


def has_tx_lines(argv) -> bool:
    """ does a Dire Wolf with this command line write the PTT lines ('-d' with 'o', also '-d xo' or '-doo')? """
    args = [str(a) for a in argv or ()]
    for i, arg in enumerate(args):
        if arg == '-d' and i + 1 < len(args) and 'o' in args[i + 1]:
            return True
        if arg.startswith('-d') and len(arg) > 2 and 'o' in arg[2:]:
            return True
    return False


def attach(manager, instance_name: str, tracker: TxConfirm) -> Callable[[], None]:
    """ feeds the tracker with the log lines of one managed instance; returns the function that detaches it """
    def listener(name, line):
        if name == instance_name:
            tracker.feed(line, time.monotonic())

    def on_state(name, state):
        if name == instance_name and state != STATE_RUNNING:
            tracker.instance_gone()
    manager.add_log_listener(listener)
    add_state = getattr(manager, 'add_state_listener', None)
    if callable(add_state):
        add_state(on_state)

    def detach():
        manager.remove_log_listener(listener)
        remove_state = getattr(manager, 'remove_state_listener', None)
        if callable(remove_state):
            remove_state(on_state)
    return detach
