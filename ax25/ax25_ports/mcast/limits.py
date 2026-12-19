"""Limits of the AXIP MCast server against growth and floods (DEV-Multicast M2, user decisions 1, 2, 7).

* WelcomeLimiter   at most once per (call, IP) and cooldown (0 = every frame), plus a global cap (0 = off)
* learned_to_drop  which learned non-member addresses to forget (age, count)
* PartnerCache     known AXIP partners (routing links, UserDB AXIP entries) - not MCast candidates

No locks inside: the server calls them under its own lock.
"""
import time

WELCOME_COOLDOWN_MIN = 10   # minutes per call and IP, configurable (user decision N17)
WELCOME_COOLDOWN_MAX = 1440  # minutes (one day)


def clamp_cooldown(value, default=WELCOME_COOLDOWN_MIN) -> int:
    """ mcast_welcome_cooldown as stored: int minutes 0..WELCOME_COOLDOWN_MAX, invalid -> default """
    try:
        return min(WELCOME_COOLDOWN_MAX, max(0, int(value)))
    except (TypeError, ValueError):
        return int(default)


WELCOME_INTERVAL = WELCOME_COOLDOWN_MIN * 60
WELCOME_MAX_PER_MIN = 20    # notices in total per minute, protection only (question 2), 0 = off
WELCOME_MEMORY_MAX = 1024   # (call, IP) entries kept for the cooldown (question 1: memory only, bounded, aged)
REPORT_INTERVAL = 600       # s: security report / log line per call and IP
LEARNED_MAX = 256           # learned non-member addresses kept in memory (question 1)
LEARNED_MAX_AGE = 24 * 3600  # s (question 1)
PARTNER_REFRESH = 60        # s


class WelcomeLimiter:
    def __init__(self, interval=WELCOME_INTERVAL, max_per_min=WELCOME_MAX_PER_MIN, clock=time.time):
        self._interval = interval
        self._max_per_min = max_per_min
        self._clock = clock
        self._sent = {}         # (call, ip) -> time of the last welcome
        self._minute = []       # times of the welcomes of the last 60 s
        self.suppressed = 0

        self.braked = 0         # suppressed by the global cap

    def set_interval(self, seconds):
        try:
            self._interval = max(0.0, float(seconds))
        except (TypeError, ValueError):
            self._interval = WELCOME_INTERVAL

    def set_max_per_min(self, max_per_min):
        try:
            self._max_per_min = max(0, int(max_per_min))
        except (TypeError, ValueError):
            self._max_per_min = WELCOME_MAX_PER_MIN

    def allow(self, call: str, ip: str) -> bool:
        now = self._clock()
        self._minute = [t for t in self._minute if now - t < 60]
        if len(self._sent) >= WELCOME_MEMORY_MAX:
            self._sent = {k: t for k, t in self._sent.items() if now - t < self._interval}
            if len(self._sent) >= WELCOME_MEMORY_MAX:
                newest = sorted(self._sent.items(), key=lambda kv: kv[1])[len(self._sent) // 2:]
                self._sent = dict(newest)
        last = self._sent.get((call, ip))
        if self._interval and last is not None and now - last < self._interval:
            self.suppressed += 1
            return False
        if self._max_per_min and len(self._minute) >= self._max_per_min:
            self.suppressed += 1
            self.braked += 1
            return False
        self._sent[(call, ip)] = now
        self._minute.append(now)
        return True


def learned_to_drop(learned: dict, now: float, max_count=LEARNED_MAX, max_age=LEARNED_MAX_AGE) -> list:
    """ learned: {call: last heard}. Returns the calls to forget: older than max_age, then the oldest
        until at most max_count remain. """
    drop = [call for call, ts in learned.items() if now - ts > max_age]
    rest = sorted(((ts, call) for call, ts in learned.items() if now - ts <= max_age))
    if len(rest) > max_count:
        drop += [call for _ts, call in rest[:len(rest) - max_count]]
    return drop


class PartnerCache:
    """ Known AXIP partners and own calls. source() -> (calls, ips, own_calls); refreshed at most every PARTNER_REFRESH s. """
    def __init__(self, source, clock=time.time):
        self._source = source
        self._clock = clock
        self._next = 0.0
        self._calls = frozenset()
        self._ips = frozenset()
        self._own = frozenset()

    def _refresh(self):
        now = self._clock()
        if now < self._next:
            return
        self._next = now + PARTNER_REFRESH
        try:
            calls, ips, own = self._source()
            self._calls, self._ips, self._own = frozenset(calls), frozenset(ips), frozenset(own)
        except Exception:       # a missing routing config / UserDB must never stop the multicast
            self._calls, self._ips, self._own = frozenset(), frozenset(), frozenset()

    def own_calls(self) -> frozenset:
        self._refresh()
        return self._own

    def is_partner(self, call: str, base_call: str, ip: str) -> bool:
        self._refresh()
        return call in self._calls or base_call in self._calls or ip in self._ips


def partner_source(popt_cfg, user_db):
    """ (partner calls, partner IPs, own station calls): routing links and UserDB entries with an AXIP address
        (like core/security/admin.py) and the calls of the own stations """
    def _source():
        calls, ips = set(), set()
        own = set(str(c) for c in (popt_cfg.get_stat_CFGs() or {}).keys())
        for link in (popt_cfg.get_routing_cfg() or {}).get('links', []) or []:
            if link.get('axip_ip'):
                calls.add(str(link.get('call', '')))
                calls.add(str(link.get('call', '')).split('-')[0])
                ips.add(str(link['axip_ip']))
        for call, ent in list(getattr(user_db, 'db', {}).items()):
            axip = getattr(ent, 'AXIP', ('', 0)) or ('', 0)
            if axip and axip[0]:
                calls.add(str(call))
        calls.discard('')
        return calls, ips, own
    return _source
