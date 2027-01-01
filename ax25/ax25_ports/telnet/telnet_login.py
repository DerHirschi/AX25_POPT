"""
Login dialog of the PoPT Telnet port: banner -> "Call:" -> "Password:" -> logged in.

A pure state machine (no sockets, no user DB, no hashing): the server thread feeds lines and
times, the machine answers with bytes for the client and with requests/events.

    m = LoginMachine(cfg, call_check=validate)        # cfg: see LoginMachine.DEFAULTS
    client.send(m.start(now))
    for line in lines:  client.send(m.on_line(line, now))
    if m.auth_request:  (call, password) -> worker -> client.send(m.auth_result(ok, reason, now))
    client.send(m.tick(now))                           # login timeout
    m.state == DONE  -> m.call is logged in;  m.state == CLOSED -> close the socket
    m.pop_events()   -> [('login_ok', call, ''), ('login_fail', call, reason), ...]

The password is asked in plain text (decision 3, works with nc/scripts/agents). Optionally the
server switches the client's local echo off for the password (IAC WILL ECHO, option 'echo_off').
For users with access mode "call only" no password is asked (needs_password(call) -> False).
For unknown calls the password is asked anyway (no hint whether a call exists).
"""
from ax25.ax25_ports.telnet.telnet_proto import encode_output, will_echo, wont_echo, OPT_ECHO, OPT_SGA, \
    decode_text

CALL = 'call'
PASSWORD = 'password'
AUTH_WAIT = 'auth_wait'
DONE = 'done'
CLOSED = 'closed'

MSG_INCORRECT = 'Login incorrect.'
MSG_TOO_MANY = 'Too many failed logins. Bye.'
MSG_TIMEOUT = 'Login timeout. Bye.'
MSG_BAD_CALL = 'Invalid callsign.'
MAX_QUEUED_LINES = 20
# right credentials, but no session possible now (call online, no NODE station, user DB full): the answer is
# shown and the dialog goes on; never a failed attempt of this connection (telnet_login.md 2.4/5, S9 R42)
NO_ATTEMPT_REASONS = ('busy', 'no_node', 'full')


def normalize_call(text: str) -> str:
    call = str(text or '').strip().upper()
    if call.endswith('-0'):
        call = call[:-2]
    return call


def simple_call_check(call: str) -> bool:
    """ AX.25 call with optional SSID 1..15 (used when no PoPT validator is given; '-0' is cut by normalize_call).
    A '-' needs an SSID: 'MD3USR-' is no call (E12.65: the login took it, the virtual station could not send a
    frame with it and the session hung); no leading zero ('-05') - the call must be the one sent on air. """
    base, dash, ssid = call.partition('-')
    if not (1 <= len(base) <= 6) or not base.isalnum() or not base.isascii():
        return False
    if not any(char.isdigit() for char in base):
        return False
    if dash:
        return ssid.isascii() and ssid.isdigit() and ssid == str(int(ssid)) and 1 <= int(ssid) <= 15
    return True


class LoginMachine:
    DEFAULTS = dict(
        banner='',              # text before the first prompt (CR or LF line ends)
        max_attempts=3,         # failed logins per TCP connection
        login_timeout=60,       # seconds until the login must be done
        echo_off=False,         # hide the password with IAC WILL ECHO (real telnet clients only)
        encoding='UTF-8',       # login input decoding
    )

    def __init__(self, cfg=None, call_check=None, needs_password=None, decoder=None):
        self.cfg = dict(self.DEFAULTS)
        self.cfg.update(cfg or {})
        self._call_check = call_check or simple_call_check
        self._needs_password = needs_password or (lambda _call: True)
        self._decoder = decoder
        self.state = CALL
        self.call = ''
        self.attempts = 0
        self.close_reason = ''
        self.auth_request = None        # (call, password or None) while state == AUTH_WAIT
        self.queued_lines = []          # typed ahead while waiting for the auth result
        self._start = 0.0
        self._events = []
        self._echo_hidden = False

    # ------------------------------------------------------------------ output helpers
    @staticmethod
    def _text(text: str) -> bytes:
        return encode_output(text.encode('UTF-8', 'replace'))

    def _prompt_call(self) -> bytes:
        return self._text('Call: ')

    def _prompt_password(self) -> bytes:
        out = b''
        if self.cfg['echo_off']:
            out += will_echo()
            self._echo_hidden = True
            if self._decoder is not None:
                self._decoder.offer(OPT_ECHO, True)
                self._decoder.offer(OPT_SGA, True)
        return out + self._text('Password: ')

    def _echo_back(self) -> bytes:
        if not self._echo_hidden:
            return b''
        self._echo_hidden = False
        if self._decoder is not None:
            self._decoder.offer(OPT_ECHO, False)
            self._decoder.offer(OPT_SGA, False)
        return wont_echo() + self._text('\r')

    def _close(self, reason: str, message: str) -> bytes:
        self.state = CLOSED
        self.close_reason = reason
        self.auth_request = None
        return self._echo_back() + self._text(message + '\r')

    # ------------------------------------------------------------------ API
    def start(self, now: float) -> bytes:
        self._start = float(now)
        banner = str(self.cfg.get('banner') or '')
        if banner and not banner.endswith(('\r', '\n')):
            banner += '\r'
        return self._text(banner) + self._prompt_call()

    def pop_events(self) -> list:
        events, self._events = self._events, []
        return events

    def on_line(self, line: bytes, now: float) -> bytes:
        if self.state == AUTH_WAIT:
            if len(self.queued_lines) < MAX_QUEUED_LINES:
                self.queued_lines.append(bytes(line))
            return b''
        if self.state == CALL:
            return self._on_call(decode_text(line, self.cfg['encoding']))
        if self.state == PASSWORD:
            password = decode_text(line, self.cfg['encoding'])
            self.state = AUTH_WAIT
            self.auth_request = (self.call, password)
            return self._echo_back()
        return b''

    def _on_call(self, text: str) -> bytes:
        call = normalize_call(text)
        if not call:
            return self._prompt_call()
        if not self._call_check(call):
            return self._fail(call, 'bad_call', MSG_BAD_CALL)
        self.call = call
        if self._needs_password(call):
            self.state = PASSWORD
            return self._prompt_password()
        self.state = AUTH_WAIT
        self.auth_request = (call, None)
        return b''

    def auth_result(self, ok: bool, reason: str = '', now: float = 0.0, message: str = '') -> bytes:
        """ Answer of the authenticator (worker thread result, handed over by the server). """
        if self.state != AUTH_WAIT:
            return b''
        self.auth_request = None
        if ok:
            self.state = DONE
            self._events.append(('login_ok', self.call, reason))
            return b''
        return self._fail(self.call, reason or 'bad_pw', message or MSG_INCORRECT)

    def _fail(self, call: str, reason: str, message: str) -> bytes:
        if reason not in NO_ATTEMPT_REASONS:
            self.attempts += 1
        self._events.append(('login_fail', call, reason))
        self.call = ''
        self.queued_lines = []
        if self.attempts >= int(self.cfg['max_attempts']):
            return self._close('attempts', MSG_TOO_MANY)
        self.state = CALL
        return self._text(message + '\r') + self._prompt_call()

    def refuse(self, reason: str, message: str) -> bytes:
        """ The server refuses this attempt without checking the password (brute force wait) and closes. """
        if self.state != AUTH_WAIT:
            return b''
        self._events.append(('login_fail', self.call, reason))
        return self._close(reason, message)

    def tick(self, now: float) -> bytes:
        if self.state in (DONE, CLOSED):
            return b''
        if float(now) - self._start > float(self.cfg['login_timeout']):
            self._events.append(('login_fail', self.call, 'timeout'))
            return self._close('timeout', MSG_TIMEOUT)
        return b''
