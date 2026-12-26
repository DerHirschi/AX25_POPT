"""
PoPT security: client address behind a reverse proxy (A4, web interface).

    from core.security.proxy import client_ip
    ip = client_ip('web_bbs', peer_ip, headers.get_all('X-Forwarded-For'))

X-Forwarded-For is believed only if the socket peer is a trusted proxy of the service (config
'trusted_proxies', also on the protection list). Every proxy APPENDS the address it saw, so only the
right end of the header is written by our own proxies; everything left of it comes from the client and
can be forged. The client is therefore the rightmost entry that is not one of our proxies. Without a
trusted peer the header is ignored and the peer address counts.

The proxy MUST APPEND the address it saw (nginx: $proxy_add_x_forwarded_for; Apache mod_proxy and
HAProxy 'option forwardfor' do it). A proxy that passes the header of the client unchanged lets the
client choose its address; one that writes garbage makes every client the proxy - and the proxy is on
the protection list, nobody can be banned (review R18 S3). A broken entry is therefore logged
(at most every LOG_EVERY seconds per service); the last trusted address counts.
Tk-free, no I/O, cheap enough for every request.
"""
import time

from cfg.logger_config import logger
from core.security.bans import hot_ip, norm_ip
from core.security.rules import NO_PROXY_SERVICES

MAX_XFF_ENTRIES = 32        # longer headers: only the right end is looked at
LOG_EVERY = 600             # seconds between two warnings about broken headers of one service
_last_warn = {}             # service -> time of the last warning


def _warn_broken(service: str, entry: str):
    now = time.monotonic()
    if now - _last_warn.get(service, -LOG_EVERY) < LOG_EVERY:
        return
    _last_warn[service] = now
    logger.warning(f'Security: {service}: X-Forwarded-For from the trusted proxy has a broken entry '
                   f'({entry.strip()[:40]!r}); the request counts for the proxy, which is never banned. '
                   f'The proxy must append the client address (nginx: $proxy_add_x_forwarded_for)')


def _entry_ip(text: str) -> str:
    """ One X-Forwarded-For entry -> canonical IP or '' ('203.0.113.5', '203.0.113.5:4711', '[2001:db8::1]:80'). """
    text = text.strip().strip('"')
    if text.startswith('['):
        text = text[1:].split(']', 1)[0]
    elif text.count(':') == 1:                 # IPv4 with port
        text = text.split(':', 1)[0]
    return norm_ip(text)


def client_ip(service: str, peer_ip, xff=None, sec=None) -> str:
    """ Address of the client for allow()/count()/report(). xff: header value, or a list of values when
        the header came more than once (they are joined in order). sec: security API (default: running). """
    peer = hot_ip(str(peer_ip or '').strip())
    if not xff or service in NO_PROXY_SERVICES:
        return peer             # remote GUI: never behind a proxy, the header is never read (fern_gui 2)
    if sec is None:
        from core.security import get_security
        sec = get_security()
    if not sec.is_trusted_proxy(service, peer):
        return peer
    text = ','.join(str(v) for v in xff) if isinstance(xff, (list, tuple)) else str(xff)
    parts = [p for p in text.split(',') if p.strip()][-MAX_XFF_ENTRIES:]
    last = peer
    for part in reversed(parts):
        ip = _entry_ip(part)
        if not ip:
            _warn_broken(service, part)
            return last                         # broken entry: nothing left of it can be trusted
        if not sec.is_trusted_proxy(service, ip):
            return ip
        last = ip                               # a chain of our own proxies
    return last
