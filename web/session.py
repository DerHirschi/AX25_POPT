"""
Web sessions (DEV-Web W0, PLAN_WEB §3.9 "Anfragen und Sitzungen").

* Memory only: a PoPT restart ends every session (Q19, no token on the SD card).
* 256-bit random tokens (secrets); the store keeps only their SHA-256, so a memory dump or a
  debug print of the store never shows a usable cookie value.
* One CSRF token per session (sent by the page in the X-CSRF header, compared in constant time).
* Idle timeout and absolute lifetime per area; new session id after login (session fixation).
* Bounded, with separate limits (R17b SOLL): at most max_sessions logged-in sessions and
  max_anon anonymous ones (page opened, not logged in). A new anonymous session only ever drops
  the oldest anonymous one, so a flood of anonymous requests never ends a logged-in session.
  When the logged-in limit is full, the oldest logged-in session is dropped.
Thread-safe (the HTTP server runs one thread per connection).
"""
import hashlib
import hmac
import ipaddress
import secrets
import threading
import time

MAX_SESSIONS = 1000
MAX_ANON = 256
MAX_ANON_IP = 8         # anonymous sessions of one IP: a flood only pushes out its own (R18 S5)


def ip_group(ip: str) -> str:
    """ IPv6: the /64 prefix (one host usually holds a whole /64 - R20b W-N3); IPv4 unchanged. """
    ip = str(ip or '')
    if ':' not in ip:
        return ip
    try:
        net = ipaddress.ip_network(ip.split('%')[0] + '/64', strict=False)
    except ValueError:
        return ip
    return str(net)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode('ascii', 'replace')).hexdigest()


class Session:
    __slots__ = ('sid_hash', 'csrf', 'user', 'role', 'created', 'last_seen', 'data', 'ip')

    def __init__(self, sid_hash: str, now: float, user: str = '', role: str = '', ip: str = ''):
        self.sid_hash = sid_hash
        self.ip = ip
        self.csrf = secrets.token_urlsafe(32)
        self.user = user
        self.role = role
        self.created = now
        self.last_seen = now
        self.data = {}

    def check_csrf(self, value) -> bool:
        if not isinstance(value, str) or not value:
            return False
        return hmac.compare_digest(value.encode('ascii', 'replace'), self.csrf.encode('ascii'))


class SessionStore:
    def __init__(self, idle_seconds: float, abs_seconds: float, max_sessions: int = MAX_SESSIONS,
                 clock=time.monotonic, max_anon: int = MAX_ANON, max_anon_ip: int = MAX_ANON_IP):
        self.idle_seconds = float(idle_seconds)
        self.abs_seconds = float(abs_seconds)
        self.max_sessions = int(max_sessions)
        self.max_anon = int(max_anon)
        self.max_anon_ip = int(max_anon_ip)
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions = {}         # sid_hash -> Session

    def __len__(self):
        with self._lock:
            return len(self._sessions)

    def _expired(self, sess: Session, now: float) -> bool:
        return now - sess.last_seen > self.idle_seconds or now - sess.created > self.abs_seconds

    def _make_room(self, now: float, logged_in: bool, ip: str = ''):
        for key in [k for k, s in self._sessions.items() if self._expired(s, now)]:
            del self._sessions[key]
        if not logged_in and ip:
            own = sorted((s for s in self._sessions.values() if not s.user and s.ip == ip), key=lambda s: s.last_seen)
            for sess in own[:max(0, len(own) - self.max_anon_ip + 1)]:
                del self._sessions[sess.sid_hash]
        limit = self.max_sessions if logged_in else self.max_anon
        same = [s for s in self._sessions.values() if bool(s.user) == logged_in]
        if len(same) >= limit:
            same.sort(key=lambda s: s.last_seen)
            for sess in same[:len(same) - limit + 1]:
                del self._sessions[sess.sid_hash]

    def create(self, user: str = '', role: str = '', ip: str = ''):
        """ -> (token for the cookie, Session). ip: client address (limit of anonymous sessions per IP;
        IPv6 counted per /64). """
        token = secrets.token_urlsafe(32)
        now = self._clock()
        sess = Session(_digest(token), now, user, role, ip_group(ip))
        with self._lock:
            self._make_room(now, bool(user), ip_group(ip))
            self._sessions[sess.sid_hash] = sess
        return token, sess

    def get(self, token):
        """ Session of a cookie value (touches it), None if unknown or expired. """
        if not isinstance(token, str) or not token or len(token) > 128:
            return None
        key = _digest(token)
        now = self._clock()
        with self._lock:
            sess = self._sessions.get(key)
            if sess is None:
                return None
            if self._expired(sess, now):
                del self._sessions[key]
                return None
            sess.last_seen = now
            return sess

    def rotate(self, token, user: str, role: str, ip: str = ''):
        """ Login: drop the old session (if any), return a new (token, Session) for user/role. """
        self.drop(token)
        return self.create(user, role, ip)

    def alive(self, sid_hash: str) -> bool:
        """ Does the session still exist (not dropped, not expired)? Does not touch it. """
        now = self._clock()
        with self._lock:
            sess = self._sessions.get(sid_hash)
            return sess is not None and not self._expired(sess, now)

    def drop(self, token):
        if not isinstance(token, str) or not token:
            return
        with self._lock:
            self._sessions.pop(_digest(token), None)

    def drop_user(self, user: str) -> int:
        """ End every session of a user (password changed, account locked). """
        with self._lock:
            keys = [k for k, s in self._sessions.items() if s.user == user]
            for key in keys:
                del self._sessions[key]
        return len(keys)

    def clear(self):
        with self._lock:
            self._sessions.clear()
