"""
Addresses of the mail servers (spec doc/protokolle/bbs_pop3.md 6.11, DEV-Security 273 S2). Tk-free.

Local means 127.0.0.0/8, ::1 and the IPv4-mapped ::ffff:127.x.y.z (a dual-stack bind). Everything that is not
readable as an address is not local.
"""
import ipaddress

from cfg.log_helpers import mask_host

ALL_BINDS = ('0.0.0.0', '::', '')


def norm_ip(ip) -> str:
    """ '::ffff:198.51.100.7' -> '198.51.100.7'; a zone id goes; other text unchanged """
    text = str(ip or '').split('%', 1)[0]
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return text
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return str(addr.ipv4_mapped)
    return str(addr)


def is_local(ip) -> bool:
    try:
        return ipaddress.ip_address(norm_ip(ip)).is_loopback
    except ValueError:
        return False


def is_local_bind(bind) -> bool:
    text = str(bind or '').strip()
    return text == 'localhost' or is_local(text)


def is_all_bind(bind) -> bool:
    return str(bind or '').strip() in ALL_BINDS


def host(ip) -> str:
    """ the address for a log line (log guide rule 7: plain text only in the security system's lines) """
    return mask_host(norm_ip(ip))
