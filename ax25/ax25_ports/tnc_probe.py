"""
PRIO 45a: what is on the other end of a serial KISS port? (TNC probe, off by default: parm_tnc_probe)

Runs in KISS serial init() after the open and the banner read, before the KISS start commands; Tk free.
Radio rule: the probe never makes a TNC send a frame. In converse or terminal mode a CR (an empty line too)
sends the line, in TAPR transparent mode any byte goes out after a pause. So:

  1. guard: >= GUARD_S silence, ^C ^C ^C, >= GUARD_S silence. TAPR-like firmwares: from converse mode the first
     ^C, from transparent mode the documented guard pattern, leads to command mode ("cmd:"); the ^C bytes are
     never sent. A TF in terminal mode keeps them in its input line, a KISS device drops bytes outside frames.
  2. ^X ESC ^X: ^X cancels the input line (TF and TAPR: nothing is sent), ESC at an empty line opens a TF
     command line ('*' echo), the second ^X cancels it again.
     A TAPR-like TNC already in command mode says nothing to ^C: then its "cmd:" in the power-on banner (or
     in the answer to C0 FF C0) is the proof; without it the result stays 'silent'.
  3. Only with proof of a command line a CR follows, always as end of a command, never of a data line:
     "cmd:" seen -> TAPR-like: VERSION CR; '*' echo after ESC -> TF: ESC V CR. Without proof: no CR at all,
     result 'silent' (KISS device, TF with echo off, dead line; not told apart).
Bytes are only ever ^C, ^X, ESC, 'VERSION'/'V' + CR on a proven command line, and C0 FF C0 with the
kiss-exit option. Nothing that changes a stored TNC setting (EEPROM, battery RAM) is sent by the probe;
auto_kiss() (PRIO 45b) sends 'KISS ON' only with the consent the user gave for this port.

Limit (stated in the tooltip): a TNC left in WA8DED host mode is not recognised; its parser takes the probe
bytes as the start of a block (as it takes the KISS start commands today). A TAPR-like TNC in transparent mode
with a COMMAND character other than ^C would send the guard bytes: the probe is meant for default settings.

kiss_exit (off by default: parm_tnc_probe_kiss_exit): only when the probe found silence: C0 FF C0, the probe
again; a TNC that answers now goes back the firmware's own way (TF ESC @K, TAPR-like RESTART) and is checked
(guard: silence = KISS again). Check failed: result.back_in_kiss False (the port logs a WARNING), no second
try; the KISS start commands of the port follow anyway (init).
"""
import time

GUARD_S = 1.2                   # TAPR CMDTIME default 1 s, plus margin
ANSWER_S = 0.6                  # wait for an answer after a probe step
CTRL_C, CTRL_X, ESC, CR = b'\x03', b'\x18', b'\x1b', b'\r'
KISS_EXIT = b'\xc0\xff\xc0'
TF_RETURN = b'\x1b@K\r'         # TF: KISS on (not stored by the TNC)
TAPR_RETURN = b'RESTART\r'      # TAPR-like after C0 FF C0: KISS is still on in the TNC, a restart brings it back
TAPR_STORE_KISS = b'KISS ON\r'  # PRIO 45b, stored by the TNC: only with the user's consent (store_ok)
MAX_TEXT = 80

SILENT, COMMAND, TERMINAL = 'silent', 'command', 'terminal'
TF, TAPR = 'tf', 'tapr'


class ProbeResult:
    __slots__ = ('mode', 'firmware', 'version', 'banner', 'kiss_exit', 'back_in_kiss', 'auto_kiss')

    def __init__(self, banner: str = ''):
        self.mode = SILENT          # silent / command (TAPR-like) / terminal (TF)
        self.firmware = ''          # tf / tapr / '' unknown
        self.version = ''
        self.banner = _first_line(banner)
        self.kiss_exit = False      # the TNC was taken out of KISS for the version
        self.back_in_kiss = None    # after kiss_exit: True/False, else None
        self.auto_kiss = ''         # PRIO 45b: outcome of TncProbe.auto_kiss ('' not run / nothing to do)

    def text(self) -> str:
        """ one line for the log and the port window """
        parts = [self.mode]
        if self.firmware:
            parts.append(self.firmware.upper())
        if self.version:
            parts.append(self.version)
        if self.kiss_exit:
            parts.append('KISS again' if self.back_in_kiss else 'NOT back in KISS')
        if self.auto_kiss:
            parts.append(f'auto KISS: {self.auto_kiss}')
        return ', '.join(parts)


def _first_line(text) -> str:
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode('latin-1')
    for line in str(text or '').replace('\r', '\n').split('\n'):
        line = ''.join(c for c in line if c.isprintable()).strip(' *')
        if line and line.lower() != 'cmd:':
            return line[:MAX_TEXT]
    return ''


def _raw(text) -> bytes:
    if isinstance(text, (bytes, bytearray)):
        return bytes(text)
    return str(text or '').encode('latin-1', 'replace')


def _version_line(answer: bytes, command: str) -> str:
    """ first line of an answer that is not the echo of the command, a prompt or empty """
    text = bytes(answer).decode('latin-1').replace('\r', '\n')
    for line in text.split('\n'):
        line = ''.join(c for c in line if c.isprintable()).strip(' *')
        if not line or line.lower() == 'cmd:' or line.upper() == command:
            continue
        if line.lower().startswith('cmd:'):
            line = line[4:].strip()
            if not line or line.upper() == command:
                continue
        return line[:MAX_TEXT]
    return ''


class TncProbe:
    """ io: write(bytes) and listen(seconds) -> bytes (all bytes that came in that time) """

    def __init__(self, write, listen):
        self._write = write
        self._listen = listen
        self.sent = bytearray()     # everything the probe wrote (tests, debug)

    def _send(self, data: bytes):
        self.sent += data
        self._write(data)

    def run(self, banner=b'') -> ProbeResult:
        result = ProbeResult(banner)
        self._probe(result, _raw(banner))
        return result

    def _probe(self, result: ProbeResult, evidence: bytes = b''):
        """ evidence: what the TNC said before (power-on banner, answer to C0 FF C0); a TAPR-like TNC already in
            command mode says nothing to ^C, its "cmd:" prompt there is the proof """
        answer = bytes(evidence) + self._listen(GUARD_S)    # silence before the guard
        self._send(CTRL_C * 3)
        answer += self._listen(GUARD_S)
        self._send(CTRL_X + ESC)
        after_esc = self._listen(ANSWER_S)
        self._send(CTRL_X)
        answer += after_esc + self._listen(ANSWER_S)
        if b'cmd:' in answer.lower():
            result.mode, result.firmware = COMMAND, TAPR
            self._send(b'VERSION' + CR)
            result.version = _version_line(self._listen(ANSWER_S), 'VERSION')
        elif after_esc.rstrip().endswith(b'*'):
            result.mode, result.firmware = TERMINAL, TF
            self._send(ESC + b'V' + CR)
            result.version = _version_line(self._listen(ANSWER_S), 'V')
        return result

    def run_kiss_exit(self, banner=b'') -> ProbeResult:
        """ probe; when silent: leave KISS (C0 FF C0), probe again, go back the firmware's own way (TF ESC @K,
            TAPR-like RESTART: its stored KISS setting brings it back; nothing is stored by PoPT), check.
            A device that does not answer after C0 FF C0 was not taken out of KISS: nothing to undo. """
        result = self.run(banner)
        if result.mode != SILENT:
            return result
        self._send(KISS_EXIT)
        self._probe(result, self._listen(ANSWER_S))
        if result.mode == SILENT:
            return result                           # nothing answered: a KISS-only device, nothing to undo
        result.kiss_exit = True
        result.back_in_kiss = self._back_and_check(TF_RETURN if result.firmware == TF else TAPR_RETURN)
        return result

    def _back_and_check(self, command: bytes) -> bool:
        """ send the way into KISS, then the guard: in KISS it is dropped, a TF terminal echoes it, a TAPR-like
            TNC prints "cmd:" (after RESTART without KISS stored) """
        self._send(command)
        after = self._listen(GUARD_S)               # TF echoes its command first; a new "cmd:" means: not KISS
        self._send(CTRL_C * 3)
        check = self._listen(GUARD_S)
        return b'cmd:' not in after.lower() and not check.strip()

    def auto_kiss(self, result: ProbeResult, store_ok: bool = False) -> str:
        """ PRIO 45b (parm_tnc_auto_kiss, off by default): a TNC the probe found in command/terminal mode goes
            into KISS. TF: ESC @K (not stored by the TNC). TAPR-like: only KISS ON + RESTART, which the TNC keeps
            over a power-off: sent only with store_ok (consent of the user for this port, parm_tnc_store_ok).
            Returns 'kiss' (done and checked), 'failed' (sent, check failed), 'consent' (TAPR-like, no consent:
            nothing sent), '' (nothing to do: silent, unknown firmware, or already back in KISS). """
        if result.mode == SILENT or result.back_in_kiss:
            return ''
        if result.firmware == TF:
            command = TF_RETURN
        elif result.firmware == TAPR:
            if not store_ok:
                return 'consent'
            self._send(TAPR_STORE_KISS)
            self._listen(ANSWER_S)                  # its answer ends with "cmd:": the check starts after RESTART
            command = TAPR_RETURN
        else:
            return ''
        return 'kiss' if self._back_and_check(command) else 'failed'


def serial_io(device, clock=None):
    """ write/listen over a pyserial device (timeout changed during listen, restored after) """
    clock = clock or time.monotonic
    def write(data: bytes):
        device.write(data)

    def listen(seconds: float) -> bytes:
        got = bytearray()
        old = device.timeout
        end = clock() + seconds
        try:
            while True:
                left = end - clock()
                if left <= 0:
                    break
                device.timeout = min(left, 0.1)
                got += device.read(256) or b''
        finally:
            device.timeout = old
        return bytes(got)
    return write, listen
