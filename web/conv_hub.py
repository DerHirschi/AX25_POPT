"""
Converse over the BBS web page (PRIO 42, scaffold): the bridge between web sessions and the converse.

Sketch: DEV-Web/berichte/SKIZZE_CONVERSE_WEB.md (agreed with DEV-Converse, CONVERSE>WEB-1/-2).
Not wired into the HTTP API yet (that is the next step, /api/conv/*); this module has no HTTP code.

* One converse login per web session (handle = session hash), never for guests, only web_state 'full'.
* Fail closed (B-0318): account, block list and the security system are checked before bridge_login;
  any error -> no converse and one throttled ERROR line. bridge_login checks the block list itself as well.
* The converse calls sink() outside its locks from foreign threads: the sink only appends to the
  bounded queue of the session. A full queue is never dropped silently - the session leaves the converse
  ('web queue full') and the page offers to reconnect (CONVERSE>WEB-2).
* Long-poll: poll() waits at most POLL_WAIT seconds; at most max_users waiting polls at once, above that
  poll() answers at once (the page polls every 2 s for that round). A waiting poll holds a connection of the
  listener: set_wait_limits() keeps at most half of max_conn and max_conn_ip - 2 per IP waiting, so mail,
  say and login of everybody else still get a connection (hunt R42 W-H11).
* User texts never go to the log.
"""
import logging
import re
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from web.auth import STATE_FULL

CONV_MAX = 16                   # web users in the converse at once
POLL_WAIT = 20.0                # seconds a poll waits for new lines
IDLE_TIMEOUT = 600.0            # no poll for this long -> left the converse
QUEUE_LINES = 500
QUEUE_BYTES = 64 * 1024
LINE_MAX = 250                  # characters of one input line
RECHECK = 60.0                  # seconds between two checks of account, block list and IP of a member

JOIN_OK = 'ok'
JOIN_OFF = 'off'                # converse not running / switched off
JOIN_DENIED = 'denied'          # no right, blocked, security refused, any error (fail closed)
JOIN_FULL = 'full'
JOIN_TWICE = 'twice'            # this web session is already in the converse
JOIN_REFUSED = 'refused'        # converse said no: name already there (network wide) or blocked

GONE_QUEUE = 'web queue full'
GONE_IDLE = 'web timeout'
GONE_CLOSED = 'web closed'
GONE_BLOCKED = 'web blocked'
GONE_ENDED = 'web logout'


def _clean(text: str) -> str:
    """ Output for the page: control characters replaced (BEL of /beep becomes a visible mark). """
    return ''.join(('🔔' if c == '\a' else ('?' if not c.isprintable() and c != '\t' else c)) for c in text)


_ESC_SEQ = re.compile(r'\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)?|[@-_])')


def clean_input(line) -> str:
    """ Input line for the converse (SECURITY>WEB-6 SOLL-2): ANSI/ESC sequences removed, every other
    control character (0x00-0x1F, 0x7F, C1) dropped, cut to LINE_MAX. The text reaches radio and terminal
    users - no BEL spam, no screen control. """
    text = _ESC_SEQ.sub('', str(line))
    return ''.join(c for c in text if c.isprintable())[:LINE_MAX]


class ConvQueue:
    """ Output of one converse login: numbered lines, bounded. Thread safe; the sink never blocks. """

    def __init__(self, max_lines: int = QUEUE_LINES, max_bytes: int = QUEUE_BYTES):
        self._lines = []            # [(n, text)]
        self._bytes = 0
        self._next = 1
        self._partial = ''
        self._max_lines = int(max_lines)
        self._max_bytes = int(max_bytes)
        self.overflow = False
        self.closed = ''            # reason once the login ended
        self._cond = threading.Condition()

    def sink(self, data: bytes):
        """ Called by the converse (any thread, outside its locks). Never raises, never blocks long. """
        try:
            text = bytes(data).decode('utf-8', 'replace')
        except Exception:           # noqa: BLE001 - the converse thread must never see an error from here
            return
        with self._cond:
            if self.closed or self.overflow:
                return
            text = self._partial + text
            parts = text.replace('\r\n', '\r').replace('\n', '\r').split('\r')
            self._partial = parts.pop()
            if len(self._partial) > self._max_bytes:     # endless text without a line end (SECURITY>WEB-9 NIT-1)
                self._partial = ''
                self.overflow = True
                self._cond.notify_all()
                return
            for part in parts:
                line = _clean(part)
                size = len(line.encode('utf-8')) + 1
                if len(self._lines) >= self._max_lines or self._bytes + size > self._max_bytes:
                    self.overflow = True
                    break
                self._lines.append((self._next, line))
                self._next += 1
                self._bytes += size
            self._cond.notify_all()

    def since(self, after: int) -> list:
        with self._cond:
            return [item for item in self._lines if item[0] > after]

    def ack(self, upto: int):
        """ Lines up to upto were fetched: they leave the queue (room for new ones). """
        with self._cond:
            keep = [item for item in self._lines if item[0] > upto]
            self._bytes -= sum(len(t.encode('utf-8')) + 1 for n, t in self._lines if n <= upto)
            self._lines = keep

    def wait(self, after: int, timeout: float) -> list:
        with self._cond:
            if not any(n > after for n, _ in self._lines) and not self.closed and not self.overflow:
                self._cond.wait(timeout)
        return self.since(after)

    def close(self, reason: str):
        with self._cond:
            if not self.closed:
                self.closed = reason
            self._cond.notify_all()


class _Member:
    __slots__ = ('call', 'queue', 'last_poll', 'ip', 'checked', 'alive')

    def __init__(self, call, queue, now, ip, alive=None):
        self.alive = alive          # callable() -> bool: the web session still exists
        self.call = call
        self.queue = queue
        self.last_poll = now
        self.ip = ip
        self.checked = now


class ConvHub:
    """ All web users in the converse of one BBS listener.

        get_conv():  -> LocalConverse or None (popt_core.get_loConverse)
        accounts:    web.auth account source (lookup, is_blocked)
        security:    WebSecurity of the BBS listener (allow, audit) """

    def __init__(self, get_conv, accounts, security, max_users: int = CONV_MAX, poll_wait: float = POLL_WAIT,
                 idle_timeout: float = IDLE_TIMEOUT, clock=time.monotonic, lang: int = 0):
        self._get_conv = get_conv
        self.accounts = accounts
        self.security = security
        self.max_users = int(max_users)
        self.poll_wait = float(poll_wait)
        self.idle_timeout = float(idle_timeout)
        self._clock = clock
        self._lang = lang
        self._members = {}          # handle -> _Member
        self._waiting = 0
        self._waiting_ip = {}       # ip -> waiting polls of that IP
        self.max_wait = self.max_users
        self.max_wait_ip = self.max_users
        self._lock = threading.Lock()

    def set_wait_limits(self, max_conn: int, max_conn_ip: int):
        """ Waiting polls hold connections of the listener: at most half of them in all, and per IP two less
        than one IP may hold (0: polls of that IP answer at once). """
        self.max_wait = max(1, min(self.max_users, int(max_conn) // 2))
        self.max_wait_ip = max(0, int(max_conn_ip) - 2)

    # ------------------------------------------------------------------ helpers
    def _conv(self):
        try:
            return self._get_conv() if self._get_conv is not None else None
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('web_conv', 'get', ex.__class__.__name__),
                          f'Web converse: not reachable ({ex.__class__.__name__})')
            return None

    def _may_join(self, call: str, ip: str) -> bool:
        """ Fail closed (B-0318): every error means no. """
        try:
            account = self.accounts.lookup(call)
            if account is None or not account.can_login or account.state != STATE_FULL:
                return False
            # lookup() already counts the block list (Account.blocked -> can_login); a separate check
            # of the account source runs as well where it has one (UserDBAccounts.is_blocked, fail closed)
            is_blocked = getattr(self.accounts, 'is_blocked', None)
            if is_blocked is not None and is_blocked(call):
                return False
            return self.security.allow(ip) is True
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('web_conv', 'check', ex.__class__.__name__),
                          f'Web converse: join check failed ({ex.__class__.__name__}) - refused')
            return False

    def count(self) -> int:
        with self._lock:
            return len(self._members)

    def member(self, handle):
        with self._lock:
            return self._members.get(handle)

    # ------------------------------------------------------------------ actions
    def join(self, handle, call: str, ip: str, channel: int = 0, alive=None) -> str:
        """ alive: callable() -> bool, False once the web session ended (logout, expiry, password change,
        drop_user) - reap() then takes the member out of the converse within a tick. """
        conv = self._conv()
        if conv is None:
            return JOIN_OFF
        if not self._may_join(call, ip):
            return JOIN_DENIED
        with self._lock:
            if handle in self._members:
                return JOIN_TWICE
            if len(self._members) >= self.max_users:
                return JOIN_FULL
            member = _Member(call, ConvQueue(), self._clock(), ip, alive)
            self._members[handle] = member        # reserve the slot before the converse call
        try:
            ok = conv.bridge_login(handle, call, member.queue.sink, channel=int(channel), encoding='UTF-8',
                                   bridge='web', lang=self._lang)
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('web_conv', 'login', ex.__class__.__name__),
                          f'Web converse: bridge_login failed ({ex.__class__.__name__}) - refused')
            ok = False
        if not ok:
            with self._lock:
                self._members.pop(handle, None)
            return JOIN_REFUSED
        self.security.audit('web_conv_join', call, ip)
        return JOIN_OK

    def say(self, handle, line: str) -> bool:
        """ One input line (cleaned, cut to LINE_MAX; empty ones are dropped). False: not (any more) in the converse. """
        member = self.member(handle)
        conv = self._conv()
        if member is None or conv is None or member.queue.closed:
            return False
        text = clean_input(line)
        if not text.strip():
            return True             # empty lines never reach the converse (flood over radio, review R28)
        try:
            ok = conv.bridge_input(handle, text.encode('utf-8'))
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('web_conv', 'input', ex.__class__.__name__),
                          f'Web converse: input failed ({ex.__class__.__name__})')
            ok = False
        if not ok:
            self.leave(handle, GONE_CLOSED)
        return ok

    def poll(self, handle, after: int = 0, ip: str = ''):
        """ -> (lines [(n, text)], gone reason or '') ; waits up to poll_wait while nothing is new.
        Without a free wait slot it answers at once. """
        member = self.member(handle)
        if member is None:
            return [], GONE_CLOSED
        member.last_poll = self._clock()
        member.queue.ack(int(after))
        ip = ip or member.ip
        with self._lock:
            may_wait = self._waiting < self.max_wait and self._waiting_ip.get(ip, 0) < self.max_wait_ip
            if may_wait:
                self._waiting += 1
                self._waiting_ip[ip] = self._waiting_ip.get(ip, 0) + 1
        try:
            lines = member.queue.wait(int(after), self.poll_wait) if may_wait else member.queue.since(int(after))
        finally:
            if may_wait:
                with self._lock:
                    self._waiting -= 1
                    left = self._waiting_ip.get(ip, 1) - 1
                    if left > 0:
                        self._waiting_ip[ip] = left
                    else:
                        self._waiting_ip.pop(ip, None)
        member.last_poll = self._clock()
        if member.queue.overflow:
            self.leave(handle, GONE_QUEUE)
            return lines, GONE_QUEUE
        return lines, member.queue.closed

    def leave(self, handle, reason: str = GONE_CLOSED):
        """ Safe to call more than once (logout, session end, timeout, full queue). """
        with self._lock:
            member = self._members.pop(handle, None)
        if member is None:
            return
        member.queue.close(reason)
        conv = self._conv()
        if conv is not None:
            try:
                conv.bridge_logout(handle, reason)
            except Exception as ex:     # noqa: BLE001
                log_throttled(logger, logging.ERROR, ('web_conv', 'logout', ex.__class__.__name__),
                              f'Web converse: bridge_logout failed ({ex.__class__.__name__})')
        self.security.audit('web_conv_leave', member.call, member.ip, reason=reason)

    def reap(self):
        """ Tick of the listener (about 1 s): members whose web session ended, whose IP is blocked now or who
        stopped polling leave. """
        now = self._clock()
        with self._lock:
            members = list(self._members.items())
        for handle, member in members:
            if now - member.last_poll > self.idle_timeout:
                self.leave(handle, GONE_IDLE)
            elif not self._session_alive(member):
                self.leave(handle, GONE_ENDED)
            elif not self._ip_allowed(member.ip):
                self.leave(handle, GONE_BLOCKED)

    def _ip_allowed(self, ip: str) -> bool:
        """ Every tick (SECURITY>WEB-9 SOLL-1): a blocked IP sends no more requests (the listener refuses them
        first), so recheck() would never run - the member must still leave at once. Error = blocked. """
        try:
            return self.security.allow(ip) is True
        except Exception as ex:     # noqa: BLE001 - fail closed
            log_throttled(logger, logging.ERROR, ('web_conv', 'allow', ex.__class__.__name__),
                          f'Web converse: IP check failed ({ex.__class__.__name__}) - member leaves')
            return False

    @staticmethod
    def _session_alive(member) -> bool:
        if member.alive is None:
            return True
        try:
            return member.alive() is True
        except Exception as ex:     # noqa: BLE001 - fail closed: unknown = ended
            log_throttled(logger, logging.ERROR, ('web_conv', 'alive', ex.__class__.__name__),
                          f'Web converse: session check failed ({ex.__class__.__name__}) - member leaves')
            return False

    def recheck(self, handle) -> bool:
        """ Recheck at the next request after RECHECK s: account, block list and the
        security system for the IP again - any no or error -> leaves at once (SECURITY>WEB-6 SOLL-1). """
        member = self.member(handle)
        if member is None:
            return False
        now = self._clock()
        if now - member.checked < RECHECK:
            return True
        if self._may_join(member.call, member.ip):
            member.checked = now
            return True
        self.leave(handle, GONE_BLOCKED)
        return False

    def close_all(self, reason: str = GONE_CLOSED):
        with self._lock:
            handles = list(self._members)
        for handle in handles:
            self.leave(handle, reason)
