"""
PoPT security: client address behind a reverse proxy (A4, web interface).

    from core.security.proxy import client_ip
    ip = client_ip('web_bbs', peer_ip, headers.get_all('X-Forwarded-For'))

X-Forwarded-For is believed only if the socket peer is a trusted proxy of the service (config
'trusted_proxies', also on the protection list). Every proxy APPENDS the address it saw, so only the
right end of the header is written by our own proxies; everything left of it comes from the client and
can be forged. The client is therefore the rightmost entry that is not one of our proxies. Without a
trusted peer, or with a broken entry on the way, the header is ignored and the peer address counts.
Tk-free, no I/O, cheap enough for every request.
"""
from core.security.bans import hot_ip, norm_ip

MAX_XFF_ENTRIES = 32        # longer headers: only the right end is looked at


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
    if not xff:
        return peer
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
            return last                         # broken entry: nothing left of it can be trusted
        if not sec.is_trusted_proxy(service, ip):
            return ip
        last = ip                               # a chain of our own proxies
    return last
