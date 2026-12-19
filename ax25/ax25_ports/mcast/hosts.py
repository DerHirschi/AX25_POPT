""" Small host name cache for the MCast server (no Tk).

Member addresses may be host names (DN). Comparing a received IP with a stored host name needs the resolved IP;
resolving per frame would block the port thread, so results are cached (also failures, shorter).
"""
import threading
import time

from fnc.socket_fnc import check_ip_add_format

HOST_TTL = 300          # s, successful lookups
HOST_NEG_TTL = 60       # s, failed lookups
HOST_MAX = 512          # entries


class HostCache:
    def __init__(self, resolver, ttl=HOST_TTL, neg_ttl=HOST_NEG_TTL, max_entries=HOST_MAX):
        self._resolver = resolver
        self._ttl = ttl
        self._neg_ttl = neg_ttl
        self._max = max_entries
        self._cache = {}            # host: (ip, valid_until)
        self._lock = threading.Lock()
        self.lookups = 0

    def resolve(self, host: str) -> str:
        """ IP for host ('' if unknown). IP literals are returned as they are, without lookup. """
        host = str(host or '')
        if not host or check_ip_add_format(host):
            return host
        now = time.time()
        with self._lock:
            entry = self._cache.get(host)
            if entry and entry[1] > now:
                return entry[0]
        # lookup outside of the cache lock (may block)
        self.lookups += 1
        try:
            ip = str(self._resolver(host) or '')
        except Exception:
            ip = ''
        with self._lock:
            if len(self._cache) >= self._max and host not in self._cache:
                self._cache.clear()
            self._cache[host] = (ip, now + (self._ttl if ip else self._neg_ttl))
        return ip

    def peek(self, host: str):
        """ Cached IP without lookup: IP, '' (lookup failed) or None (not looked up yet / expired) """
        host = str(host or '')
        if not host or check_ip_add_format(host):
            return host
        with self._lock:
            entry = self._cache.get(host)
        if entry and entry[1] > time.time():
            return entry[0]
        return None

    def same_address(self, stored: tuple, heard: tuple) -> bool:
        """ Is the stored member address (host name or IP, port) the address a frame was heard from? """
        if not stored or not heard:
            return False
        if tuple(stored) == tuple(heard):
            return True
        if len(stored) < 2 or len(heard) < 2 or stored[1] != heard[1]:
            return False
        if check_ip_add_format(str(stored[0])):
            return False
        ip = self.resolve(stored[0])
        return bool(ip) and ip == heard[0]

    def clear(self):
        with self._lock:
            self._cache.clear()
