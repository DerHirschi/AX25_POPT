"""
PRIO 122 S2 (doc/protokolle/bbs_netx.md 2.5, field A, N7): the AXIP address of a station, published only by the
station itself (opt-in of its sysop) and only in its own record.

    check(value)     'host:port' as stored and sent, or None: a host name, or a public unicast IPv4 address (no
                     private, loopback, link-local, CGNAT 100.64/10, multicast, reserved, documentation ranges are
                     refused too: an example address never goes out); no IPv6 literal in v1; port 1-65535
    KEY              the user DB key (userdb_meta.FIELDS): its name falls under core/ui_port/leaks.ADDR_KEY, so the
                     facade blackens it below admin

A received A is display only: never passed on (not in offers, not in UDB GET), never used for a connect (AXIP
stays the partner configuration, bbs_fwdneg.md 2.1). Tk-free, standard library only.
"""
import ipaddress
import re

KEY = 'axip_reported'
ATT = 'AXIP_reported'
MAX_LEN = 80
_LABEL = r'(?!-)[A-Za-z0-9-]{1,63}(?<!-)'
_HOST_RE = re.compile(rf'{_LABEL}(\.{_LABEL})*\.[A-Za-z]{{2,24}}')


def check(value):
    """ 'host:port' (host lower case) or None """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > MAX_LEN or text.count(':') != 1:
        return None                                     # IPv6 literals have more than one colon: refused in v1
    host, port = text.rsplit(':', 1)
    if not port.isdigit() or len(port) > 5 or not 1 <= int(port) <= 65535:
        return None
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not ip.is_global or ip.is_multicast or ip in ipaddress.IPv4Network('100.64.0.0/10'):
            return None
        return f'{ip}:{int(port)}'
    if host.replace('.', '').isdigit():
        return None                                     # a broken dotted number is no host name
    if not _HOST_RE.fullmatch(host) or len(host) > 253:
        return None
    return f'{host.lower()}:{int(port)}'


def takes(record_call: str, sender: str, origin: str, hops: int) -> bool:
    """ receiver (binding): A only in the sender's own record, recorded by the sender, first hop """
    base = str(sender or '').upper().split('-', 1)[0]
    if not base or str(record_call or '').upper().split('-', 1)[0] != base:
        return False
    if origin and str(origin).upper().split('-', 1)[0] != base:
        return False
    return int(hops or 0) == 0
