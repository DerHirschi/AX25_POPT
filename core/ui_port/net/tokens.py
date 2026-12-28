"""
S3.1 (fern_gui.md §4.2, §4.3, MUSS 2): the logins of the gui listener.

    store = TokenStore(max_gui=3)
    login, token, ticket = store.new(call, role, session, conn_key, ip, fingerprint, lock_gen)
    login = store.check(token, conn_key)            # control connection; AuthFailed else
    store.attach(token, ticket, conn_key, ip)       # the event connection binds itself (token + ticket + address)
    store.conn_closed(conn_key)                     # control connection closed: the login ends (or waits, below)
    secret = store.new_resume(login)                # TB-FG-2: the login may wait for its client after a stall
    login, token, ticket, secret = store.resume(secret, conn_key, ip, tls=..)   # ... and go on there

TB-FG-2 (SECURITY>WEB-81, fern_gui.md §4.2a): a login with a resume secret does not end when its control
connection closes: it is 'detached' for at most resume_s (no request, no events; idle_s and max_s go on, the
detach never resets them). resume() on a new connection takes it over with the secret: single use, a new token,
ticket and secret; the old control and event connection are dropped (on_drop), the step-up is the caller's to
drop. Without TLS only from the same address group (IPv4: the address, IPv6: its /64); a login made over TLS
resumes only over TLS. A wrong, foreign or old secret gives the same AuthFailed; resume_why() tells the caller
(audit, brake) whether the secret was unknown ('unknown': counts into the brake) or of an ended login.

- Token and ticket: secrets.token_urlsafe(32) (256 bit). Only their SHA-256 is kept; the comparison is
  hmac.compare_digest. Neither is ever logged.
- A token is bound to the TCP connection of its login (conn_key, issued by the listener per connection and never
  reused). On another connection it is refused; the store reports that (on_misuse 'token_reuse').
- The ticket is single use, valid TICKET_TTL_S, only with its own token and from the address of the control
  connection.
- A login ends on logout, when its control connection closes, after idle_s without a request, after max_s, when
  validate(login) says no or raises (account changed, "remote off": fail-closed), and when the store is cleared
  (listener stop, core restart: tokens live in memory only). on_end(login, why) then closes its session.
"""
import collections
import hashlib
import hmac
import ipaddress
import logging
import secrets
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.net import IDLE_S, MAX_GUI, MAX_S, RESUME_MAX_S, RESUME_MIN_S, RESUME_S, TICKET_TTL_S
from core.ui_port.net.errors import AuthFailed, Refused

GONE_KEEP_S = 120.0     # why a login ended, kept by its token hash this long (R71: the client shows why) ...
GONE_MAX = 64           # ... for at most this many ended logins


def _hash(secret: str) -> bytes:
    return hashlib.sha256(str(secret).encode('utf-8', 'replace')).digest()


def ip_group(ip) -> str:
    """ TB-FG-2: the address group a resume without TLS must come from - IPv4 (also IPv4-mapped): the address,
    IPv6: its /64 (as web.session.ip_group); unparsable: the value itself """
    text = str(ip or '').split('%')[0]
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return text
    mapped = getattr(addr, 'ipv4_mapped', None)
    if mapped is not None:
        return str(mapped)
    if addr.version == 4:
        return str(addr)
    return str(ipaddress.ip_network(f'{addr}/64', strict=False))


def clamp_resume(value) -> float:
    """ RESUME_S clamped to RESUME_MIN_S..RESUME_MAX_S; 0 (or less): no resume at all; not a number: RESUME_S """
    try:
        value = float(value)
    except (TypeError, ValueError):
        return float(RESUME_S)
    if value != value:              # NaN
        return float(RESUME_S)
    if value <= 0:
        return 0.0
    return float(min(max(value, RESUME_MIN_S), RESUME_MAX_S))


class Login:
    """ one logged-in GUI; never holds the token, the ticket or the password in clear """
    __slots__ = ('token_hash', 'ticket_hash', 'ticket_until', 'call', 'role', 'session', 'stream', 'conn_key',
                 'event_conn', 'ip', 'created', 'last', 'fingerprint', 'lock_gen', 'ended', 'client_id',
                 'resume_hash', 'detached', 'tls')

    def __init__(self, token_hash, call, role, session, conn_key, ip, fingerprint, lock_gen, now):
        self.token_hash = token_hash
        self.ticket_hash = None
        self.ticket_until = 0.0
        self.call = call
        self.role = role
        self.session = session
        self.stream = None
        self.conn_key = conn_key
        self.event_conn = None
        self.ip = ip
        self.created = self.last = now
        self.fingerprint = fingerprint
        self.lock_gen = lock_gen
        self.ended = ''
        self.client_id = getattr(session, 'client_id', '')
        self.resume_hash = None         # TB-FG-2: SHA-256 of the resume secret (None: the login ends with its conn)
        self.detached = None            # monotonic time its control connection closed while it waits (None: bound)
        self.tls = False                # the login was made over TLS (a resume then needs TLS too, SECURITY>WEB-81)

    def __repr__(self):
        return f'Login({self.client_id}, {self.role})'


class TokenStore:
    def __init__(self, max_gui: int = MAX_GUI, idle_s: float = IDLE_S, max_s: float = MAX_S,
                 ticket_s: float = TICKET_TTL_S, validate=None, on_end=None, on_misuse=None, clock=None,
                 resume_s: float = RESUME_S, on_drop=None):
        self.max_gui = int(max_gui)
        self.idle_s = float(idle_s)
        self.max_s = float(max_s)
        self.ticket_s = float(ticket_s)
        self.validate = validate            # validate(login) -> '' (still good) | why it ends; raising = ends
        self.on_end = on_end                # on_end(login, why)
        self.on_misuse = on_misuse          # on_misuse(kind, login, ip): 'token_reuse' | 'ticket_bad'
        self.resume_s = clamp_resume(resume_s)  # TB-FG-2: how long a login waits for its client (0: never)
        self.on_drop = on_drop              # on_drop(conn_key): a resume took the login over - close that connection
        self.clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._logins = {}                   # token hash -> Login
        self._gone = collections.OrderedDict()  # token hash -> (why, time) of an ended login (ended_why)
        self._gone_resume = collections.OrderedDict()   # resume hash -> time of an ended login (resume_why)
        self._used_resume = collections.OrderedDict()   # resume hash used once -> (token hash, time) (replay)
        self._resume_why = threading.local()

    # ------------------------------------------------------------------ new
    def _others(self, call) -> list:
        """ lock held: the logins of other calls (one login per call, SECURITY>KOORDINATION-405 S4) """
        return [login for login in self._logins.values() if login.call != call]

    def free(self, call=None) -> bool:
        """ a place for a new login of call (its own old login does not count: the new one replaces it) """
        with self._lock:
            return len(self._others(call)) < self.max_gui

    def new(self, call, role, session, conn_key, ip, fingerprint=None, lock_gen=0):
        """ -> (login, token, ticket); an old login of the same call ends ('replaced'); Refused when max_gui
        logins of other calls are there """
        token = secrets.token_urlsafe(32)
        with self._lock:
            if len(self._others(call)) >= self.max_gui:
                raise Refused('too many remote GUIs logged in')
            for old in [lg for lg in self._logins.values() if lg.call == call]:
                self._end(old, 'replaced')
            login = Login(_hash(token), call, role, session, conn_key, ip, fingerprint, lock_gen, self.clock())
            self._logins[login.token_hash] = login
            ticket = self._new_ticket(login)
        return login, token, ticket

    def _new_ticket(self, login) -> str:
        ticket = secrets.token_urlsafe(32)
        login.ticket_hash = _hash(ticket)
        login.ticket_until = self.clock() + self.ticket_s
        return ticket

    def new_ticket(self, login) -> str:
        with self._lock:
            return self._new_ticket(login)

    # ------------------------------------------------------------------ checks (fail closed)
    def _find(self, token):
        if not isinstance(token, str) or not token or len(token) > 128:
            return None
        digest = _hash(token)
        login = self._logins.get(digest)
        if login is None or not hmac.compare_digest(login.token_hash, digest):
            return None
        return login

    def ended_why(self, token) -> str:
        """ why the login of this token ended, if it did in the last GONE_KEEP_S; '' otherwise (R71: the events
        answer names it to the holder of the token, nobody else) """
        if not isinstance(token, str) or not token or len(token) > 128:
            return ''
        digest = _hash(token)
        with self._lock:
            hit = self._gone.get(digest)
            if hit is None or hit[1] < self.clock() - GONE_KEEP_S:
                return ''
            return hit[0]

    def _still_good(self, login, now) -> str:
        if login.detached is not None and now - login.detached > self.resume_s:
            return 'connection_closed'
        if now - login.last > self.idle_s:
            return 'idle'
        if now - login.created > self.max_s:
            return 'max_age'
        if self.validate is not None:
            try:
                why = self.validate(login)
            except Exception as ex:         # noqa: BLE001 - a check that raises ends the login (MUSS 4)
                log_throttled(logger, logging.ERROR, ('gui_validate', ex.__class__.__name__),
                              f'GUI listener: account check failed ({ex.__class__.__name__}) - login ended')
                return 'check_failed'
            if why:
                return str(why)
        return ''

    def check(self, token, conn_key, ip: str = '', event: bool = False):
        """ the login of a request. event=False: only on its control connection; event=True: only on its event
        connection. -> Login, else AuthFailed (the login ends when it is no longer good) """
        now = self.clock()
        with self._lock:
            login = self._find(token)
            if login is None:
                raise AuthFailed('not logged in')
            own = login.event_conn if event else login.conn_key
            if own is None or conn_key != own:
                misuse = True
            else:
                misuse = False
                why = self._still_good(login, now)
                if why:
                    self._end(login, why)
                    raise AuthFailed('not logged in')
                login.last = now
        if misuse:
            self._misuse('token_reuse', login, ip)
            raise AuthFailed('not logged in')
        return login

    def attach(self, token, ticket, conn_key, ip: str):
        """ the event connection of a login: its token, its ticket (single use, in time), the address of the
        control connection, not the control connection itself -> Login, else AuthFailed """
        now = self.clock()
        bad = None
        with self._lock:
            login = self._find(token)
            if login is None:
                bad = 'token'
            else:
                ok_ticket = (login.ticket_hash is not None and isinstance(ticket, str) and len(ticket) <= 128
                             and hmac.compare_digest(login.ticket_hash, _hash(ticket)))
                if ok_ticket:
                    login.ticket_hash = None            # single use, also when the rest fails
                if not ok_ticket or now > login.ticket_until or ip != login.ip or conn_key == login.conn_key:
                    bad = 'ticket'
                else:
                    why = self._still_good(login, now)
                    if why:
                        self._end(login, why)
                        raise AuthFailed('not logged in')
                    login.event_conn = conn_key
                    login.last = now
        if bad == 'ticket':
            self._misuse('ticket_bad', login, ip)
        if bad:
            raise AuthFailed('not logged in')
        return login

    def _misuse(self, kind, login, ip):
        if self.on_misuse is None:
            return
        try:
            self.on_misuse(kind, login, ip)
        except Exception as ex:     # noqa: BLE001 - the request is refused anyway
            log_throttled(logger, logging.ERROR, ('gui_misuse', kind, ex.__class__.__name__),
                          f'GUI listener: report {kind} failed ({ex.__class__.__name__})')

    # ------------------------------------------------------------------ ends
    def _end(self, login, why: str):
        """ lock held """
        if self._logins.pop(login.token_hash, None) is None:
            return
        login.ended = why or 'end'
        now = self.clock()
        self._gone[login.token_hash] = (login.ended, now)
        while self._gone and (len(self._gone) > GONE_MAX or next(iter(self._gone.values()))[1] < now - GONE_KEEP_S):
            self._gone.popitem(last=False)
        login.ticket_hash = None
        if login.resume_hash is not None:
            self._gone_resume[login.resume_hash] = now
            while self._gone_resume and (len(self._gone_resume) > GONE_MAX
                                         or next(iter(self._gone_resume.values())) < now - GONE_KEEP_S):
                self._gone_resume.popitem(last=False)
            login.resume_hash = None
        if self.on_end is not None:
            try:
                self.on_end(login, login.ended)
            except Exception as ex:     # noqa: BLE001 - the login is gone anyway
                log_throttled(logger, logging.ERROR, ('gui_end', ex.__class__.__name__),
                              f'GUI listener: ending a login failed ({ex.__class__.__name__})', exc_info=True)

    def end(self, login, why: str):
        with self._lock:
            self._end(login, why)

    # ------------------------------------------------------------------ resume (TB-FG-2)
    def new_resume(self, login) -> str:
        """ a (new) resume secret of a login that is still there; '' when resume is off or the login is gone """
        if self.resume_s <= 0:
            return ''
        secret = secrets.token_urlsafe(32)
        with self._lock:
            if self._logins.get(login.token_hash) is not login:
                return ''
            login.resume_hash = _hash(secret)
        return secret

    def _drop(self, keys):
        """ lock NOT held (the listener takes its own lock and asks bound() under it): the connections a resume
        or a detach took the login from are closed by the listener """
        if self.on_drop is None:
            return
        try:
            for conn_key in keys:
                self.on_drop(conn_key)
        except Exception as ex:     # noqa: BLE001 - its key is no longer bound: a request there is refused anyway
            log_throttled(logger, logging.ERROR, ('gui_drop', ex.__class__.__name__),
                          f'GUI listener: closing a taken-over connection failed ({ex.__class__.__name__})')

    def resume_why(self) -> str:
        """ why the last resume() of this thread failed: 'unknown' (no such secret: counts into the brake),
        'ended' (the secret of an ended login), 'reused' (a used one again: the login ended), 'tls' / 'ip' (the
        right secret on the wrong way: the login ended), 'bound', or a _still_good reason """
        return getattr(self._resume_why, 'why', '')

    def _resume_fail(self, why):
        self._resume_why.why = why
        raise AuthFailed('resume not possible, log in again')

    def _note_used(self, digest, login, now):
        """ lock held: a used secret is remembered GONE_KEEP_S - shown again it is a stolen one (CORE>WEB-12) """
        self._used_resume[digest] = (login.token_hash, now)
        while self._used_resume and (len(self._used_resume) > GONE_MAX
                                     or next(iter(self._used_resume.values()))[1] < now - GONE_KEEP_S):
            self._used_resume.popitem(last=False)

    def resume(self, secret, conn_key, ip: str, tls: bool):
        """ -> (login, token, ticket, secret, ip_changed): the login of the secret on this connection, with a new
        token, ticket and secret; AuthFailed (always the same) else - resume_why() names the reason """
        self._resume_why.why = ''
        if not isinstance(secret, str) or not secret or len(secret) > 128 or self.resume_s <= 0:
            self._resume_fail('unknown')
        digest = _hash(secret)
        now = self.clock()
        misuse = None
        try:
            with self._lock:
                login = next((lg for lg in self._logins.values()
                              if lg.resume_hash is not None and hmac.compare_digest(lg.resume_hash, digest)), None)
                if login is None:
                    used = self._used_resume.pop(digest, None)
                    victim = self._logins.get(used[0]) if used is not None and used[1] >= now - GONE_KEEP_S \
                        else None
                    if victim is not None:
                        # CORE>WEB-12 SOLL 1: a used secret again - a copy of it is around; the login ends at once
                        # (the real client logs in again), reported as token_reuse, never into the brake
                        self._end(victim, 'resume_misuse')
                        misuse = ('token_reuse', victim)
                        self._resume_fail('reused')
                    gone = self._gone_resume.get(digest)
                    self._resume_fail('ended' if gone is not None and gone >= now - GONE_KEEP_S else 'unknown')
                if conn_key is None or self.bound(conn_key):
                    self._resume_fail('bound')
                if login.tls and not tls:
                    self._end(login, 'resume_misuse')     # SECURITY>WEB-83 KANN 1: the right secret, wrong way
                    self._resume_fail('tls')        # MUSS 1: the rules of the new connection, never weaker
                ip_changed = ip_group(ip) != ip_group(login.ip)
                if ip_changed and not tls:
                    self._end(login, 'resume_misuse')     # ... read along without TLS and shown from elsewhere
                    self._resume_fail('ip')         # without TLS only from the same address group
        except AuthFailed:
            if misuse is not None:
                self._misuse(misuse[0], misuse[1], ip)
            raise
        with self._lock:
            if self._logins.get(login.token_hash) is not login:
                self._resume_fail('ended')          # ended between the two locks
            why = self._still_good(login, now)
            if why:
                self._end(login, why)
                self._resume_fail(why)
            # single use: a new token, ticket and secret; the old connections are dropped (one control connection)
            old = [k for k in (login.conn_key, login.event_conn) if k is not None]
            token = secrets.token_urlsafe(32)
            new_secret = secrets.token_urlsafe(32)
            self._logins.pop(login.token_hash, None)
            login.token_hash = _hash(token)
            self._logins[login.token_hash] = login
            self._note_used(digest, login, now)
            login.resume_hash = _hash(new_secret)
            login.conn_key = conn_key
            login.event_conn = None
            login.detached = None
            login.ip = ip
            ticket = self._new_ticket(login)    # login.last stays: a resume is no request (idle_s goes on)
        self._drop(old)
        return login, token, ticket, new_secret, ip_changed

    def set_fingerprint(self, login, fingerprint) -> bool:
        """ under the lock (SECURITY>WEB-47 KANN 1): the new account fingerprint of a login that is still there """
        with self._lock:
            if self._logins.get(login.token_hash) is not login:
                return False
            login.fingerprint = fingerprint
            return True

    def conn_closed(self, conn_key):
        """ a connection of the listener closed: its control connection ends the login, an event connection only
        loses its binding (a new ticket binds the next one, §4.2) """
        drop = []
        with self._lock:
            for login in list(self._logins.values()):
                if login.conn_key == conn_key:
                    if login.resume_hash is None or self.resume_s <= 0:
                        self._end(login, 'connection_closed')
                        continue
                    # TB-FG-2: it waits up to resume_s for its client; no request and no events meanwhile
                    login.conn_key = None
                    login.detached = self.clock()
                    login.ticket_hash = None
                    old_event, login.event_conn = login.event_conn, None
                    stream = login.stream
                    if stream is not None:
                        stream.wake()
                    if old_event is not None:
                        drop.append(old_event)
                elif login.event_conn == conn_key:
                    login.event_conn = None
                    stream = login.stream
                    if stream is not None:
                        stream.wake()
        self._drop(drop)

    def bound(self, conn_key) -> bool:
        """ the connection belongs to a login (control or event connection) """
        with self._lock:
            return conn_key is not None and any(conn_key in (login.conn_key, login.event_conn)
                                                for login in self._logins.values())

    def sweep(self):
        """ about once a second: idle, max age and account checks of every login """
        now = self.clock()
        with self._lock:
            for login in list(self._logins.values()):
                why = self._still_good(login, now)
                if why:
                    self._end(login, why)

    def clear(self, why: str):
        with self._lock:
            for login in list(self._logins.values()):
                self._end(login, why)

    def logins(self) -> list:
        with self._lock:
            return list(self._logins.values())

    def __len__(self):
        with self._lock:
            return len(self._logins)
