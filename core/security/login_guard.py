"""
PoPT security: rising wait per (service, call) after failed logins (review L25, N43f, DEV-Web LoginBackoff).

The IP rules cannot slow down a login over radio (no IP) - this guard can: every service that reports
login_fail / login_ok with a call (report_conn does) feeds it, and asks before it checks the next
attempt:

    wait = sec.login_wait('prp', call)      # seconds; 0.0 = check the attempt now

After FREE failures the next attempt waits BASE seconds, every further failure doubles the wait up to
MAXIMUM; after FORGET seconds without a failure the call starts again. Counted per base call: all
SSIDs share one wait. A wait instead of a hard lock: calls are easy to fake on
radio, a stranger must not be able to lock the real station out for long (N43f). The sysop sees the
waiting calls (snapshot 'login_waits') and can lift a wait (admin.login_unlock). Same values as the
LoginBackoff of the web interface. Thread-safe, bounded, no I/O.

Per service (rules.LOGIN_FREE) the free failures may be fewer: the remote GUI waits after 3 (fern_gui 4.1, also over
loopback, where the IP brake and bans never apply). A strict service (rules.LOGIN_STRICT) never gives way when the
table is full of waiting calls: its new call is not taken in but waits as well (`saturated`), so flooding with
made-up calls cannot lift the wait of a real account (Security SOLL 1 to the S3.1 plan). An unknown call is counted
like a known one - the brake never tells which accounts exist.
"""
import threading
import time

from core.security.rules import LOGIN_FREE, LOGIN_STRICT, MAIL_GROUP, MAIL_SERVICES

FREE = 5                # failures until the first wait (after the 5th: 30 s)
BASE = 30.0             # first wait (s), doubles with every further failure
MAXIMUM = 900.0         # longest wait (15 min)
FORGET = 3600.0         # start again after an hour without failure
MAX_ENTRIES = 10000


class LoginGuard:
    def __init__(self, free: int = FREE, base: float = BASE, maximum: float = MAXIMUM, forget: float = FORGET,
                 max_entries: int = MAX_ENTRIES, clock=time.time, on_saturated=None):
        self.free = int(free)
        self.base = float(base)
        self.maximum = float(maximum)
        self.forget = float(forget)
        self.max_entries = int(max_entries)
        self._clock = clock
        self._lock = threading.Lock()
        self._fails = {}            # (service, call) -> [count, time of the last failure]
        self._saturated = {}        # strict service -> time a new call of it found the table full of waits
        self.on_saturated = on_saturated    # fnc(service), outside the lock: the engine raises a notice

    @staticmethod
    def key(service: str, call: str):
        """ Base call without SSID: a new SSID must not start a fresh count (all SSIDs of a station). The mail
            servers share one count per call (MAIL_GROUP, spec bbs_pop3 6.3): they check the same mail password. """
        service = str(service)
        if service in MAIL_SERVICES:
            service = MAIL_GROUP
        return service, str(call or '').strip().upper().split('-')[0][:12]

    def _free_of(self, service: str) -> int:
        return min(self.free, int(LOGIN_FREE.get(service, self.free)))

    def _delay(self, count: int, service: str = '') -> float:
        over = count - self._free_of(service)
        if over < 0:
            return 0.0
        return min(self.maximum, self.base * (2 ** min(over, 30)))

    def _get(self, key, now):
        rec = self._fails.get(key)
        if rec is not None and now - rec[1] > max(self.forget, self._delay(rec[0], key[0])):
            del self._fails[key]
            return None
        return rec

    def wait(self, service: str, call: str) -> float:
        key = self.key(service, call)
        if not key[1]:
            return 0.0
        now = self._clock()
        with self._lock:
            rec = self._get(key, now)
            if rec is None:
                return self._saturated_wait(key[0], now)
            return max(0.0, rec[1] + self._delay(rec[0], key[0]) - now)

    def _saturated_wait(self, service: str, now: float) -> float:
        """ a call of a strict service without its own entry while the table was full of waits: it waits BASE
            from the last time that happened (fail closed, never 'free' because the table had no room) """
        since = self._saturated.get(service)
        if since is None:
            return 0.0
        left = since + self.base - now
        if left <= 0 or len(self._fails) < self.max_entries:
            del self._saturated[service]
            return 0.0
        return left

    def fail(self, service: str, call: str) -> int:
        key = self.key(service, call)
        if not key[1]:
            return 0
        now = self._clock()
        full = False
        with self._lock:
            rec = self._get(key, now)
            if rec is None:
                if len(self._fails) >= self.max_entries and key[0] in LOGIN_STRICT:
                    self._drop_free(now)
                    if len(self._fails) >= self.max_entries:
                        self._saturated[key[0]] = now       # never push out a waiting call for a strict service
                        full = True
                if not full:
                    rec = self._fails[key] = [0, now]
                    if len(self._fails) > self.max_entries:
                        self._evict(now, key)
            if not full:
                rec[0] += 1
                rec[1] = now
                count = rec[0]
        if full:
            self._tell_saturated(key[0])
            return self._free_of(key[0]) + 1
        return count

    def _tell_saturated(self, service: str):
        fnc = self.on_saturated
        if fnc is None:
            return
        try:
            fnc(service)
        except Exception:           # noqa: BLE001 - a hint only, the call waits anyway
            pass

    def _drop_free(self, now: float):
        """ entries without a running wait go (they only count towards a later wait) """
        for key in list(self._fails):
            rec = self._fails[key]
            if rec[1] + self._delay(rec[0], key[0]) <= now:
                del self._fails[key]

    def _evict(self, now: float, keep):
        """ Full: drop entries without a running wait first, so trying many calls cannot reset the wait of a
            victim; only if all wait, the oldest goes - never one of a strict service (LOGIN_STRICT: a flood on
            another service must not lift its waits either); if only those wait, the new entry goes itself. """
        for key in list(self._fails):
            if len(self._fails) <= self.max_entries:
                return
            rec = self._fails[key]
            if key != keep and rec[1] + self._delay(rec[0], key[0]) <= now:
                del self._fails[key]
        while len(self._fails) > self.max_entries:
            old = next((k for k in self._fails if k != keep and k[0] not in LOGIN_STRICT), keep)
            del self._fails[old]

    def ok(self, service: str, call: str) -> bool:
        """ Valid login or sysop unlock: start again. False if the call had no failures. """
        with self._lock:
            return self._fails.pop(self.key(service, call), None) is not None

    unlock = ok

    def waiting(self) -> list:
        """ [{'service', 'call', 'fails', 'left'}] of the calls that wait now (sysop view). """
        now = self._clock()
        ret = []
        with self._lock:
            for key in list(self._fails):
                rec = self._get(key, now)
                if rec is None:
                    continue
                left = rec[1] + self._delay(rec[0], key[0]) - now
                if left > 0:
                    ret.append({'service': key[0], 'call': key[1], 'fails': rec[0], 'left': round(left, 1)})
        return sorted(ret, key=lambda ent: -ent['left'])

    def __len__(self):
        return len(self._fails)


# ---- per IP (R38 T-b, Telnet brute force): a brake per (service, ip) beside the one per call
IP_FREE = 10            # failures of one address until the first wait (after the 10th: 10 s)
IP_BASE = 10.0          # first wait (s), doubles with every further failure
IP_MAXIMUM = 300.0      # longest wait (5 min)
IP_FORGET = 900.0       # start again after 15 min without failure


class IPLoginGuard(LoginGuard):
    """ Rising wait per (service, ip) after failed logins, whatever call was tried: an attacker who tries
        many calls (or many passwords for unknown calls) from one address is slowed down as well (R38 T-b).
        Softer than the call brake - behind NAT many users share one address. Addresses on the protect list
        never wait (engine.login_wait_ip). Same bounds and eviction as the call brake. """
    def __init__(self, free: int = IP_FREE, base: float = IP_BASE, maximum: float = IP_MAXIMUM,
                 forget: float = IP_FORGET, max_entries: int = MAX_ENTRIES, clock=time.time):
        super().__init__(free, base, maximum, forget, max_entries, clock)

    @staticmethod
    def key(service: str, ip: str):
        return str(service), str(ip or '').strip().lower()[:45]

    def _free_of(self, service: str) -> int:
        return self.free            # LOGIN_FREE is a brake per account; the address brake keeps its own value
