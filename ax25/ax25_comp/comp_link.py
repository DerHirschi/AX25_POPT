"""
Online compression of one connection: switching (SP //COMP, TOP #HUF#), packing and unpacking of the frames, the
view for the GUI. No Tk. Format and handshake after berichte/COMP_REINRAUM.md; spec doc/protokolle/comp.md.

SP (SP, WinGT, LinKT, MCuT), one flag for both directions:
    on:  send '//COMP 1' plain, then both directions on. No answer is expected; receiving '//COMP 1' switches on.
    off: send '//COMP 0' still packed, then both off; receiving '//COMP 0' switches off.
    Before a disconnect with compression on, '//COMP 0' (packed) goes out first.
TOP, TX and RX apart; the lines <CR>#HUF:..#<CR> may come split over frames:
    #HUF:ON#  sent plain, our TX on at once; the peer: TX and RX on, answers #HUF:1# (plain)
    #HUF:1#   the receiver's RX on
    #HUF:OFF# sent packed, our TX off at once; the peer answers #HUF:0# (packed), then TX and RX off
    #HUF:0#   the receiver's RX off (accepted always)
    #HUF:NO#  before a disconnect: both sides off at once, no answer
    Both send #HUF:ON# (or #HUF:OFF#) at the same moment: a collision counts as mutual confirmation, each takes
    the other's line as the answer and sends none. A peer that answers anyway: for STRAY_WINDOW s / STRAY_FRAMES
    frames a frame that is only a control line (plain #HUF:1# with our RX on, packed #HUF:0# with our RX off) is
    dropped, not decoded. The answer to our own request is taken without allow_peer.

Requests of the peer ('//COMP 1', '//COMP ON/OFF', '#HUF:ON/1/OFF/NO#') act when allow_peer is set: switch on
and synchronise like WinSTOP. DEV-Koordination 2026-12-22: a global setting, on by default, overridable per
station in the UserDB (on/off/global); the connection passes the result. Compression changes no rights; the
protection is the hardened decoder. Switching off by the peer and '#HUF:0#' always act. Without allow_peer the
request is only noted (peer_can, error) for the GUI.

Received control lines are evaluated after unpacking; a switch acts from the next frame on.
"""
import re
import time
from typing import NamedTuple

from ax25.ax25_comp import huff_comp

FAMILY_SP = 'sp'
FAMILY_TOP = 'top'
FAMILIES = (FAMILY_SP, FAMILY_TOP)

ASK_TIMEOUT = 60.0          # s without #HUF:1#: TOP switch failed
STRAY_WINDOW = 10.0         # s after a TOP collision in which a stray control line of the peer is dropped
STRAY_FRAMES = 3            # ... and at most this many received frames
LINE_MAX = 32               # longest control line we look for; longer lines are plain text
PACLEN_MAX = 255            # with compression on (SP: PACLEN 256 does not go with //COMP)

_SP_RE = re.compile(rb'//COMP[ \t]+(1|0|ON|OFF)', re.IGNORECASE)
_TOP_RE = re.compile(rb'#HUF:(ON|OFF|NO|1|0)#')
_TOP_FRAME = re.compile(rb'[\r\n]*#HUF:(?:ON|OFF|NO|1|0)#[\r\n]*')     # a frame that is only a control line
_SID_RE = re.compile(rb'\[([A-Za-z0-9_.]+)-([^\]\s$-]*-)?([A-Za-z0-9]*)\$\]')


class Out(NamedTuple):
    text: bytes
    packed: bool


def sid_family(sid) -> str:
    """ the family the peer offers in its SID ('' = none). SP family: flag C. TOP: flag H, but only with the name
        TOP (in FBB SIDs H means hierarchical addresses). """
    if isinstance(sid, str):
        sid = sid.encode('latin-1', 'replace')
    m = _SID_RE.search(bytes(sid or b'')[:80])
    if not m:
        return ''
    name, flags = m.group(1).upper(), m.group(3).upper()
    if b'C' in flags:
        return FAMILY_SP
    if b'H' in flags and name.startswith(b'TOP'):
        return FAMILY_TOP
    return ''


def limit_paclen(paclen: int):
    """ (PACLEN to use while compression is on, True if it had to be lowered: tell the user) """
    paclen = int(paclen)
    return (PACLEN_MAX, True) if paclen > PACLEN_MAX else (paclen, False)


def _line(family: str, word: str) -> bytes:
    if family == FAMILY_SP:
        return b'//COMP ' + word.encode() + b'\r'
    return b'\r#HUF:' + word.encode() + b'#\r'


class CompLink:
    """ compression state of one connection """

    def __init__(self, family: str = FAMILY_SP, codec_ready: bool = True, allow_peer: bool = True,
                 clock=time.monotonic):
        if family not in FAMILIES:
            raise ValueError(f'unknown compression family {family!r}')
        self.family = family
        self.codec_ready = bool(codec_ready)
        self.allow_peer = bool(allow_peer)
        self.tx = False             # what we send goes through the codec
        self.rx = False             # what we receive goes through the codec
        self.pending = ''           # TOP: 'on' / 'off' while our switch waits for the answer
        self.peer_can = False       # the peer said it can (SID or a control line)
        self.error = ''
        self.tx_raw = self.tx_comp = self.rx_raw = self.rx_comp = 0
        self._since = 0.0
        self._stray = None          # TOP after a collision: ('on'|'off', until, frames left)
        self._clock = clock
        self._buf = b''             # start of the current received line (for lines split over frames)
        self._decoder = huff_comp.TopDecoder()

    # -- local commands
    def start(self) -> list:
        """ //COMP ON, <F1>: the lines to send ([] if refused or already on, see error) """
        if not self._may_switch():
            return []
        if self.tx and self.rx:
            return []
        self.error = ''
        if self.family == FAMILY_SP:
            self._set(True, True)                   # '//COMP 1' goes out plain, all after it packed
            return [Out(_line(FAMILY_SP, '1'), False)]
        self.pending = 'on'
        self._since = self._clock()
        self.tx = True                              # TOP: everything after #HUF:ON# is already packed
        return [Out(_line(FAMILY_TOP, 'ON'), False)]

    def stop(self, before_disconnect: bool = False) -> list:
        """ //COMP OFF, <F2>; before_disconnect: TOP #HUF:NO# (both sides off at once), SP //COMP 0 """
        if not (self.tx or self.rx or self.pending):
            return []
        if self.pending and not before_disconnect:
            self.error = 'a switch is still under way'
            return []
        self.error = ''
        packed = self.tx
        if self.family == FAMILY_SP:
            self._set(False, False)
            return [Out(_line(FAMILY_SP, '0'), packed)]
        if before_disconnect:
            self._set(False, False)
            return [Out(_line(FAMILY_TOP, 'NO'), packed)] if packed else []
        self.pending = 'off'
        self._since = self._clock()
        self.tx = False
        return [Out(_line(FAMILY_TOP, 'OFF'), packed)]

    def set(self, tx: bool, rx: bool):
        """ TOP <F3>/<F4>: one direction alone, without telling the peer (also to get back in step) """
        if (tx or rx) and not self.codec_ready:
            self.error = 'no codec'
            return
        self._set(bool(tx), bool(rx))
        self.pending = ''
        self.error = ''

    def peer_offers(self, sid):
        """ SID of the peer: sets peer_can when it names this family """
        if sid_family(sid) == self.family:
            self.peer_can = True

    def check(self):
        """ call now and then: a TOP switch without an answer for ASK_TIMEOUT s is given up """
        if self.pending and self._clock() - self._since > ASK_TIMEOUT:
            was = self.pending
            self._set(False, False)
            self.pending = ''
            self.error = f'no answer to the switch {was}'

    # -- frames
    def pack(self, data: bytes, paclen: int) -> list:
        """ the info fields for data that goes out packed (tx on, or an Out with packed=True) """
        data = bytes(data)
        if self.family == FAMILY_SP:
            frames = huff_comp.sp_frames(data, paclen)
        else:
            frames = huff_comp.top_frames(data, paclen)
        self.count(len(data), sum(map(len, frames)), tx=True)
        return frames

    def receive(self, frame: bytes):
        """ (text, answers) for one received info field: unpacked when rx is on (SP: a frame that fails the strict
            check is taken as it is), then the control lines are looked for. """
        frame = bytes(frame)
        if self._stray_line(frame):
            return b'', []
        if self.rx:
            if self.family == FAMILY_SP:
                text = huff_comp.sp_unpack(frame)
                text = frame if text is None else text
            else:
                text = self._decoder.feed(frame)
            self.count(len(text), len(frame), tx=False)
        else:
            text = frame
        return text, self.feed(text)

    def _stray_line(self, frame: bytes) -> bool:
        """ TOP, shortly after a collision (DEV-Koordination, COMP-H1): a peer that answers anyway sends a plain
            #HUF:1# to our RX that is already on, or a packed #HUF:0# to our RX that is already off. Such a frame is
            taken as the control line it is and dropped, not decoded. """
        if self._stray is None:
            return False
        kind, until, left = self._stray
        if left <= 0 or self._clock() > until:
            self._stray = None
            return False
        self._stray = (kind, until, left - 1)
        if kind == 'on' and self.rx:
            return bool(_TOP_FRAME.fullmatch(frame))
        if kind == 'off' and not self.rx:
            return bool(_TOP_FRAME.fullmatch(huff_comp.TopDecoder().feed(frame)))
        return False

    # -- received text
    def feed(self, data: bytes) -> list:
        """ looks for the control lines in the received (unpacked) text; returns the lines to send as an answer """
        out = []
        for part in re.split(rb'(\r|\n)', bytes(data)):
            if part in (b'\r', b'\n'):
                out += self._control(self._buf)
                self._buf = b''
            elif part:
                self._buf = (self._buf + part)[:LINE_MAX + 1]
        return out

    def _control(self, line: bytes) -> list:
        line = line.strip(b' \t')
        if not line or len(line) > LINE_MAX:
            return []
        if self.family == FAMILY_SP:
            m = _SP_RE.fullmatch(line)
            return self._sp(m.group(1).upper()) if m else []
        m = _TOP_RE.fullmatch(line)
        return self._top(m.group(1)) if m else []

    def _peer_may(self) -> bool:
        if not self.allow_peer:
            self.error = 'the peer asks to switch compression; not allowed for this station'
            return False
        if not self.codec_ready:
            self.error = 'peer asks for compression, no codec'
            return False
        return True

    def _sp(self, word: bytes) -> list:
        self.peer_can = True
        if word == b'0':
            self._set(False, False)
            return []
        if word == b'OFF':                          # remote command: switch off like a local //COMP OFF
            return self.stop() if self._peer_may() else []
        if self.tx and self.rx:
            return []                               # already on: nothing (also no answer to an answer)
        if not self._peer_may():
            return []
        if word == b'1':
            self._set(True, True)
            return []
        return self.start()                         # '//COMP ON' as a remote command

    def _top(self, word: bytes) -> list:
        self.peer_can = True
        if word == b'0':
            self.rx = False
            if self.pending == 'off':
                self.pending = ''
            return []
        if self.pending == 'on' and word in (b'1', b'ON'):
            # the answer to our #HUF:ON#, or the peer switched on at the same moment: then its plain #HUF:1#
            # would meet our RX already on (Testwache COMP-H1), so no answer; our own request needs no allow_peer
            self._set(self.tx, True)
            self.pending = ''
            if word == b'ON':
                self._stray = ('on', self._clock() + STRAY_WINDOW, STRAY_FRAMES)
            return []
        if self.pending == 'off' and word == b'OFF':
            self._set(False, False)                         # both switched off at the same moment: no answer
            self.pending = ''
            self._stray = ('off', self._clock() + STRAY_WINDOW, STRAY_FRAMES)
            return []
        if not self.rx and not self._peer_may():
            return []
        if word == b'ON':
            answer = [Out(_line(FAMILY_TOP, '1'), False)]   # answered uncompressed, then TX and RX on
            self._set(True, True)
            self.pending = ''
            return answer
        if word == b'1':
            self._set(self.tx, True)
            return []
        if word == b'OFF':
            answer = [Out(_line(FAMILY_TOP, '0'), self.tx)]  # answered still compressed, then off
            self._set(False, False)
            self.pending = ''
            return answer
        self._set(False, False)                             # 'NO'
        self.pending = ''
        return []

    def _may_switch(self) -> bool:
        if not self.codec_ready:
            self.error = 'no codec'
            return False
        if self.pending:
            self.error = 'a switch is still under way'
            return False
        return True

    def _set(self, tx: bool, rx: bool):
        if rx and not self.rx:
            self._decoder.reset()                       # TOP: the decoder starts fresh when RX goes on
        self.tx, self.rx = tx, rx

    # -- counters and the view for the GUI
    def count(self, raw: int, comp: int, tx: bool):
        """ bytes before and after the codec, per direction """
        if tx:
            self.tx_raw += max(0, int(raw))
            self.tx_comp += max(0, int(comp))
        else:
            self.rx_raw += max(0, int(raw))
            self.rx_comp += max(0, int(comp))

    def state(self) -> str:
        if self.error:
            return 'err'
        if self.pending:
            return 'ask'
        if self.tx and self.rx:
            return 'on'
        if self.rx:
            return 'rx'
        if self.tx:
            return 'tx'
        return 'off'

    def snapshot(self) -> dict:
        """ comp_snapshot() of berichte/COMP_ANALYSE.md: plain values, safe to read from the GUI thread """
        raw = self.tx_raw + self.rx_raw
        comp = self.tx_comp + self.rx_comp
        saved = round(100 * (raw - comp) / raw) if raw else 0
        return {'state': self.state(), 'family': self.family, 'peer_can': self.peer_can, 'error': self.error,
                'saved_pct': saved, 'tx_raw': self.tx_raw, 'tx_comp': self.tx_comp,
                'rx_raw': self.rx_raw, 'rx_comp': self.rx_comp}


# -- monitor: display only, the raw frame stays in the monitor (DEV-Koordination decision 4)

def monitor_sp(frame: bytes):
    """ SP, per frame and without state: the plain text if the frame passes the strict check, else None """
    return huff_comp.sp_unpack(frame)


class TopMonitor:
    """ TOP for one direction of one connection: decodes from a plain '#HUF:ON#'/'#HUF:1#' of this sender on, until
        '#HUF:OFF#'/'#HUF:0#'/'#HUF:NO#' (those come packed). A repeated I frame (same N(S)) is skipped. """

    def __init__(self):
        self.on = False
        self._dec = huff_comp.TopDecoder()
        self._buf = b''
        self._last_ns = None

    def feed(self, frame: bytes, ns=None):
        """ the plain text when the frame was packed, None when it is shown as it is """
        if ns is not None:
            if ns == self._last_ns:
                return None
            self._last_ns = ns
        frame = bytes(frame)
        text = self._dec.feed(frame) if self.on else None
        for part in re.split(rb'(\r|\n)', frame if text is None else text):
            if part in (b'\r', b'\n'):
                m = _TOP_RE.fullmatch(self._buf.strip(b' \t'))
                self._buf = b''
                if m and m.group(1) in (b'ON', b'1') and not self.on:
                    self.on = True
                    self._dec.reset()
                elif m and m.group(1) in (b'OFF', b'0', b'NO'):
                    self.on = False
            elif part:
                self._buf = (self._buf + part)[:LINE_MAX + 1]
        return text
