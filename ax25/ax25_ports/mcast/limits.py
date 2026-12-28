"""Limits of the AXIP MCast server against growth and floods (DEV-Multicast M2, user decisions 1, 2, 7).

* WelcomeLimiter   at most once per key (the server: per station, CORE-171) and cooldown (0 = every frame),
                   plus a global cap (0 = off)
* learned_to_drop  which learned non-member addresses to forget (age, count)
* MemberRateLimiter  frames per second and member (token bucket, burst max(rate, 64)), excess dropped (0 = off)
* PartnerCache     known AXIP partners (routing links; UserDB AXIP entries no more, CORE-172) - not MCast candidates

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
MEMBER_MAX_PPS = 20         # frames per second and member (decision A, KOORDINATION>MULTICAST-13), 0 = off
MEMBER_MAX_PPS_MAX = 1000
MEMBER_RATE_MEMORY = 1024   # members tracked by the rate limiter (bounded, idle ones dropped first)
# a full modulo 128 window (parm_eax_maxframe up to 63) plus one must pass in one block: the spec recommends
# modulo 128 over MCast (section 5.2), a smaller bucket dropped part of every window (DEV-Plan-Protokoll MUSS 1)
MEMBER_BURST_MIN = 64


def clamp_member_pps(value, default=MEMBER_MAX_PPS) -> int:
    """ mcast_member_max_pps as stored: int 0..MEMBER_MAX_PPS_MAX, invalid -> default """
    try:
        return min(MEMBER_MAX_PPS_MAX, max(0, int(value)))
    except (TypeError, ValueError):
        return int(default)


class WelcomeLimiter:
    """ Monotonic clock (DEV-Security SOLL): with the wall clock stepping back (NTP on a Pi without RTC) the
        cooldowns and the global cap stayed blocked until the clock caught up; times 'in the future' count as
        expired anyway. """
    def __init__(self, interval=WELCOME_INTERVAL, max_per_min=WELCOME_MAX_PER_MIN, clock=time.monotonic):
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
        self._minute = [t for t in self._minute if 0 <= now - t < 60]
        if len(self._sent) >= WELCOME_MEMORY_MAX:
            self._sent = {k: t for k, t in self._sent.items() if 0 <= now - t < self._interval}
            if len(self._sent) >= WELCOME_MEMORY_MAX:
                newest = sorted(self._sent.items(), key=lambda kv: kv[1])[len(self._sent) // 2:]
                self._sent = dict(newest)
        last = self._sent.get((call, ip))
        if self._interval and last is not None and 0 <= now - last < self._interval:
            self.suppressed += 1
            return False
        if self._max_per_min and len(self._minute) >= self._max_per_min:
            self.suppressed += 1
            self.braked += 1
            return False
        self._sent[(call, ip)] = now
        self._minute.append(now)
        return True


class MemberRateLimiter:
    """ Token bucket per call: refilled with rate frames/s, holds max(rate, MEMBER_BURST_MIN). rate 0 = off.
        dropped: excess frames per call since the last take_dropped() (for the throttled report).
        Monotonic clock: a wall clock stepping back (NTP) must not drain the buckets. """
    def __init__(self, rate=MEMBER_MAX_PPS, clock=time.monotonic):
        self._rate = clamp_member_pps(rate)
        self._clock = clock
        self._buckets = {}      # call -> [tokens, last time]
        self._dropped = {}      # call -> frames dropped since the last report
        self.dropped_total = 0

    @property
    def rate(self) -> int:
        return self._rate

    @property
    def burst(self) -> int:
        return max(self._rate, MEMBER_BURST_MIN)

    def set_rate(self, rate):
        self._rate = clamp_member_pps(rate)
        self._buckets.clear()

    def allow(self, call: str) -> bool:
        if not self._rate:
            return True
        now = self._clock()
        bucket = self._buckets.get(call)
        if bucket is None:
            if len(self._buckets) >= MEMBER_RATE_MEMORY:
                self._prune(now)
            bucket = self._buckets[call] = [float(self.burst), now]
        else:
            bucket[0] = min(float(self.burst), bucket[0] + max(0.0, now - bucket[1]) * self._rate)
            bucket[1] = now
        if bucket[0] >= 1.0:
            bucket[0] -= 1.0
            return True
        self._dropped[call] = self._dropped.get(call, 0) + 1
        self.dropped_total += 1
        return False

    def take_dropped(self, call: str) -> int:
        return self._dropped.pop(call, 0)

    def _prune(self, now):
        # a full bucket is the same as no entry: drop those first, then the oldest half
        self._buckets = {c: b for c, b in self._buckets.items()
                         if b[0] + max(0.0, now - b[1]) * self._rate < self.burst}
        if len(self._buckets) >= MEMBER_RATE_MEMORY:
            newest = sorted(self._buckets.items(), key=lambda kv: kv[1][1])[len(self._buckets) // 2:]
            self._buckets = dict(newest)
        if len(self._dropped) >= MEMBER_RATE_MEMORY:
            self._dropped.clear()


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
    def __init__(self, source, clock=time.monotonic):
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
    """ (partner calls, partner IPs, own station calls): routing links with an AXIP address (infrastructure, no
        users) and the calls of the own stations. CORE-171 (coordination decision 28.12.): UserDB entries with an
        AXIP address are no partners any more - known is not registered, they get the notice again (dev branch);
        user_db stays as a parameter for the callers """
    def _source():
        calls, ips = set(), set()
        own = set(str(c) for c in (popt_cfg.get_stat_CFGs() or {}).keys())
        for link in (popt_cfg.get_routing_cfg() or {}).get('links', []) or []:
            if link.get('axip_ip'):
                calls.add(str(link.get('call', '')))
                calls.add(str(link.get('call', '')).split('-')[0])
                ips.add(str(link['axip_ip']))
        calls.discard('')
        return calls, ips, own
    return _source
