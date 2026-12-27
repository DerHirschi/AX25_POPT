"""
PRIO 104 K6: client side of the shell (spec prp.md D.4, D.6, D.12, D.13), one ShellClient per PRP admin client
(prp/prp_admin/prpAdmin_client.py). It runs in the core: the shell key and the login material never leave it.
The window (gui/prp/admin/tab_console.py) only reads rows (prp.shell_client) and sends ops (prp.shell_client_send),
both local only and CORE_ONLY (core/ui_port/net_admin.py).

- requests: {"op", "c", "t", ...data} signed with the session key (sig.py, side 'client': client = own call with
  SSID, server = the peer's), sent as admin sub-op SHELL (18) through the admin client
- answers: shown only with a valid tag for this request (counter rc); any other answer is dropped with the line
  "answer dropped (signature)" (D.12, test S7) - an unsigned refusal gets a fixed local hint, never its content
- one line/poll at a time; 'more' -> poll at once, else after 5 s, after 30 s when nothing came for 2 minutes
- below PRP_VER_SHELL nothing is sent (D.13, S22)
Ticked from PRPAdminClient.poll() (PRP tasker). Tk-free.
"""
import logging
import threading
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_shell.server import OPS, canonical
from prp.prp_shell.sig import open_signer

ENTRIES_MAX = 400               # rows the window can still fetch (older ones are gone)
POLL_S = 5.0
POLL_SLOW_S = 30.0
QUIET_S = 120.0                 # nothing came for this long: poll slowly
LINE_MAX = 256                  # the server's limit (D.6); refused here already, nothing sent

BIDI = frozenset(chr(c) for c in (0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)))


def clean_output(text: str) -> str:
    """ SECURITY>PRP-72 SOLL 1: output of the peer as plain visible text - no control character can hide or
    overwrite text. Printed text like "$ ..." still reads like an input line (the window sets those in bold).
    \\n and \\t stay, \\r\\n and a lone \\r become \\n; ESC shows as '␛', other C0, DEL and C1 as \\xNN, bidi
    controls as \\uNNNN """
    out = []
    text = str(text).replace('\r\n', '\n').replace('\r', '\n')
    for ch in text:
        code = ord(ch)
        if ch in '\n\t':
            out.append(ch)
        elif code == 0x1B:
            out.append('\u241b')
        elif code < 0x20 or code == 0x7F or 0x80 <= code <= 0x9F:
            out.append(f'\\x{code:02x}')
        elif ch in BIDI:
            out.append(f'\\u{code:04x}')
        else:
            out.append(ch)
    return ''.join(out)


STATE_IDLE, STATE_OPENING, STATE_OPEN, STATE_ENDED = 'idle', 'opening', 'open', 'ended'
NO_CONSOLE = 'the peer has no console'
DROPPED = 'answer dropped (signature)'
UNSIGNED = 'unsigned'           # kind of the hint row for an unsigned refusal (text in the window)


class ShellClient:
    def __init__(self, admin_client, store=None, clock=time.monotonic):
        self._client = admin_client
        self._store = store
        self._clock = clock
        self._lock = threading.RLock()
        self._signer = None
        self._signer_login = None
        self._open_login = None         # the login the open shell belongs to
        self.state = STATE_IDLE
        self.end = ''
        self.info = {}                  # answer of 'open': idle_min, session_h, out_kb, rate, warn
        self._busy = False              # a line/poll is in work
        self._next_poll = None
        self._last_out = 0.0
        self._entries = deque(maxlen=ENTRIES_MAX)
        self._n = 0

    # ------------------------------------------------------------------ rows for the window
    def _add(self, kind, text):
        with self._lock:
            self._n += 1
            self._entries.append((self._n, kind, str(text)))

    def rows(self, since=0) -> dict:
        with self._lock:
            entries = [list(e) for e in self._entries if e[0] > since]
            return {'state': self.state, 'end': self.end, 'busy': self._busy, 'rate': self.info.get('rate', 0),
                    'warn': self.info.get('warn', ''), 'too_old': self.too_old(), 'key_set': self.key_set(),
                    'own': self._calls()[0], 'peer': self._calls()[1], 'entries': entries, 'last': self._n}

    # ------------------------------------------------------------------ peer
    def _prp(self):
        return self._client._prp_root

    def _calls(self):
        try:
            own, peer, _digis = self._prp().prp_auth._link_calls()
            return own, peer
        except Exception:       # noqa: no link calls - no pair, nothing is signed (see _signer)
            return '', ''

    def too_old(self) -> bool:
        """ D.13: below PRP_VER_SHELL nothing is sent; without a version (short handshake) the server decides """
        from fnc.str_fnc import version_key, version_tuple
        from prp.prp_const import PRP_VER_SHELL
        try:
            ver = self._client.remote_version()
            key = version_key(ver) if ver else None
            return key is not None and key < version_tuple(PRP_VER_SHELL)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_client_ver', type(ex).__name__),
                          f"PRP shell client: peer version not checked ({type(ex).__name__}), nothing sent")
            return True

    def _store_(self):
        if self._store is None:
            from prp.prp_shell.keys import get_shell_store
            self._store = get_shell_store()
        return self._store

    def key_set(self) -> bool:
        own, peer = self._calls()
        try:
            return bool(own and peer) and self._store_().key(own, peer) is not None
        except Exception:       # noqa: an unreadable store counts as no key (nothing is signed)
            return False

    def _admin_sig(self):
        return getattr(getattr(self._prp(), 'prp_auth', None), 'admin_sig', None)

    def _signer_now(self):
        """ one signer per login (counters never start again within a login); None: no login or no key """
        admin_sig = self._admin_sig()
        login = admin_sig.shell_login('client') if admin_sig is not None else None
        if not login:
            self._signer, self._signer_login = None, None
            return None
        if self._signer is None or self._signer_login != login:
            own, peer = self._calls()
            self._signer = open_signer(admin_sig, 'client', own, peer, self._store_()) if own and peer else None
            self._signer_login = login if self._signer is not None else None
        return self._signer

    # ------------------------------------------------------------------ ops
    def send(self, op: str, line: str = '') -> None:
        """ ValueError with the reason when nothing is sent """
        with self._lock:
            code = OPS.get(op)
            if code is None:
                raise ValueError(f'unknown op {op!r}')
            if self.too_old():
                raise ValueError(NO_CONSOLE)
            if op == 'open':
                if self.state in (STATE_OPENING, STATE_OPEN):
                    raise ValueError('shell already open')
            elif self.state != STATE_OPEN:
                raise ValueError('no shell')
            if op in ('line', 'poll') and self._busy:
                raise ValueError('busy')
            data = {}
            if op == 'line':
                line = str(line)
                if len(line) > LINE_MAX:
                    raise ValueError('line too long')
                data['d'] = line
            signer = self._signer_now()
            if signer is None:
                raise ValueError('no shell key for this pair, or not logged in')
            if self.state == STATE_OPEN and self._signer_login != self._open_login:
                self._ended('logout')
                raise ValueError('no shell')
            try:
                counter, tag = signer.sign(code, canonical(data, ()))
            except RuntimeError as ex:
                raise ValueError(str(ex))
            if op == 'open':
                self.state, self.end, self.info = STATE_OPENING, '', {}
                self._open_login = self._signer_login
            if op in ('line', 'poll'):
                self._busy = True
            if op == 'line':
                self._add('in', line)
            self._client.request('SHELL', dict(data, op=op, c=counter, t=tag.hex()), label=f'SHELL {op}',
                                       on_done=lambda j, _op=op, _rc=counter: self._answer(_op, _rc, j),
                                       use_hash=False)     # not sent: its on_done comes with the next poll

    def _ended(self, why):
        self.state, self.end, self._busy, self._next_poll = STATE_ENDED, why, False, None
        self._add('end', why)

    def _answer(self, op, rc, job):
        """ PRP tasker (PRPAdminClient.poll): the answer of one request """
        with self._lock:
            if op in ('line', 'poll'):
                self._busy = False
            result = job.result if isinstance(job.result, dict) else None
            if result is None or result.get('nack'):
                why = NO_CONSOLE if result is not None else (job.error or 'no answer')
                self._add('err', why)
                if op == 'open':
                    self.state = STATE_IDLE
                elif why == 'link closed':
                    self._ended('link closed')
                self._schedule(False)
                return
            if not self._verified(op, rc, result):
                self._add(UNSIGNED if 't' not in result and result.get('status') == 'error' else 'drop', DROPPED)
                if self._signer is not None and self._signer.closed:
                    self._ended('signature')
                elif op == 'open':
                    self.state = STATE_IDLE
                self._schedule(False)
                return
            if result.get('status') != 'ok':
                self._add('err', clean_output(result.get('reason', 'refused'))[:200])
                if op == 'open':
                    self.state = STATE_IDLE
                elif result.get('reason') == 'no shell' and self.state == STATE_OPEN:
                    self._ended('no shell')     # A1: a server without the end reason (signed: really gone)
                    return
                self._schedule(False)
                return
            self._ok(op, result)

    def _verified(self, op, rc, result) -> bool:
        tag, counter = result.get('t'), result.get('c')
        signer = self._signer
        if signer is None or not isinstance(tag, str) or result.get('rc') != rc or not isinstance(counter, int):
            return False
        try:
            tag_b = bytes.fromhex(tag)
        except ValueError:
            tag_b = b''
        return signer.verify(OPS[op], counter, canonical(result, ('c', 'rc', 't')), tag_b, req_counter=rc)

    def _ok(self, op, result):
        now = self._clock()
        if op == 'open':
            self.state = STATE_OPEN
            self.info = {k: result.get(k) for k in ('idle_min', 'session_h', 'out_kb', 'rate')
                         if isinstance(result.get(k), int)}
            if result.get('warn') is not None:
                self.info['warn'] = clean_output(result.get('warn'))[:40]
            self._add('open', '|'.join(str(self.info.get(k, '?')) for k in ('idle_min', 'session_h', 'out_kb')))
            self._last_out = now
            self._next_poll = now               # the prompt or a greeting comes at once
            return
        if op == 'intr':
            self._add('intr', result.get('n', 0))
            if result.get('end'):
                self._ended(result.get('end'))
            return
        if op == 'close':
            self._ended(result.get('end') or 'close')
            return
        text = clean_output(result.get('d') or '')
        if text:
            self._add('out', text)
            self._last_out = now
        if result.get('drop'):
            self._add('dropped', result.get('drop'))
        if result.get('end'):
            self._ended(result.get('end'))
            return
        self._schedule(bool(result.get('more')))

    def _schedule(self, more: bool):
        if self.state != STATE_OPEN:
            self._next_poll = None
            return
        now = self._clock()
        if more:
            self._next_poll = now
        else:
            self._next_poll = now + (POLL_SLOW_S if now - self._last_out > QUIET_S else POLL_S)

    def tick(self):
        """ PRP tasker: the next poll when it is due; never raises """
        try:
            with self._lock:
                due = self.state == STATE_OPEN and not self._busy and self._next_poll is not None \
                    and self._clock() >= self._next_poll
                if due:
                    self._next_poll = None
            if due:
                try:
                    self.send('poll')
                except ValueError as ex:
                    self._add('err', ex)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_client_tick', type(ex).__name__),
                          f"PRP shell client: poll failed ({type(ex).__name__})")

    def link_closed(self):
        with self._lock:
            if self.state in (STATE_OPENING, STATE_OPEN):
                self._ended('link closed')
            self._signer, self._signer_login = None, None


def get_shell_client(admin_client):
    shell = getattr(admin_client, '_shell_client', None)
    if shell is None:
        shell = ShellClient(admin_client)
        admin_client._shell_client = shell
    return shell
