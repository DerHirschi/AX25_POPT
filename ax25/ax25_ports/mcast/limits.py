"""Limits of the AXIP MCast server against growth and floods (DEV-Multicast M2, user decisions 1, 2, 7).

* WelcomeLimiter   welcome UI to a non-member at most once per (call, IP) and interval, plus a global cap
* learned_to_drop  which learned non-member addresses to forget (age, count)
* PartnerCache     known AXIP partners (routing links, UserDB AXIP entries) - not MCast candidates

No locks inside: the server calls them under its own lock.
"""
import time

WELCOME_INTERVAL = 600      # s: one welcome per call and IP (question 2)
WELCOME_MAX_PER_MIN = 20    # welcomes in total per minute (question 2)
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

    def allow(self, call: str, ip: str) -> bool:
        now = self._clock()
        self._minute = [t for t in self._minute if now - t < 60]
        if len(self._sent) > 4 * LEARNED_MAX:
            self._sent = {k: t for k, t in self._sent.items() if now - t < self._interval}
        last = self._sent.get((call, ip))
        if last is not None and now - last < self._interval:
            self.suppressed += 1
            return False
        if len(self._minute) >= self._max_per_min:
            self.suppressed += 1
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
