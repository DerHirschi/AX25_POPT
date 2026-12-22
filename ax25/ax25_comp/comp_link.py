"""
Online compression of one connection: switching (SP //COMP, TOP #HUF#), packing and unpacking of the frames, the
view for the GUI. No Tk. Format and handshake after berichte/COMP_REINRAUM.md; spec doc/protokolle/comp.md.

SP (SP, WinGT, LinKT, MCuT), one flag for both directions:
    on:  send '//COMP 1' plain, then both directions on. No answer is expected; receiving '//COMP 1' switches on.
         There is no answer to tell a failure, so start() needs peer_can (SID flag C or a //COMP line seen) or
         force=True (the user decides; DEV-Plan-Protokoll MUSS 2).
    off: send '//COMP 0' still packed, then both off; receiving '//COMP 0' switches off.
    Before a disconnect with compression on, '//COMP 0' (packed) goes out first.
    declined: a '//COMP 1' of a peer this station does not allow (allow_peer off): the peer has switched
         both directions on already (SP has no answer), so '//COMP 0' goes back packed and switches it off again;
         until then, at most DECLINE_WINDOW s, frames that pass the strict check are unpacked, all else is plain.
TOP, TX and RX apart; the lines <CR>#HUF:..#<CR> may come split over frames:
    #HUF:ON#  sent plain; the peer: TX and RX on, answers #HUF:1# (plain). Our TX waits for that answer: until
              then the connection holds the user text back (a peer without TOP sees no packed byte, MUSS 2).
              The switch waits for that answer however long it takes (over a digi it may take minutes; a peer
              that switched on would unpack plain text as Huffman): after ASK_TIMEOUT s only a notice (slow);
              the user gives up with //COMP OFF (then #HUF:NO# packed, so a peer that switched on goes off
              again) or the disconnect. A #HUF:1# without our open #HUF:ON# is a late answer and is ignored.
    #HUF:1#   the receiver's TX and RX on (the answer to our #HUF:ON#)
    #HUF:OFF# sent packed, our TX off at once; the peer answers #HUF:0# (packed), then TX and RX off
    #HUF:0#   the receiver's RX off (accepted always)
    #HUF:NO#  before a disconnect: both sides off at once, no answer
    Both send #HUF:ON# (or #HUF:OFF#) at the same moment: a collision counts as mutual confirmation, each takes
    the other's line as the answer and sends none. A peer that answers anyway (LinKT does): from the collision
    until one such frame was dropped, at most STRAY_WINDOW s, a frame that is only '#HUF:1#' in plain bytes (our
    RX is on) or only a packed '#HUF:0#' (our RX is off) is dropped before the decoder, CR/LF at its edges allowed;
    so are frames of CR/LF only. Outside the window the bytes are decoded as usual. The answer to our own request,
    and the collision, are taken without allow_peer (DEV-Plan-Protokoll B1-B4).

Requests of the peer ('//COMP 1', '//COMP ON/OFF', '#HUF:ON/1/OFF/NO#') act when allow_peer is set: switch on
and synchronise like WinSTOP. DEV-Koordination 2026-12-22: a global setting, on by default, overridable per
station in the UserDB (on/off/global); the connection passes the result. Compression changes no rights; the
protection is the hardened decoder. Switching off by the peer ('//COMP 0', '//COMP OFF' while on, '#HUF:OFF#',
'#HUF:0#', '#HUF:NO#') always acts. Without allow_peer the
request is only noted (peer_can, error) for the GUI.

Received control lines are evaluated after unpacking; a switch acts from the next frame on. Only a frame that
is the control line itself counts (COMP-T1): the line starts at the start of a frame (at most EDGE_MAX CR/LF
before it) and at most EDGE_MAX CR/LF follow its end in that frame (Security B1); it may run over several frames. A line quoted in a mail,
a forward or after other text in the same frame never switches (LineScanner).
"""
import re
import time
from typing import NamedTuple

from ax25.ax25_comp import huff_comp

FAMILY_SP = 'sp'
FAMILY_TOP = 'top'
FAMILIES = (FAMILY_SP, FAMILY_TOP)

ASK_TIMEOUT = 60.0          # s without #HUF:1#: a notice that the answer is slow; the switch keeps waiting
STRAY_WINDOW = ASK_TIMEOUT  # s after a TOP collision in which a stray answer of the peer is dropped (B2: over
                            # digis and DAMA at 1200 Bd the answer may take more than 10 s)
DECLINE_WINDOW = 300.0      # s after declining a '//COMP 1' in which strict SP frames of the peer are still unpacked
LINE_MAX = 32               # longest control line we look for; longer lines are plain text
EDGE_MAX = 2                # CR/LF before and after a control line in its frame (Security B1: a padding of CRs
                            # in someone else's text must not make a quoted line a frame of its own)
PACLEN_MAX = 255            # with compression on (LinKT cuts fixed pieces of 255)

_SP_RE = re.compile(rb'//COMP[ \t]+(1|0|ON|OFF)', re.IGNORECASE)
_TOP_RE = re.compile(rb'#HUF:(ON|OFF|NO|1|0)#')
_STRAY = {'on': re.compile(rb'[\r\n]*#HUF:1#[\r\n]*'), 'off': re.compile(rb'[\r\n]*#HUF:0#[\r\n]*')}
_CRLF_ONLY = re.compile(rb'[\r\n]{1,2}')
_SID_RE = re.compile(rb'\[([A-Za-z0-9_.]+)-([^\]\s$-]*-)?([A-Za-z0-9]*)(\$?)\]')
SP_NAMES = frozenset((b'SP', b'WINGT', b'LINKT', b'MCUT', b'POPT'))   # 'C' of a forward SID ('$') counts only with these
# the station ID of PoPT itself, '{' name '-' version '-' flags '}' (cli_station_ident_login.md 2.1): its 'C' counts
# only with these names, exactly (PLAN-PROTOKOLL>FILETRANSFER-10); 'C' in the {..} ID of other software never
POPT_ID_NAMES = frozenset((b'PoPT', b'PoPTNode', b'PoPT-Conv'))
_ID_RE = re.compile(rb'\{([^{}\r\n]+)\}')


class Out(NamedTuple):
    text: bytes
    packed: bool


def sid_family(sid) -> str:
    """ the family the peer offers in its SID ('' = none). SP family: flag C, in a SID with '$' (a box) only with a
        name of SP_NAMES (PLAN-PROTOKOLL>FILETRANSFER-8: 'C' of other boxes means something else). TOP: flag H, but
        only with the name TOP (in FBB SIDs H means hierarchical addresses). """
    if isinstance(sid, str):
        sid = sid.encode('latin-1', 'replace')
    m = _ID_RE.fullmatch(bytes(sid or b'')[:80].strip(b' \r\n'))
    if m:
        # '{PoPT-Conv-2.127-4C}': the flags are the last field, the version the one before, the name the rest
        parts = m.group(1).rsplit(b'-', 2)
        if len(parts) == 3 and parts[0] in POPT_ID_NAMES and b'C' in parts[2]:
            return FAMILY_SP
        return ''
    m = _SID_RE.search(bytes(sid or b'')[:80])
    if not m:
        return ''
    name, flags, box = m.group(1).upper(), m.group(3).upper(), bool(m.group(4))
    if b'C' in flags and (not box or name in SP_NAMES):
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


class LineScanner:
    """ the control line candidates of a received text stream: whole lines that are a frame of their own, with at
        most EDGE_MAX CR/LF before the line in its first frame and after it in its last frame (Security B1), also
        when they come split over frames. The buffer keeps at most LINE_MAX + 1 bytes. """

    def __init__(self):
        self._buf = b''         # start of the current line (for lines split over frames)
        self._ok = False        # the current line started at the start of a frame

    def reset(self):
        self._buf = b''
        self._ok = False

    def feed(self, data: bytes) -> list:
        lines = []
        data = bytes(data)
        pos = 0
        before = False          # this frame had text of its own before the current line
        lead = 0                # CR/LF of this frame before its first text
        for part in re.split(rb'(\r|\n)', data):
            pos += len(part)
            if part in (b'\r', b'\n'):
                if self._buf:
                    rest = data[pos:]           # after the CR/LF that ends the line
                    if self._ok and not rest.strip(b'\r\n') and len(rest) < EDGE_MAX:
                        lines.append(self._buf)
                    self._buf = b''
                elif not before:
                    lead += 1
            elif part:
                if not self._buf:
                    self._ok = not before and lead <= EDGE_MAX
                before = True
                self._buf = (self._buf + part)[:LINE_MAX + 1]
        return lines


class CompLink:
    """ compression state of one connection """

    def __init__(self, family: str = FAMILY_SP, codec_ready: bool = True, allow_peer: bool = True,
                 clock=time.monotonic):
        if family not in FAMILIES:
            raise ValueError(f'unknown compression family {family!r}')
        self.family = family
        self.codec_ready = bool(codec_ready)
        self.allow_peer = bool(allow_peer)
        self.answer_decline = True  # SP: answer a declined //COMP 1 with a packed //COMP 0 (ConnComp: only after an
                                    # offer in the peer's SID, Security B1 condition 2)
        self.tx = False             # what we send goes through the codec
        self.rx = False             # what we receive goes through the codec
        self.pending = ''           # TOP: 'on' / 'off' while our switch waits for the answer
        self.slow = False           # TOP: our #HUF:ON# waits longer than ASK_TIMEOUT s (notice only)
        self.peer_can = False       # the peer said it can (SID or a control line)
        self.error = ''
        self.tx_raw = self.tx_comp = self.rx_raw = self.rx_comp = 0
        self._since = 0.0
        self._stray = None          # TOP after a collision: ('on'|'off', until)
        self._decline_until = 0.0   # SP: we declined the peer's '//COMP 1', strict frames are still unpacked
        self._clock = clock
        self._lines = LineScanner()
        self._decoder = huff_comp.TopDecoder()

    # -- local commands
    def start(self, force: bool = False) -> list:
        """ //COMP ON, <F1>: the lines to send ([] if refused or already on, see error).
            SP without peer_can only with force (no answer would tell a peer without COMP). """
        if not self._may_switch():
            return []
        if self.tx and self.rx:
            return []
        if self.family == FAMILY_SP and not (self.peer_can or force):
            self.error = 'the peer has not offered //COMP; switch on anyway only if it has it'
            return []
        self.error = ''
        if self.family == FAMILY_SP:
            self._set(True, True)                   # '//COMP 1' goes out plain, all after it packed
            return [Out(_line(FAMILY_SP, '1'), False)]
        self.pending = 'on'                         # TOP: TX on with the answer; the text waits until then
        self.slow = False
        self._since = self._clock()
        return [Out(_line(FAMILY_TOP, 'ON'), False)]

    def stop(self, before_disconnect: bool = False) -> list:
        """ //COMP OFF, <F2>; before_disconnect: TOP #HUF:NO# (both sides off at once), SP //COMP 0 """
        if not (self.tx or self.rx or self.pending):
            return []
        if self.pending == 'on' and not before_disconnect:
            # the user gives our #HUF:ON# up: a peer that switched on (its #HUF:1# still on the way) unpacks what
            # comes, so #HUF:NO# goes packed and switches it off; a peer that stayed off sees one short packed line
            self._set(False, False)
            self.pending = ''
            self.slow = False
            self.error = ''
            return [Out(_line(FAMILY_TOP, 'NO'), True)]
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
            self.pending = ''                       # an open #HUF:ON# is given up: the held text goes plain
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

    def reset_lines(self):
        """ forget a started control line (received text that is not looked at, ConnComp busy) """
        self._lines.reset()

    def peer_offers(self, sid):
        """ SID of the peer: sets peer_can when it names this family """
        if sid_family(sid) == self.family:
            self.peer_can = True

    def check(self):
        """ call now and then: a TOP switch without an answer for ASK_TIMEOUT s is marked slow. It is not given
            up: a peer that switched on would unpack our plain text (Testwache R41, TOP over the digi) """
        if self.pending == 'on' and self._clock() - self._since > ASK_TIMEOUT:
            self.slow = True

    # -- frames
    def fill(self, data: bytes, paclen: int):
        """ (info field, n): user text while TX is on, the first n bytes of data in one whole unit / frame that
            fills PACLEN (COMP-FILL); the rest stays with the caller """
        frame, n = huff_comp.fill_frame(self.family, data, paclen)
        self.count(n, len(frame), tx=True)
        return frame, n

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
        if self.rx or self.declining():
            if self.family == FAMILY_SP:
                text = huff_comp.sp_unpack(frame)
                text = frame if text is None else text
            else:
                text = self._decoder.feed(frame)
            self.count(len(text), len(frame), tx=False)
        else:
            text = frame
        return text, self.feed(text)

    def declining(self) -> bool:
        """ SP: we declined the peer's '//COMP 1' lately; its strict frames are still unpacked """
        if not self._decline_until:
            return False
        if self._clock() > self._decline_until:
            self._decline_until = 0.0
            return False
        return True

    def _stray_line(self, frame: bytes) -> bool:
        """ TOP after a collision (DEV-Koordination COMP-H1, DEV-Plan-Protokoll B1-B4): a peer that answers anyway
            sends a plain #HUF:1# to our RX that is already on, or a packed #HUF:0# to our RX that is already off.
            Such a frame is dropped before the decoder (no rest bits stay behind); the window closes with it. """
        if self._stray is None:
            return False
        kind, until = self._stray
        if self._clock() > until or self.rx != (kind == 'on'):
            self._stray = None                      # B4: later the bytes are decoded as usual
            return False
        if _CRLF_ONLY.fullmatch(frame):
            return True                             # an edge CR of the line in a frame of its own: no packed text
        text = frame if kind == 'on' else huff_comp.TopDecoder().feed(frame)
        if _STRAY[kind].fullmatch(text):
            self._stray = None
            return True
        return False

    # -- received text
    def feed(self, data: bytes) -> list:
        """ looks for the control lines in the received (unpacked) text; returns the lines to send as an answer """
        out = []
        for line in self._lines.feed(data):
            out += self._control(line)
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
            self.error = ('the peer asks to switch compression on; not allowed for this station (no offer in its'
                          ' SID; to allow: enter the station as a person (SYSOP) in the UserDB, or set its COMP '
                          '"on")')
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
        if word == b'OFF':                          # remote command: switch off like a local //COMP OFF; always acts
            return self.stop()
        if self.tx and self.rx:
            return []                               # already on: nothing (also no answer to an answer)
        if not self._peer_may():
            if word == b'1' and self.codec_ready:
                # the peer may be on already (it switched with its line): its strict frames are unpacked for a while
                # (PLAN-PROTOKOLL>FILETRANSFER-9, also without an answer); after an offer '//COMP 0' packed switches
                # it off again, without one nothing is sent (Security B1 condition 2)
                self._decline_until = self._clock() + DECLINE_WINDOW
                if self.answer_decline:
                    return [Out(_line(FAMILY_SP, '0'), True)]
                self.error = ('the peer switched compression on and sends packed; not allowed here: it must switch '
                              'COMP off itself; to allow: enter the station as a person (SYSOP) in the UserDB, or set its '
                              'COMP "on"')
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
            self._set(True, True)
            self.pending = ''
            self.slow = False
            if word == b'ON':
                self._stray = ('on', self._clock() + STRAY_WINDOW)
            return []
        if self.pending == 'off' and word == b'OFF':
            self._set(False, False)                         # both switched off at the same moment: no answer
            self.pending = ''
            self._stray = ('off', self._clock() + STRAY_WINDOW)
            return []
        if word == b'1':
            return []                                       # no #HUF:ON# of ours open: a late answer, ignored
        if word == b'ON' and self.tx and self.rx:
            return []                                       # already on: a plain #HUF:1# would be garbage (N1)
        if word in (b'OFF', b'NO') and (self.tx or self.rx):
            pass                                            # switching off by the peer always acts
        elif (word == b'ON' or not self.rx) and not self._peer_may():
            return []                                       # ON always needs allow_peer, also with RX on (B7)
        if word == b'ON':
            answer = [Out(_line(FAMILY_TOP, '1'), False)]   # answered uncompressed, then TX and RX on
            self._set(True, True)
            self.pending = ''
            return answer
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
        """ comp_snapshot() of berichte/COMP_ANALYSE.md: plain values, safe to read from the GUI thread;
            slow: TOP 'ask' waits longer than ASK_TIMEOUT for #HUF:1# (DEV-GUI shows '>60 s', R42) """
        raw = self.tx_raw + self.rx_raw
        comp = self.tx_comp + self.rx_comp
        saved = round(100 * (raw - comp) / raw) if raw else 0
        return {'state': self.state(), 'family': self.family, 'peer_can': self.peer_can, 'error': self.error,
                'slow': bool(self.slow and self.pending == 'on'), 'saved_pct': saved, 'tx_raw': self.tx_raw, 'tx_comp': self.tx_comp,
                'rx_raw': self.rx_raw, 'rx_comp': self.rx_comp}


# -- monitor: display only, the raw frame stays in the monitor (DEV-Koordination decision 4)

def monitor_sp(frame: bytes):
    """ SP, per frame and without state: the plain text if the frame passes the strict check, else None.
        Takes binary frames (YAPP, AutoBIN) of links without COMP as packed too; SpMonitor does not. """
    return huff_comp.sp_unpack(frame)


class _Seq:
    """ N(S) of one direction like V(R): the frame in turn, a repetition (Go-back-N, T1) or a gap """

    def __init__(self, modulo: int = 8):
        self.modulo = int(modulo)
        self.next = None

    def take(self, ns) -> str:
        """ 'new', 'repeat' or 'gap' (frames not heard; then 'new' from there on) """
        if ns is None:
            return 'new'
        ns = int(ns) % self.modulo
        if self.next is None or ns == self.next:
            self.next = (ns + 1) % self.modulo
            return 'new'
        if (self.next - ns) % self.modulo <= self.modulo // 2:
            return 'repeat'                         # behind V(R): seen already
        self.next = (ns + 1) % self.modulo
        return 'gap'


class SpMonitor:
    """ SP for one direction of one connection: decodes from a plain '//COMP 1' of this sender on, until the
        (packed) '//COMP 0'. Repeated I frames are skipped; with COMP off nothing is taken for packed. """

    def __init__(self, modulo: int = 8):
        self.on = False
        self._lines = LineScanner()
        self._seq = _Seq(modulo)

    def feed(self, frame: bytes, ns=None):
        """ the plain text when the frame was packed, None when it is shown as it is """
        if self._seq.take(ns) == 'repeat':
            return None
        frame = bytes(frame)
        text = huff_comp.sp_unpack(frame) if self.on else None
        for line in self._lines.feed(frame if text is None else text):
            m = _SP_RE.fullmatch(line.strip(b' \t'))
            if m and m.group(1).upper() in (b'1', b'ON') and text is None:
                self.on = True
            elif m and m.group(1).upper() in (b'0', b'OFF'):
                self.on = False
        return text


class TopMonitor:
    """ TOP for one direction of one connection: decodes from a plain '#HUF:ON#'/'#HUF:1#' of this sender on, until
        '#HUF:OFF#'/'#HUF:0#'/'#HUF:NO#' (those come packed). N(S) is followed like V(R): a repetition is skipped;
        after a gap (a frame not heard) the stream is out of step, so it is shown raw until the next switch-on. """

    def __init__(self, modulo: int = 8):
        self.on = False
        self._dec = huff_comp.TopDecoder()
        self._lines = LineScanner()
        self._seq = _Seq(modulo)

    def feed(self, frame: bytes, ns=None):
        """ the plain text when the frame was packed, None when it is shown as it is """
        seq = self._seq.take(ns)
        if seq == 'repeat':
            return None
        if seq == 'gap':
            self.on = False
        frame = bytes(frame)
        text = self._dec.feed(frame) if self.on else None
        for line in self._lines.feed(frame if text is None else text):
            m = _TOP_RE.fullmatch(line.strip(b' \t'))
            if m and m.group(1) in (b'ON', b'1') and not self.on:
                self.on = True
                self._dec.reset()
            elif m and m.group(1) in (b'OFF', b'0', b'NO'):
                self.on = False
        return text
