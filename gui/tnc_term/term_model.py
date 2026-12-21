"""
TNC terminal window (PRIO 35), Tk free: the window of PoPT as the client of a TNC2-EMU port in TF terminal mode.

The port side is TNC2EMUPort.attach_local() (ax25/ax25_ports/ax25Port_TNC2EMU.py): first come, first served,
one client per port. This model only talks to the LocalTransport it gets there; the window polls it from the
Tk main loop (gui/tnc_term/term_win.py).
Messages are (string tab key, args) so the model needs no language.
"""
import re
from collections import deque

from ax25.ax25_ports.tnc_emu.config import PORT_TYPE

MAX_LINES = 2000            # lines kept in the window
HISTORY_MAX = 50            # input lines kept for up/down
ENCODING = 'latin-1'        # one byte per character both ways (TF has no encoding of its own)
ESC = b'\x1b'
CTRL = {'R': b'\x12', 'S': b'\x13', 'Q': b'\x11'}       # ^R repeat line, ^S/^Q hold/go on (XOFF/XON)
MODE_TERMINAL = 'terminal'

_JHOST_RE = re.compile(r'^\s*JHOST\s*0*([1-9][0-9]*)', re.IGNORECASE)
_KISS_RE = re.compile(r'^\s*@K', re.IGNORECASE)


def refused_command(line: str):
    """ ESC lines the window does not send: they would lock the window out (PRIO 35, question 3).
    -> string tab key or ''. """
    if _JHOST_RE.match(line):
        return 't2e_term_no_host'
    if _KISS_RE.match(line):
        return 't2e_term_no_kiss'
    return ''


def refused_line(line: str):
    """ The whole line as it goes out (ESC prefix included). In TF terminal mode every ESC starts a command,
    also one pasted into the middle of a text (review R21a/R22a SOLL-1): every part after an ESC is checked.
    -> string tab key or ''. """
    for part in str(line).split('\x1b')[1:]:
        key = refused_command(part)
        if key:
            return key
    return ''


class TermDecoder:
    """ Bytes from the TNC -> text for the window: CR, LF and CR LF end a line, BEL is dropped, other control
    bytes are shown as ^x. Keeps the state of a CR at the end of a chunk. """

    def __init__(self):
        self._after_cr = False

    def decode(self, data: bytes) -> str:
        out = []
        for byte in bytes(data):
            after_cr, self._after_cr = self._after_cr, False
            if byte == 0x0d:
                out.append('\n')
                self._after_cr = True
            elif byte == 0x0a:
                if not after_cr:
                    out.append('\n')
            elif byte == 0x07:
                continue
            elif byte == 0x09:
                out.append('\t')
            elif byte < 0x20:
                out.append('^' + chr(byte + 0x40))
            elif byte == 0x7f:
                out.append('^?')
            else:
                out.append(bytes((byte,)).decode(ENCODING))
        return ''.join(out)


class History:
    def __init__(self, size: int = HISTORY_MAX):
        self._items = deque(maxlen=size)
        self._pos = 0

    def add(self, line: str):
        if line and (not self._items or self._items[-1] != line):
            self._items.append(line)
        self._pos = len(self._items)

    def prev(self) -> str:
        if not self._items:
            return ''
        self._pos = max(0, self._pos - 1)
        return self._items[self._pos]

    def next(self) -> str:
        if self._pos >= len(self._items) - 1:
            self._pos = len(self._items)
            return ''
        self._pos += 1
        return self._items[self._pos]


def tnc_ports(port_handler) -> dict:
    """ {port_id: port} of the running TNC2-EMU ports. """
    try:
        ports = port_handler.get_all_ports() if port_handler is not None else {}
    except Exception:
        return {}
    return {pid: port for pid, port in sorted((ports or {}).items())
            if getattr(port, 'port_kind', '') == PORT_TYPE and getattr(port, 'device_is_running', False)}


class TermModel:
    def __init__(self, port_handler):
        self._ph = port_handler
        self.port_id = None
        self._port = None
        self._local = None
        self.decoder = TermDecoder()
        self.history = History()
        self.lines = deque(maxlen=MAX_LINES)        # complete lines shown so far (tests, copy)
        self._partial = ''
        self.message = ('t2e_term_disconnected', ())

    # ------------------------------------------------------------------ ports
    def ports(self) -> list:
        """ [(port_id, label)] for the port choice. """
        out = []
        for pid, port in tnc_ports(self._ph).items():
            name = str(getattr(port, 'portname', '') or '')
            out.append((pid, f'{pid}: {name}' if name else str(pid)))
        return out

    def occupant(self, port_id) -> str:
        port = tnc_ports(self._ph).get(port_id)
        return port.occupant() if port is not None else ''

    # ------------------------------------------------------------------ connection
    @property
    def connected(self) -> bool:
        return self._local is not None

    def connect(self, port_id) -> bool:
        self.disconnect()
        port = tnc_ports(self._ph).get(port_id)
        if port is None:
            self.message = ('t2e_term_stopped', (port_id,))
            return False
        local, why = port.attach_local()
        if local is None:
            key = 't2e_term_stopped' if why == 'stopped' else 't2e_term_busy'
            self.message = (key, (port_id,) if why == 'stopped' else (port_id, why))
            return False
        self.port_id, self._port, self._local = port_id, port, local
        self.decoder = TermDecoder()
        self.message = ('t2e_term_connected', (port_id,))
        return True

    def disconnect(self):
        if self._local is not None:
            self._port.detach_local(self._local)
        self._port = self._local = None
        self.message = ('t2e_term_disconnected', ())

    # ------------------------------------------------------------------ state
    def mode(self) -> str:
        session = getattr(self._port, 'session', None)
        return str(getattr(session, 'mode', '') or '')

    def channel(self) -> int:
        cmds = getattr(getattr(self._port, 'session', None), 'cmds', None)
        return int(getattr(cmds, 'selected', 0) or 0)

    def channel_count(self) -> int:
        session = getattr(self._port, 'session', None)
        return int(getattr(session, 'channel_count', 0) or 0)

    def locked(self) -> tuple:
        """ ('t2e_term_locked', (mode,)) while the port is not in terminal mode (start mode host), else (). """
        mode = self.mode()
        if self.connected and mode and mode != MODE_TERMINAL:
            return 't2e_term_locked', (mode,)
        return ()

    # ------------------------------------------------------------------ input
    def _send(self, data: bytes) -> bool:
        if self._local is None:
            self.message = ('t2e_term_disconnected', ())
            return False
        if self.locked():
            self.message = self.locked()
            return False
        if not self._local.send(data):
            self.message = ('t2e_term_full', ())
            return False
        return True

    def send_line(self, text: str, command: bool = False) -> bool:
        """ One input line; command=True sends it as ESC line. Refused ESC lines keep the input (False). """
        text = str(text or '').replace('\r', '').replace('\n', '')
        key = refused_line(('\x1b' if command else '') + text)
        if key:
            self.message = (key, ())
            return False
        data = (ESC if command else b'') + text.encode(ENCODING, 'replace') + b'\r'
        if not self._send(data):
            return False
        self.history.add(('\x1b' if command else '') + text)
        return True

    def send_ctrl(self, name: str) -> bool:
        return self._send(CTRL[name])

    def select_channel(self, channel: int) -> bool:
        return self._send(ESC + f'S{int(channel)}'.encode() + b'\r')

    # ------------------------------------------------------------------ output
    def poll(self) -> str:
        """ New text for the window ('' if none). Notices the port going away. """
        local = self._local
        if local is None:
            return ''
        text = self.decoder.decode(local.take())
        if local.closed:
            port_id = self.port_id
            self._port = self._local = None
            busy_with = getattr(local, 'busy_with', '')
            self.message = ('t2e_term_busy', (port_id, busy_with)) if busy_with else ('t2e_term_closed', (port_id,))
        if text:
            parts = (self._partial + text).split('\n')
            self._partial = parts.pop()
            self.lines.extend(parts)
        return text
