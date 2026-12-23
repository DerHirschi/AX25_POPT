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
  When the logged-in limit is full, the oldest logged-in session is dropped. Per account at most
  max_user sessions, per network (/24, IPv6 /48) at most max_anon_net anonymous ones (SECURITY>WEB-19):
  in both cases the oldest of that account / net goes, never a session of someone else.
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
MAX_ANON_NET = 32       # ... of one network (/24, IPv6 /48): many IPs of one net cannot flush the rest
                        # (SECURITY>WEB-19 SOLL-3)
MAX_USER = 8            # logged-in sessions of one account: the oldest goes (SECURITY>WEB-19 SOLL-2)


def _unmapped(ip: str) -> str:
    """ ::ffff:198.51.100.7 -> 198.51.100.7 (dual-stack socket or proxy): an IPv4 client counts as IPv4, never
    with all others in '::/64' (SECURITY>WEB-24 S1) """
    if ':' not in ip:
        return ip
    try:
        mapped = ipaddress.IPv6Address(ip.split('%')[0]).ipv4_mapped
    except ValueError:
        return ip
    return str(mapped) if mapped is not None else ip


def ip_group(ip: str) -> str:
    """ IPv6: the /64 prefix (one host usually holds a whole /64 - R20b W-N3); IPv4 (also IPv4-mapped)
    the address. """
    ip = _unmapped(str(ip or ''))
    if ':' not in ip:
        return ip
    try:
        net = ipaddress.ip_network(ip.split('%')[0] + '/64', strict=False)
    except ValueError:
        return ip
    return str(net)


def net_group(ip: str) -> str:
    """ Network of a client for the anonymous limit: IPv4 /24 (also IPv4-mapped), IPv6 /48. Unparsable -> the
    value itself. """
    ip = _unmapped(str(ip or '').split('%')[0])
    try:
        addr = ipaddress.ip_address(ip.split('/')[0])
    except ValueError:
        return ip
    return str(ipaddress.ip_network(f'{addr}/{24 if addr.version == 4 else 48}', strict=False))


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode('ascii', 'replace')).hexdigest()


class Session:
    __slots__ = ('sid_hash', 'csrf', 'user', 'role', 'created', 'last_seen', 'data', 'ip', 'net')

    def __init__(self, sid_hash: str, now: float, user: str = '', role: str = '', ip: str = '', net: str = ''):
        self.sid_hash = sid_hash
        self.ip = ip
        self.net = net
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
                 clock=time.monotonic, max_anon: int = MAX_ANON, max_anon_ip: int = MAX_ANON_IP,
                 max_anon_net: int = MAX_ANON_NET, max_user: int = MAX_USER):
        self.idle_seconds = float(idle_seconds)
        self.abs_seconds = float(abs_seconds)
        self.max_sessions = int(max_sessions)
        self.max_anon = int(max_anon)
        self.max_anon_ip = int(max_anon_ip)
        self.max_anon_net = int(max_anon_net)
        self.max_user = int(max_user)
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions = {}         # sid_hash -> Session

    def __len__(self):
        with self._lock:
            return len(self._sessions)

    def _expired(self, sess: Session, now: float) -> bool:
        return now - sess.last_seen > self.idle_seconds or now - sess.created > self.abs_seconds

    def _drop_oldest(self, sessions, keep: int):
        """ Drops the oldest of sessions (by last use) so that keep - 1 remain: room for one new. """
        sessions = sorted(sessions, key=lambda s: s.last_seen)
        for sess in sessions[:max(0, len(sessions) - keep + 1)]:
            del self._sessions[sess.sid_hash]

    def _make_room(self, now: float, logged_in: bool, ip: str = '', user: str = '', net: str = ''):
        for key in [k for k, s in self._sessions.items() if self._expired(s, now)]:
            del self._sessions[key]
        if not logged_in and ip:
            self._drop_oldest([s for s in self._sessions.values() if not s.user and s.ip == ip], self.max_anon_ip)
        if not logged_in and net:
            self._drop_oldest([s for s in self._sessions.values() if not s.user and s.net == net], self.max_anon_net)
        if logged_in and user:
            self._drop_oldest([s for s in self._sessions.values() if s.user == user], self.max_user)
        limit = self.max_sessions if logged_in else self.max_anon
        same = [s for s in self._sessions.values() if bool(s.user) == logged_in]
        if len(same) >= limit:
            same.sort(key=lambda s: s.last_seen)
            for sess in same[:len(same) - limit + 1]:
                del self._sessions[sess.sid_hash]

    def create(self, user: str = '', role: str = '', ip: str = ''):
        """ -> (token for the cookie, Session). ip: client address (limits of anonymous sessions per IP - IPv6
        counted per /64 - and per network /24 or /48); user: at most max_user sessions per account. """
        token = secrets.token_urlsafe(32)
        now = self._clock()
        sess = Session(_digest(token), now, user, role, ip_group(ip), net_group(ip) if ip else '')
        with self._lock:
            self._make_room(now, bool(user), sess.ip, user, sess.net)
            self._sessions[sess.sid_hash] = sess
        return token, sess

    def get(self, token, touch: bool = True):
        """ Session of a cookie value, None if unknown or expired. touch: counts as activity (idle timeout);
        False for the background polls of the pages (hunt R42 W-H4). """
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
            if touch:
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
