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
from fnc import pub_addr

KEY = 'axip_reported'
ATT = 'AXIP_reported'
MAX_LEN = pub_addr.MAX_LEN


def check(value):
    """ 'host:port' (host lower case) or None - the shared positive list fnc/pub_addr (SECURITY>KOORDINATION-716
    MUSS 1: one rule with the public addresses of the station map MAP, P159); here port required, no IPv6 (v1) """
    return pub_addr.check(value, need_port=True, ipv6=False, max_len=MAX_LEN)


def takes(record_call: str, sender: str, origin: str, hops: int) -> bool:
    """ receiver (binding): A only in the sender's own record, recorded by the sender, first hop """
    base = str(sender or '').upper().split('-', 1)[0]
    if not base or str(record_call or '').upper().split('-', 1)[0] != base:
        return False
    if origin and str(origin).upper().split('-', 1)[0] != base:
        return False
    return int(hops or 0) == 0
