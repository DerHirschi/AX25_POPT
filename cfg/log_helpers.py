"""
Small helpers for uniform, readable log lines (log guide: AGENTS/wissen/LOG_LEITFADEN.md,
doc/specs/logging.txt). Core module: no GUI, no PoPT imports, Python >= 3.8.

    log_throttled(logger, level, key, msg)   same event at most once per interval, then a summary
    Throttle                                 the counter behind it (own instances for own intervals)
    fmt_hex(data, limit)                     raw bytes as short hex for DEBUG lines
    mask_host(host)                          'host-<hash>' like the routing debug bundle
    safe_text(value, max_len)                text from the network: printable only, limited length
    log_ctx(port_id, port_name, ch, own, peer, service)  uniform context prefix 'Port 1 (DW) CH 3 A>B:'
"""
import hashlib
import logging
import threading
import time

THROTTLE_SEC = 60.0
THROTTLE_KEYS_MAX = 2000


class Throttle:
    """ Counts events per key. allow(key) -> (True, n) when the event may be logged, n = events
    swallowed since the last logged one; (False, 0) while the key is quiet. Thread safe. """

    def __init__(self, interval: float = THROTTLE_SEC, clock=time.monotonic, max_keys: int = THROTTLE_KEYS_MAX):
        self.interval = float(interval)
        self._clock = clock
        self._max_keys = int(max_keys)
        self._last = {}         # key -> [time of the last logged event, swallowed count]
        self._lock = threading.Lock()

    def allow(self, key):
        now = self._clock()
        with self._lock:
            entry = self._last.get(key)
            if entry is not None and now - entry[0] < self.interval:
                entry[1] += 1
                return False, 0
            suppressed = entry[1] if entry is not None else 0
            self._last[key] = [now, 0]
            if len(self._last) > self._max_keys:
                # forget the oldest keys (a burst of different keys must not grow forever)
                for old in sorted(self._last, key=lambda k: self._last[k][0])[:len(self._last) - self._max_keys]:
                    del self._last[old]
            return True, suppressed

    def reset(self, key=None):
        with self._lock:
            if key is None:
                self._last.clear()
            else:
                self._last.pop(key, None)


_THROTTLE = Throttle()


def log_throttled(logger: logging.Logger, level: int, key, msg: str, *args, throttle: Throttle = None, **kwargs):
    """ Logs msg at most once per throttle interval for the same key. The first line comes at
    once; the next one after the interval carries '(+n suppressed in 60 s)'. Returns True if a
    line was written. Not meant for CRITICAL and not for the log book. """
    throttle = throttle or _THROTTLE
    ok, suppressed = throttle.allow(key)
    if not ok:
        return False
    if suppressed:
        msg = f'{msg} (+{suppressed} suppressed in {round(throttle.interval)} s)'
    kwargs.setdefault('stacklevel', 2)          # module:line of the caller, not of this helper
    logger.log(level, msg, *args, **kwargs)
    return True


def fmt_hex(data, limit: int = 64) -> str:
    """ b'\\xc0\\x00..' -> 'c0 00 ..' (at most limit bytes, '…(+n)' for the rest). """
    if data is None:
        return ''
    raw = bytes(data)
    text = raw[:limit].hex(' ')         # separator argument: Python >= 3.8
    if len(raw) > limit:
        text += f' …(+{len(raw) - limit})'
    return text


def mask_host(host) -> str:
    """ Same mask as the routing debug bundle (core/routing/debug_bundle.HostMask). """
    host = str(host or '').strip()
    if not host:
        return ''
    return 'host-' + hashlib.sha1(host.encode('utf-8', 'replace')).hexdigest()[:6]


def safe_text(value, max_len: int = 80) -> str:
    """ Text from the network for log lines: control/escape characters replaced, length limited. """
    text = ''.join(char if char.isprintable() else '?' for char in str(value if value is not None else ''))
    return text if len(text) <= max_len else text[:max_len - 1] + '…'


def fmt_logbook(ch, own, text, uid='', port_id=None) -> str:
    """ One logbook line per event (was two lines, written twice):
        fmt_logbook(3, 'MD1ABC', '*** Connected fm DB0XYZ', 'DB0XYZ:MD1ABC', 1)
        -> 'CH 3 - MD1ABC: *** Connected fm DB0XYZ - DB0XYZ:MD1ABC - Port: 1' """
    line = f"CH {ch} - {own}: {' '.join(str(text or '').split())}"
    if uid:
        line += f' - {uid}'
    if port_id is not None:
        line += f' - Port: {port_id}'
    return line


def log_ctx(port_id=None, port_name: str = '', ch=None, own: str = '', peer: str = '', service: str = '') -> str:
    """ Uniform context prefix, only the parts that are known:
        log_ctx(1, 'DW', 3, 'MD1ABC', 'DB0XYZ') -> 'Port 1 (DW) CH 3 MD1ABC>DB0XYZ:' """
    parts = []
    if port_id is not None and port_id != '':
        parts.append(f'Port {port_id}' + (f' ({port_name})' if port_name else ''))
    if ch is not None and ch != '':
        parts.append(f'CH {ch}')
    if own or peer:
        parts.append(f'{own}>{peer}' if own and peer else str(own or peer))
    if service:
        parts.append(str(service))
    return (' '.join(parts) + ':') if parts else ''
