"""
Telnet codec for the PoPT Telnet port (RFC 854 / 857 ECHO / 858 SUPPRESS-GO-AHEAD).

Pure functions and small state machines, no sockets, no PoPT imports.

* TelnetDecoder  – removes IAC commands from the client stream and answers option requests
                   (everything is refused except ECHO/SGA if the server offered them itself).
                   Works for real telnet clients and for raw TCP clients (nc, scripts, agents)
                   that never send IAC.
* LineEditor     – turns the cleaned byte stream into lines: CR LF, CR NUL, CR or LF end a line,
                   BS/DEL delete the last byte, the line length is limited.
* encode_output  – PoPT/AX.25 text (CR line ends) -> telnet (CR LF, IAC doubled).
"""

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

OPT_ECHO = 1
OPT_SGA = 3

MAX_SB_LEN = 512          # sub negotiation longer than this is dropped up to its IAC SE (garbage / attack)
MAX_LINE_LEN = 1024       # longer input lines are split into pieces of this length (each one a line)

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
    return iac_cmd(WONT, OPT_ECHO)


class TelnetDecoder:
    """ Strips telnet commands from the client stream; collects the answers to send back. """

    def __init__(self):
        self._state = _ST_DATA
        self._cmd = 0
        self._sb_len = 0
        # options the server itself offered (WILL sent) and the client may accept with DO
        self._offered = set()
        # last answer per (direction, option) – answer each change only once (RFC 854 loop rule)
        self._answered = {}
        self.seen_iac = False           # client speaks telnet (not a raw TCP client)

    def offer(self, opt: int, enable: bool):
        """ Remember a WILL/WONT the server sends, so the client's DO/DONT is not answered again. """
        if enable:
            self._offered.add(opt)
            self._answered[('do', opt)] = WILL
        else:
            self._offered.discard(opt)
            self._answered[('do', opt)] = WONT

    def feed(self, data: bytes):
        """ -> (clean data bytes, answer bytes for the client). Never raises. """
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
                else:
                    # NOP, GA, AYT, IP, BRK, EC, EL, DM ...: ignored
                    self._state = _ST_DATA
            elif state == _ST_OPT:
                answer += self._negotiate(self._cmd, byte)
                self._state = _ST_DATA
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
        return bytes(out), bytes(answer)

    def _negotiate(self, cmd: int, opt: int) -> bytes:
        if cmd in (DO, DONT):
            key = ('do', opt)
            reply = WILL if (cmd == DO and opt in self._offered) else WONT
        else:
            key = ('will', opt)
            reply = DONT        # the server never wants the client to do an option
        if self._answered.get(key) == reply:
            return b''
        self._answered[key] = reply
        return iac_cmd(reply, opt)


class LineEditor:
    """ Collects input bytes into lines (without line end). """

    def __init__(self, max_len: int = MAX_LINE_LEN):
        self._buf = bytearray()
        self._max_len = int(max_len)
        self._after_cr = False

    @property
    def pending(self) -> bytes:
        return bytes(self._buf)

    def clear(self):
        self._buf = bytearray()
        self._after_cr = False

    def feed(self, data: bytes) -> list:
        lines = []
        for byte in bytes(data or b''):
            if self._after_cr:
                self._after_cr = False
                if byte in (0x0A, 0x00):        # CR LF / CR NUL: already ended
                    continue
            if byte == 0x0D:
                lines.append(bytes(self._buf))
                self._buf = bytearray()
                self._after_cr = True
            elif byte == 0x0A:
                lines.append(bytes(self._buf))
                self._buf = bytearray()
            elif byte in (0x08, 0x7F):
                if self._buf:
                    del self._buf[-1]
            elif byte == 0x00:
                continue
            else:
                self._buf.append(byte)
                if len(self._buf) >= self._max_len:
                    lines.append(bytes(self._buf))
                    self._buf = bytearray()
        return lines


def encode_output(data: bytes) -> bytes:
    """ PoPT text (CR, LF or CR LF line ends) -> telnet stream (CR LF, IAC doubled). """
    if not data:
        return b''
    data = bytes(data).replace(b'\xff', b'\xff\xff')
    data = data.replace(b'\r\n', b'\r').replace(b'\n', b'\r')
    return data.replace(b'\r', b'\r\n')


def decode_text(data: bytes, encoding: str = 'UTF-8') -> str:
    """ Login input -> str (callsigns/passwords); undecodable bytes are dropped. """
    try:
        return bytes(data).decode(encoding, 'ignore')
    except LookupError:
        return bytes(data).decode('UTF-8', 'ignore')
