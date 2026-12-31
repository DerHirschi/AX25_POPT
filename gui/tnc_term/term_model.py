"""
TNC terminal window (PRIO 35), Tk free: the window of PoPT as the client of a TNC2-EMU port in TF terminal mode.

The model only talks to a target (PRIO 35c): a TNC2-EMU port, whose local client it is (TNC2EMUPort.attach_local:
first come, first served, one client per port), or a real TNC on a serial KISS port. It gets them from a target
source with targets() -> {port_id: target}: since R62b the window's source is RemoteTargets (gui/tnc_term/remote.py,
the facade tncterm.*); tests and callers in the core's process may use core.tnc_term_targets.LocalTargets.
The window polls the model from the Tk main loop (gui/tnc_term/term_win.py).
Messages are (string tab key, args) so the model needs no language.
"""
import re
from collections import deque

from gui.tnc_term.host_trace import HostTrace
from gui.tnc_term.tf_commands import bad_call_answer, is_mycall_command, no_call_answer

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


class TermModel:
    """ One terminal: input/output of the chosen target (targets.py). """
    def __init__(self, source):
        self._source = source           # targets() -> {port_id: target} (RemoteTargets, LocalTargets); None: none
        self.port_id = None
        self.target = None
        self.decoder = TermDecoder()
        self.history = History()
        self.lines = deque(maxlen=MAX_LINES)        # complete lines shown so far (tests, copy)
        self._partial = ''
        self.message = ('t2e_term_disconnected', ())
        self.tap_target = None          # PRIO 35d: host mode tap (read only), off by default
        self._tap = None
        self.trace = HostTrace()
        self._tap_dropped = 0
        self._returning = None          # PRIO 45d: the exclusive target given back last (its return result)
        # DIREWOLF-73: hints of the window itself ((string key, args), not from the TNC), taken by take_hints()
        self.hints = []
        self._text_on_ch0 = False       # text (no ESC) sent on channel 0: an answer NO SOURCE CALLSIGN gets a hint
        self._mycall_sent = False       # DIREWOLF-74: ESC I <call> sent: an answer INVALID CALLSIGN gets a hint

    # ------------------------------------------------------------------ targets
    def targets(self) -> dict:
        return self._source.targets() if self._source is not None else {}

    def ports(self) -> list:
        """ [(port_id, label)] for the port choice. """
        found = {pid: target.label for pid, target in self.targets().items()}
        if self.target is not None and self.port_id not in found:
            found[self.port_id] = self.target.label     # PRIO 45c: a lent port is not in the port list meanwhile
        return sorted(found.items())

    def occupant(self, port_id) -> str:
        target = self.targets().get(port_id)
        return target.occupant() if target is not None else ''

    def confirm_text(self, port_id) -> tuple:
        """ (text key, args) to ask before connect() (exclusive target: PoPT loses the device), else () """
        target = self.targets().get(port_id)
        return target.confirm_text() if target is not None and target.exclusive else ()

    # ------------------------------------------------------------------ host mode tap (PRIO 35d)
    @property
    def tapping(self) -> bool:
        return self._tap is not None

    def tap_supported(self, port_id) -> bool:
        target = self.targets().get(port_id)
        return target is not None and target.supports_tap

    def start_tap(self, port_id, hide_polls: bool = True) -> bool:
        """ watch the host mode traffic of a port (read only; not while the window is the terminal) """
        self.stop_tap()
        target = self.targets().get(port_id)
        if self.connected or target is None or not target.supports_tap:
            return False
        tap = target.start_tap()
        if tap is None:
            return False
        self.port_id, self.tap_target, self._tap = port_id, target, tap
        self.trace, self._tap_dropped = HostTrace(hide_polls), 0
        self.message = ('t2e_term_tap_on', (port_id,))
        return True

    def stop_tap(self, message=('t2e_term_tap_off', ())):
        """ stop watching; the copy in memory is forgotten (lines shown so far too) """
        if self._tap is None:
            return
        self.tap_target.stop_tap(self._tap)
        self.tap_target = self._tap = None
        self.trace = HostTrace()
        self.lines.clear()
        self._partial = ''
        self.message = message

    def tap_waiting(self) -> bool:
        """ tapping, but the port is not in host mode right now (nothing to see) """
        return self.tapping and self.tap_target.mode() != 'host'

    def _check_return(self):
        """ PRIO 45d: the port could not be opened again after the terminal: say so in the window """
        returning = self._returning
        if returning is None:
            return
        result = returning.return_message()
        if result is None:
            return
        self._returning = None
        if result:
            self.message = result

    def _poll_tap(self) -> str:
        tap = self._tap
        lines = self.trace.decode(tap.take())
        if tap.dropped != self._tap_dropped:
            self._tap_dropped = tap.dropped
            lines.append(f'... {tap.dropped} B')
        if tap.stopped:
            self.stop_tap(('t2e_term_closed', (self.port_id,)))
            return ''
        if not lines:
            return ''
        self.lines.extend(lines)
        return '\n'.join(lines) + '\n'

    # ------------------------------------------------------------------ connection
    @property
    def connected(self) -> bool:
        return self.target is not None

    def connect(self, port_id) -> bool:
        self.stop_tap()
        self.disconnect()
        target = self.targets().get(port_id)
        if target is None:
            self.message = ('t2e_term_stopped', (port_id,))
            return False
        refused = target.attach()
        if refused:
            self.message = refused
            return False
        self.port_id, self.target = port_id, target
        self.decoder = TermDecoder()
        self.message = ('t2e_term_connected', (port_id,))
        calls = self.mycalls()
        if calls:                       # DIREWOLF-74: which own calls I takes here
            self.hints.append(('t2e_term_hint_mycalls', (', '.join(calls),)))
        return True

    def mycalls(self) -> list:
        """ the own calls the connected TNC takes with I ([] = any or unknown) """
        get = getattr(self.target, 'mycalls', None)
        return list(get()) if callable(get) else []

    def disconnect(self):
        if self.target is not None:
            self.target.detach()
            if self.target.exclusive:
                self._returning = self.target
        self.target = None
        self.message = ('t2e_term_disconnected', ())

    # ------------------------------------------------------------------ state
    def mode(self) -> str:
        return self.target.mode() if self.target is not None else ''

    def channel(self) -> int:
        return self.target.channel() if self.target is not None else 0

    def channel_count(self) -> int:
        return self.target.channel_count() if self.target is not None else 0

    def locked(self) -> tuple:
        """ ('t2e_term_locked', (mode,)) while the port is not in terminal mode (start mode host), else (). """
        pending = self.target.pending() if self.target is not None else ()
        if pending:
            return pending                  # PRIO 45c: the port is still being taken over
        mode = self.mode()
        if self.connected and mode and mode != MODE_TERMINAL:
            return 't2e_term_locked', (mode,)
        return ()

    # ------------------------------------------------------------------ input
    def _send(self, data: bytes) -> bool:
        if self.target is None:
            self.message = ('t2e_term_disconnected', ())
            return False
        if self.locked():
            self.message = self.locked()
            return False
        if not self.target.send(data):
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
        self._text_on_ch0 = not command and self.channel() == 0
        self._mycall_sent = command and is_mycall_command(text)
        return True

    def send_ctrl(self, name: str) -> bool:
        return self._send(CTRL[name])

    def select_channel(self, channel: int) -> bool:
        return self._send(ESC + f'S{int(channel)}'.encode() + b'\r')

    # ------------------------------------------------------------------ output
    def poll(self) -> str:
        """ New text for the window ('' if none). Notices the port going away. """
        if self._tap is not None:
            return self._poll_tap()
        target = self.target
        if target is None:
            self._check_return()
            return ''
        text = self.decoder.decode(target.take())
        if target.closed:
            self.message = target.closed_message()
            if target.exclusive:
                target.detach()             # PRIO 45c: the lent port goes back to PoPT
                self._returning = target
            self.target = None              # emulator: the port side ended it, nothing to detach (as before 35c)
        if text:
            parts = (self._partial + text).split('\n')
            self._partial = parts.pop()
            self.lines.extend(parts)
            if self._text_on_ch0 and no_call_answer(parts):
                self._text_on_ch0 = False           # DIREWOLF-73: once per line sent; TF behaviour stays as it is
                self.hints.append(('t2e_term_hint_no_call', ()))
            if self._mycall_sent and bad_call_answer(parts):
                self._mycall_sent = False           # DIREWOLF-74: where more own calls are released
                self.hints.append(('t2e_term_hint_bad_call', (', '.join(self.mycalls()) or '–',)))
        return text

    def take_hints(self) -> list:
        """ the window's own hints since the last call: [(string key, args)] """
        hints, self.hints = self.hints, []
        return hints
