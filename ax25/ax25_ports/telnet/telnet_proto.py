"""
Telnet codec for the PoPT Telnet port (RFC 854 / 856 BINARY / 857 ECHO / 858 SUPPRESS-GO-AHEAD).

Pure functions and small state machines, no sockets, no PoPT imports.

* TelnetDecoder  – removes IAC commands from the client stream and answers option requests
                   (everything is refused except ECHO/SGA if the server offered them itself, and
                   TRANSMIT-BINARY after the login: allow_binary()). feed_parts() tells binary from text.
                   Works for real telnet clients and for raw TCP clients (nc, scripts, agents)
                   that never send IAC.
* LineEditor     – turns the cleaned byte stream into lines: CR LF, CR NUL, CR or LF end a line,
                   BS/DEL delete the last byte, the line length is limited.
* encode_output  – PoPT/AX.25 text (CR line ends) -> telnet (CR LF, IAC doubled); binary: IAC doubled only.
"""

import logging
import re
import time

_EOL = re.compile(rb'\r\n|\n\r|\r|\n')     # as fnc/line_end (no PoPT imports here)
_log = logging.getLogger('PoPT')            # the logger of cfg/logger_config by its name (no PoPT import)
# TN83-1 (KOORDINATION>CORE-335): refused DOs answered per option in REFUSE_WINDOW_S at most, then quiet (ping-pong)
REFUSE_MAX = 3
REFUSE_WINDOW_S = 10.0
IAC = 255
DONT = 254
DO = 253
WONT = 252
WILL = 251
SB = 250
GA = 249
EL = 248
EC = 247
AYT = 246
AO = 245
IP = 244
BRK = 243
DM = 242
NOP = 241
SE = 240

OPT_BINARY = 0           # RFC 856 TRANSMIT-BINARY: 8-bit transparent data (PRP, YAPP, DIDADIT, COMP)
OPT_ECHO = 1
OPT_SGA = 3

MAX_SB_LEN = 512          # sub negotiation longer than this is dropped up to its IAC SE (garbage / attack)
KILL_LINE = 0x15           # Ctrl-U / IAC EL: the line editor drops the line typed so far
AYT_ANSWER = b'\r\n[Yes]\r\n'  # RFC 854 'Are You There' (KOORDINATION decision B, R42)
AYT_MIN_GAP = 1.0         # at most one answer per second: a flood of AYT must not become a flood of output
MAX_LINE_LEN = 1024       # longer input lines are cut to this length, the rest up to the line end is dropped

_ST_DATA = 0
_ST_IAC = 1
_ST_OPT = 2
_ST_SB = 3
_ST_SB_IAC = 4
_ST_SKIP = 5              # over-long sub negotiation: drop everything up to IAC SE
_ST_SKIP_IAC = 6


def iac_cmd(cmd: int, opt: int) -> bytes:
    return bytes((IAC, cmd, opt))


def will_echo() -> bytes:
    """ Server echoes (= the client stops its local echo, used to hide the password). """
    return iac_cmd(WILL, OPT_ECHO) + iac_cmd(WILL, OPT_SGA)


def wont_echo() -> bytes:
    """ The server echoes no more, and takes SUPPRESS-GO-AHEAD back too (CORE-323, live): with SGA still on the
    client stayed in character mode, echoed itself and showed CR/DEL as ^M/^? after the login. Both off = the
    client's line mode again (local editing, the backspace works). """
    return iac_cmd(WONT, OPT_ECHO) + iac_cmd(WONT, OPT_SGA)


class TelnetDecoder:
    """ Strips telnet commands from the client stream; collects the answers to send back. """

    def __init__(self, clock=time.monotonic):
        self._state = _ST_DATA
        self._clock = clock
        self._ayt_next = 0.0
        self._cmd = 0
        self._sb_len = 0
        # options the server itself offered (WILL sent) and the client may accept with DO
        self._offered = set()
        # last answer per (direction, option) – answer each change only once (RFC 854 loop rule)
        self._answered = {}
        # TN83-1: options whose DO was refused with a WONT and no DONT came since (a repeated DO: no answer);
        # a DONT of the client or a change of the server (offer) clears it
        self._refused = set()
        self._refuse_times = {}         # option -> times of the WONTs to its DOs (REFUSE_MAX in REFUSE_WINDOW_S)
        self._refuse_quiet = set()      # options over the limit (one log line each)
        self.seen_iac = False           # client speaks telnet (not a raw TCP client)
        # RFC 856, each direction on its own; only after the login (allow_binary), never in the login dialog
        self.binary_allowed = False
        self.rx_binary = False          # the client sends binary (it said WILL, we answered DO)
        self.tx_binary = False          # we send binary (it said DO, we answered WILL)

    def allow_binary(self, allow: bool = True):
        """ Logged in: TRANSMIT-BINARY may be switched on from now on (KOORDINATION>TELNET-23). """
        self.binary_allowed = bool(allow)
        if not allow:
            self.rx_binary = self.tx_binary = False

    def offer(self, opt: int, enable: bool):
        """ Remember a WILL/WONT the server sends, so the client's DO/DONT is not answered again. """
        if enable:
            self._offered.add(opt)
            self._answered[('do', opt)] = WILL
        else:
            self._offered.discard(opt)
            self._answered[('do', opt)] = WONT
        self._refused.discard(opt)

    def feed(self, data: bytes):
        """ -> (clean data bytes, answer bytes for the client). Never raises. """
        parts, answer = self.feed_parts(data)
        return b''.join(part for _binary, part in parts), answer

    def feed_parts(self, data: bytes):
        """ -> ([(binary, clean bytes), ...], answer bytes). A new part starts where the client switches
        TRANSMIT-BINARY (RFC 856: from the byte after the IAC WILL/WONT on). Never raises. """
        parts = []
        binary = self.rx_binary
        out = bytearray()
        answer = bytearray()
        for byte in bytes(data or b''):
            state = self._state
            if state == _ST_DATA:
                if byte == IAC:
                    self._state = _ST_IAC
                    self.seen_iac = True
                else:
                    out.append(byte)
            elif state == _ST_IAC:
                if byte == IAC:
                    out.append(IAC)                     # escaped 0xFF data byte
                    self._state = _ST_DATA
                elif byte in (WILL, WONT, DO, DONT):
                    self._cmd = byte
                    self._state = _ST_OPT
                elif byte == SB:
                    self._sb_len = 0
                    self._state = _ST_SB
                elif byte < SE:
                    # no telnet command (RFC 854 knows 240..255 only): a raw client (nc, socat) sending Latin-1
                    # 'y diaeresis' (0xFF) - keep both bytes as data (R42 bug hunt: before, both were lost)
                    out.append(IAC)
                    out.append(byte)
                    self._state = _ST_DATA
                else:
                    # RFC 854 (telnet bug hunt R42): EC = erase the last character (a BS for the line editor),
                    # EL = erase the line (Ctrl-U); in binary mode the data stays untouched.
                    # AYT: a visible answer, at most one per AYT_MIN_GAP (decision B, R42)
                    # NOP, GA, IP, BRK, DM ...: ignored
                    if byte == EC and not binary:
                        out.append(0x08)
                    elif byte == EL and not binary:
                        out.append(KILL_LINE)
                    elif byte == AYT:
                        now = self._clock()
                        if now >= self._ayt_next:
                            self._ayt_next = now + AYT_MIN_GAP
                            answer += AYT_ANSWER
                    self._state = _ST_DATA
            elif state == _ST_OPT:
                answer += self._negotiate(self._cmd, byte)
                self._state = _ST_DATA
                if self.rx_binary != binary:
                    if out:
                        parts.append((binary, bytes(out)))
                        out = bytearray()
                    binary = self.rx_binary
            elif state == _ST_SB:
                self._sb_len += 1
                if byte == IAC:
                    self._state = _ST_SB_IAC
                elif self._sb_len > MAX_SB_LEN:
                    # never hand the rest to the line editor: as login input every 1024 bytes
                    # would count as a failed login and lock the client's IP (hardening)
                    self._state = _ST_SKIP
            elif state == _ST_SB_IAC:
                self._state = _ST_DATA if byte == SE else _ST_SB
            elif state == _ST_SKIP:
                if byte == IAC:
                    self._state = _ST_SKIP_IAC
            else:   # _ST_SKIP_IAC
                self._state = _ST_DATA if byte == SE else _ST_SKIP
        if out or not parts:
            parts.append((binary, bytes(out)))
        return parts, bytes(answer)

    def _negotiate(self, cmd: int, opt: int) -> bytes:
        if opt == OPT_BINARY and self.binary_allowed:
            if cmd in (DO, DONT):
                key, reply = ('do', opt), (WILL if cmd == DO else WONT)
                self.tx_binary = cmd == DO
            else:
                key, reply = ('will', opt), (DO if cmd == WILL else DONT)
                self.rx_binary = cmd == WILL
            if self._answered.get(key) == reply:
                return b''
            self._answered[key] = reply
            return iac_cmd(reply, opt)
        if cmd in (DO, DONT):
            key = ('do', opt)
            reply = WILL if (cmd == DO and opt in self._offered) else WONT
            if cmd == DO and reply == WONT:
                # TN83-1 (RFC 854, KOORDINATION>CORE-335): a DO is a request, refused with WONT also when the
                # server's own last word was WONT (after the login DO ECHO got no answer: the server had taken ECHO
                # back itself), and a DO after a DONT is a new one. Only the same DO again, with no DONT between,
                # gets no answer. Against ping-pong at most REFUSE_MAX answers per option in REFUSE_WINDOW_S
                if opt in self._refused:
                    return b''
                self._refused.add(opt)
                self._answered[key] = WONT
                return iac_cmd(WONT, opt) if self._refuse_allowed(opt) else b''
            if cmd == DONT:
                self._refused.discard(opt)
        else:
            key = ('will', opt)
            reply = DONT        # the server never wants the client to do an option
        if self._answered.get(key) == reply:
            return b''
        self._answered[key] = reply
        return iac_cmd(reply, opt)


    def _refuse_allowed(self, opt: int) -> bool:
        now = self._clock()
        times = [t for t in self._refuse_times.get(opt, ()) if now - t < REFUSE_WINDOW_S]
        if len(times) >= REFUSE_MAX:
            if opt not in self._refuse_quiet:
                self._refuse_quiet.add(opt)
                _log.info(f'Telnet: client flips option {opt} (DO/DONT): no more answers for {REFUSE_WINDOW_S:.0f} s')
            self._refuse_times[opt] = times
            return False
        self._refuse_quiet.discard(opt)
        times.append(now)
        self._refuse_times[opt] = times
        return True


class LineEditor:
    """ Collects input bytes into lines (without line end). """

    def __init__(self, max_len: int = MAX_LINE_LEN):
        self._buf = bytearray()
        self._max_len = int(max_len)
        self._after_cr = False
        self._after_lf = False      # TN83-2: LF CR is ONE line end (zeilenende.md rule 2), like CR LF
        self._overflow = False      # the current line reached max_len: the rest up to its end is dropped
        self.cut_lines = 0          # lines cut since the last take_cut() (the server tells the user once)

    def take_cut(self) -> int:
        count, self.cut_lines = self.cut_lines, 0
        return count

    @property
    def pending(self) -> bytes:
        return bytes(self._buf)

    def clear(self):
        self._buf = bytearray()
        self._after_cr = False
        self._after_lf = False
        self._overflow = False

    def feed(self, data: bytes) -> list:
        """ Complete lines of this input. A line longer than max_len stays ONE line: cut to max_len, the rest
        up to its line end dropped (before: every max_len bytes became a line of their own - a pasted long line
        ran its pieces as commands, a long call cost several login attempts; telnet bug hunt R42). """
        lines = []
        for byte in bytes(data or b''):
            if self._after_cr:
                self._after_cr = False
                if byte in (0x0A, 0x00):        # CR LF / CR NUL: already ended
                    continue
            if self._after_lf:
                self._after_lf = False
                if byte == 0x0D:                # LF CR: already ended (TN83-2: was an empty line more)
                    continue
            if byte in (0x0D, 0x0A):
                lines.append(bytes(self._buf))
                self._buf = bytearray()
                self._after_cr = byte == 0x0D
                self._after_lf = byte == 0x0A
                self._overflow = False
            elif byte == KILL_LINE:
                self._buf = bytearray()
                self._overflow = False
            elif self._overflow:
                continue
            elif byte in (0x08, 0x7F):
                if self._buf:
                    del self._buf[-1]
            elif byte == 0x00:
                continue
            else:
                self._buf.append(byte)
                if len(self._buf) >= self._max_len:
                    self._overflow = True
                    self.cut_lines += 1
        return lines


def encode_output(data: bytes, binary: bool = False, state=None) -> bytes:
    """ PoPT text (CR, LF or CR LF line ends) -> telnet stream (CR LF, IAC doubled).
    binary (RFC 856, the client said DO BINARY): the bytes unchanged, only IAC doubled.
    state: a dict per session (CORE-326): a single CR or LF at the end of one block and its partner LF / CR at the
    start of the next are ONE line end (zeilenende.md rule 4) - before each block was read alone and the client got
    an empty line more. Without state: every block on its own, as before. """
    if not data:
        return b''
    data = bytes(data)
    if binary:
        if state is not None:
            state['eol'] = b''
        return data.replace(b'\xff', b'\xff\xff')
    if state is not None:
        pending = state.get('eol') or b''
        if pending and data[:1] == (b'\n' if pending == b'\r' else b'\r'):
            data = data[1:]              # the rest of the line end of the last block
        last = None
        if data[-1:] in (b'\r', b'\n'):
            for last in _EOL.finditer(data):
                pass                    # the pairs go from the left (zeilenende.md): a CR LF CR ends single
        single = last is not None and last.end() == len(data) and last.end() - last.start() == 1
        state['eol'] = data[-1:] if single else b''
        if not data:
            return b''
    data = data.replace(b'\xff', b'\xff\xff')
    data = _EOL.sub(b'\r', data)       # CR LF, LF CR, CR, LF: one line end each (doc/protokolle/zeilenende.md)
    return data.replace(b'\r', b'\r\n')


def decode_text(data: bytes, encoding: str = 'UTF-8') -> str:
    """ Login input -> str (callsigns/passwords); undecodable bytes are dropped. """
    try:
        return bytes(data).decode(encoding, 'ignore')
    except LookupError:
        return bytes(data).decode('UTF-8', 'ignore')
