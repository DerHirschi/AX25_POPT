"""
Web sessions (DEV-Web W0, PLAN_WEB §3.9 "Anfragen und Sitzungen").

* Memory only: a PoPT restart ends every session (Q19, no token on the SD card).
* 256-bit random tokens (secrets); the store keeps only their SHA-256, so a memory dump or a
  debug print of the store never shows a usable cookie value.
* One CSRF token per session (sent by the page in the X-CSRF header, compared in constant time).
* Idle timeout and absolute lifetime per area; new session id after login (session fixation).
* Bounded: at most max_sessions; the oldest idle one is dropped first.
Thread-safe (the HTTP server runs one thread per connection).
"""
import hashlib
import hmac
import secrets
import threading
import time

MAX_SESSIONS = 1000


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode('ascii', 'replace')).hexdigest()


class Session:
    __slots__ = ('sid_hash', 'csrf', 'user', 'role', 'created', 'last_seen', 'data')

    def __init__(self, sid_hash: str, now: float, user: str = '', role: str = ''):
        self.sid_hash = sid_hash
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
                 clock=time.monotonic):
        self.idle_seconds = float(idle_seconds)
        self.abs_seconds = float(abs_seconds)
        self.max_sessions = int(max_sessions)
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions = {}         # sid_hash -> Session

    def __len__(self):
        with self._lock:
            return len(self._sessions)

    def _expired(self, sess: Session, now: float) -> bool:
        return now - sess.last_seen > self.idle_seconds or now - sess.created > self.abs_seconds

    def _make_room(self, now: float):
        for key in [k for k, s in self._sessions.items() if self._expired(s, now)]:
            del self._sessions[key]
        while len(self._sessions) >= self.max_sessions:
            oldest = min(self._sessions.values(), key=lambda s: s.last_seen)
            del self._sessions[oldest.sid_hash]

    def create(self, user: str = '', role: str = ''):
        """ -> (token for the cookie, Session) """
        token = secrets.token_urlsafe(32)
        now = self._clock()
        sess = Session(_digest(token), now, user, role)
        with self._lock:
            self._make_room(now)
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

    def rotate(self, token, user: str, role: str):
        """ Login: drop the old session (if any), return a new (token, Session) for user/role. """
        self.drop(token)
        return self.create(user, role)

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
