"""
Switching of the online compression of one connection: handshake and state, no codec, no Tk.

Two families, after their manuals (AGENTS/spezifikationen/handbuecher_sp_stop_top/):

SP (also WinGT, LinKT, ...), command //COMP (SP 9.75 COMP.HLW, SP 9.00 manual):
    on:  we send '//COMP 1' and wait; the peer switches TX and RX on and sends '//COMP 1' back; on that answer we
         switch TX and RX on. Off the same with '//COMP 0'. No new switch while one is under way.
TOP, sequences <CR>#HUF:..#<CR> (TOP 1.70b online help, section 'Protokoll der TOP-Onlinekomprimierung'):
    on:  we send #HUF:ON# uncompressed, then our TX is on; the peer switches TX and RX on and answers #HUF:1#
         (still uncompressed); on #HUF:1# our RX goes on.
    off: we send #HUF:OFF# (still compressed), then our TX is off; the peer answers #HUF:0# (still compressed),
         then switches TX and RX off; on #HUF:0# our RX goes off.
    #HUF:NO# (before a disconnect): both sides switch TX and RX off at once, no answer.
    The sequences may be split over several frames.

The class gives back what to send as Out(text, packed): packed=True means 'through the codec'. The connection
does the packing (step 3, after the format from the clean-room description COMP_REINRAUM.md). Without a codec
(codec_ready=False) nothing is switched on: start() is refused and a request of the peer is not answered
(fail-closed: an answer would make the peer send data we cannot read).

Open points (wait for COMP_REINRAUM.md, marked SP_OPEN below): whether SP sends its '//COMP 1' answer and the
'//COMP 0' packed or plain, and when exactly each side switches. Until then SP behaves like TOP: on-requests and
their answers plain, off-requests and their answers packed.
"""
import re
import time
from typing import NamedTuple

FAMILY_SP = 'sp'
FAMILY_TOP = 'top'
FAMILIES = (FAMILY_SP, FAMILY_TOP)

ASK_TIMEOUT = 60.0          # s without an answer: the switch failed
LINE_MAX = 32               # longest control line we look for; longer lines are plain text

_SP_RE = re.compile(rb'//COMP ([01])')
_TOP_RE = re.compile(rb'#HUF:(ON|OFF|NO|1|0)#')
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


def _line(family: str, word: str) -> bytes:
    if family == FAMILY_SP:
        return b'//COMP ' + word.encode() + b'\r'
    return b'\r#HUF:' + word.encode() + b'#\r'


class CompLink:
    """ compression state of one connection """

    def __init__(self, family: str = FAMILY_SP, codec_ready: bool = False, clock=time.monotonic):
        if family not in FAMILIES:
            raise ValueError(f'unknown compression family {family!r}')
        self.family = family
        self.codec_ready = bool(codec_ready)
        self.tx = False             # what we send goes through the codec
        self.rx = False             # what we receive goes through the codec
        self.pending = ''           # 'on' / 'off' while our switch waits for the answer
        self.peer_can = False       # the peer said it can (SID or a request of its own)
        self.error = ''
        self.tx_raw = self.tx_comp = self.rx_raw = self.rx_comp = 0
        self._since = 0.0
        self._clock = clock
        self._buf = b''             # start of the current received line (for sequences split over frames)

    # -- local commands
    def start(self) -> list:
        """ //COMP ON, <F1>: the lines to send ([] if refused, see error) """
        if not self._may_switch():
            return []
        if self.tx and self.rx:
            return []
        self.error = ''
        self.pending = 'on'
        self._since = self._clock()
        out = [Out(_line(self.family, 'ON' if self.family == FAMILY_TOP else '1'), False)]
        if self.family == FAMILY_TOP:
            self.tx = True          # TOP: everything after #HUF:ON# is already packed
        return out

    def stop(self, before_disconnect: bool = False) -> list:
        """ //COMP OFF, <F2>; before_disconnect: TOP #HUF:NO#, both sides off at once without an answer """
        if not (self.tx or self.rx or self.pending):
            return []
        if self.pending and not before_disconnect:
            self.error = 'a switch is still under way'
            return []
        packed = self.tx
        self.error = ''
        if before_disconnect and self.family == FAMILY_TOP:
            self._all_off()
            return [Out(_line(FAMILY_TOP, 'NO'), packed)]
        self.pending = 'off'
        self._since = self._clock()
        self.tx = False
        return [Out(_line(self.family, 'OFF' if self.family == FAMILY_TOP else '0'), packed)]

    def set(self, tx: bool, rx: bool):
        """ TOP <F3>/<F4>: one direction alone, without telling the peer (for tests and to get back in step) """
        if (tx or rx) and not self.codec_ready:
            self.error = 'no codec'
            return
        self.tx, self.rx = bool(tx), bool(rx)
        self.pending = ''
        self.error = ''

    def peer_offers(self, sid):
        """ SID of the peer: sets peer_can when it names this family """
        if sid_family(sid) == self.family:
            self.peer_can = True

    def check(self) -> list:
        """ call now and then: a switch without an answer for ASK_TIMEOUT s is given up """
        if self.pending and self._clock() - self._since > ASK_TIMEOUT:
            was = self.pending
            self._all_off()
            self.error = f'no answer to the switch {was}'
        return []

    # -- received text (already unpacked by the connection when rx is on)
    def feed(self, data: bytes) -> list:
        """ looks for the control lines in the received text; returns the lines to send as an answer """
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
            return self._sp(m.group(1)) if m else []
        m = _TOP_RE.fullmatch(line)
        return self._top(m.group(1)) if m else []

    def _sp(self, word: bytes) -> list:
        self.peer_can = True
        if word == b'1':
            if self.pending == 'on':                # the answer to our request
                self.pending = ''
                self.tx = self.rx = True
                return []
            if self.tx and self.rx:                 # already on: never answer an answer (no ping-pong)
                return []
            if not self.codec_ready:
                self.error = 'peer asks for compression, no codec'
                return []
            self.tx = self.rx = True                # SP_OPEN: answer plain, then on
            return [Out(_line(FAMILY_SP, '1'), False)]
        if self.pending == 'off':
            self._all_off()
            return []
        if not (self.tx or self.rx):
            return []
        packed = self.tx                            # SP_OPEN: answer still packed, then off
        self._all_off()
        return [Out(_line(FAMILY_SP, '0'), packed)]

    def _top(self, word: bytes) -> list:
        self.peer_can = True
        if word == b'ON':
            if not self.codec_ready:
                self.error = 'peer asks for compression, no codec'
                return []
            answer = [Out(_line(FAMILY_TOP, '1'), False)]   # answered uncompressed, then TX and RX on
            self.tx = self.rx = True
            self.pending = ''
            return answer
        if word == b'OFF':
            answer = [Out(_line(FAMILY_TOP, '0'), self.tx)]  # answered still compressed, then off
            self._all_off()
            return answer
        if word == b'NO':
            self._all_off()
            return []
        if word == b'1':
            if self.codec_ready:
                self.rx = True
            if self.pending == 'on':
                self.pending = ''
            return []
        self.rx = False                                     # '0'
        if self.pending == 'off':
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

    def _all_off(self):
        self.tx = self.rx = False
        self.pending = ''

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
