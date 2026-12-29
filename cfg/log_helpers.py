"""
Small helpers for uniform, readable log lines (log guide: AGENTS/wissen/LOG_LEITFADEN.md,
doc/specs/logging.txt). Core module: no GUI, no PoPT imports, Python >= 3.8.

    log_throttled(logger, level, key, msg)   same event at most once per interval, then a summary
    Throttle                                 the counter behind it (own instances for own intervals)
    fmt_hex(data, limit)                     raw bytes as short hex for DEBUG lines
    mask_host(host)                          'host-<hmac>' with the key of this installation (also the debug bundle)
    safe_text(value, max_len)                text from the network: printable only, limited length
    log_ctx(port_id, port_name, ch, own, peer, service)  uniform context prefix 'Port 1 (DW) CH 3 A>B:'
"""
import hashlib
import hmac
import logging
import os
import secrets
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


# Key of the host mask: random per installation, kept in data/ so a mask stays the same across restarts.
# A SECRET (with it every IPv4 mask can be reversed in minutes): mode 0600, never exported, never committed.
HOST_KEY_FILE = os.path.join('data', 'host_mask.key')


class _HostKey:
    """ the key and its lock, made at the first mask (importing this module holds no lock, CONFIG-86) """
    def __init__(self):
        self.lock = threading.Lock()
        self.key = None


_HOST = {}


def _host() -> _HostKey:
    # dict.setdefault is atomic: every thread gets the same object (one key file load), also at the first call
    return _HOST.get('k') or _HOST.setdefault('k', _HostKey())


def _replace_short_key(path: str) -> bytes:
    """ Empty/short key file (crash while writing, truncated copy): write a new key in its place (0600,
        atomic). Masks change once, a WARNING says so; without this every start would get a new key. """
    key = secrets.token_bytes(32)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'wb') as file:
            file.write(key)
        os.replace(tmp, path)
        logging.getLogger('PoPT').warning('Host mask: key file was empty or too short, new key written '
                                          '(masked hosts change once)')
    except OSError as ex:
        logging.getLogger('PoPT').warning(f'Host mask: key file too short and not writable '
                                          f'({ex.__class__.__name__}), masks change after a restart')
        try:
            os.remove(tmp)
        except OSError:
            pass
    return key


def _load_host_key(path: str) -> bytes:
    """ Key from path; created (0600, exclusive) when missing, replaced when empty or too short.
        Unusable folder: a key for this run only (WARNING). """
    for _attempt in range(2):
        try:
            with open(path, 'rb') as file:
                key = file.read()
            if len(key) >= 16:
                return key
            return _replace_short_key(path)
        except FileNotFoundError:
            pass
        except OSError as ex:
            logging.getLogger('PoPT').warning(f'Host mask: key file not readable ({ex.__class__.__name__}), '
                                              f'masks change after a restart')
            return secrets.token_bytes(32)
        key = secrets.token_bytes(32)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue                            # another process/thread was first (or a short file): read again
        except OSError as ex:
            logging.getLogger('PoPT').warning(f'Host mask: no key file ({ex.__class__.__name__}), '
                                              f'masks change after a restart')
            return key
        with os.fdopen(fd, 'wb') as file:
            file.write(key)
        return key
    return secrets.token_bytes(32)


def set_host_key(key=None, path: str = ''):
    """ Tests and tools: use this key (bytes), or load it from path; None and no path = load again lazily. """
    host = _host()
    with host.lock:
        host.key = bytes(key) if key is not None else (_load_host_key(path) if path else None)


def _get_host_key() -> bytes:
    host = _host()
    key = host.key
    if key is None:
        with host.lock:
            if host.key is None:
                host.key = _load_host_key(HOST_KEY_FILE)
            key = host.key
    return key


PLAIN_HOSTS = ('localhost',)       # KOORDINATION>CORE-244: names of this computer only (host_is_local)


def host_is_local(host) -> bool:
    """ KOORDINATION>CORE-244: a loopback (127.0.0.0/8, ::1, also IPv4-mapped) or wildcard (0.0.0.0, ::) address or
        'localhost' - it names no other computer, so the log line of an own bind address keeps it (which bind
        address is taken matters with two instances on one computer; ax25Error.fmt_bind). A peer's address is
        always masked (mask_host): from loopback it may stand for a tunnel or proxy. Anything else, also a name
        or a broken text: False """
    import ipaddress
    text = str(host or '').strip().lower()
    if text in PLAIN_HOSTS:
        return True
    text = text[1:-1] if text.startswith('[') and text.endswith(']') else text
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return False
    mapped = getattr(addr, 'ipv4_mapped', None)
    addr = mapped or addr
    return addr.is_loopback or addr.is_unspecified


def mask_host(host) -> str:
    """ 'host-' + 6 hex of HMAC-SHA256(installation key, host). Without the key a mask cannot be traced back
        (an unkeyed hash of an IPv4 address can: 2^32 tries). Same name in logs, statistics and the routing
        debug bundle of this installation; masks of two installations do not match on purpose. 6 hex as
        before: the key gives the protection, the log format stays the same. Every host, also loopback (a peer
        from 127.0.0.1 may stand for a tunnel); an own bind address: ax25Error.fmt_bind. """
    host = str(host or '').strip()
    if not host:
        return ''
    return 'host-' + hmac.new(_get_host_key(), host.encode('utf-8', 'replace'), hashlib.sha256).hexdigest()[:6]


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
