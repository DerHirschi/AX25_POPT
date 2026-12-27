"""
N199 (remote GUI without TLS in the home network, SECURITY>KOORDINATION-594 SOLL B): is a source address a private
one? A listener that runs without TLS outside loopback takes connections only from such addresses, checked on the
TCP address right after accept, before a byte of the request is read.

    is_private_source(ip) -> bool

Private: config.PRIVATE_NETS - 127/8, 10/8, 172.16/12, 192.168/16, 169.254/16, ::1, fc00::/7, fe80::/10.
Not private: 100.64/10 (carrier-grade NAT: other customers of the same provider), everything public, the
unspecified addresses (0.0.0.0, ::), multicast and broadcast. An IPv4-mapped IPv6 address (::ffff:10.0.0.5, as a
dual-stack socket reports it) is checked as its IPv4 address. A zone id ('fe80::1%eth0') is only taken on a
link-local address. Only exact text: no blanks or line ends around it, IPv4 only in its canonical dotted
form. Fail closed: anything that is no readable address - None, bytes, a tuple, a name, '' - is not
private. Never raises. Standard library only (Python >= 3.8).
"""
import ipaddress

from core.security.config import PRIVATE_NETS

_NETS = tuple(ipaddress.ip_network(net) for net in PRIVATE_NETS)


def _address(ip):
    """ the ipaddress object of ip (IPv4-mapped unpacked), None if it is no address """
    if not isinstance(ip, str):
        return None
    text = ip                   # no strip: a socket address has no blanks, '10.0.0.5\n' is no address
    if text.startswith('[') and text.endswith(']'):
        text = text[1:-1]
    scoped = '%' in text
    if scoped:
        text = text.split('%', 1)[0]
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return None
    if addr.version == 4 and str(addr) != text:
        return None             # only the canonical dotted form: no leading zeros (older 3.8 took '010.0.0.5')
    mapped = getattr(addr, 'ipv4_mapped', None)
    if mapped is not None:
        if scoped:
            return None
        addr = mapped
    if scoped and not (addr.version == 6 and addr.is_link_local):
        return None
    return addr


def is_private_source(ip) -> bool:
    """ True only for an address inside PRIVATE_NETS; False for anything else, also on any error """
    try:
        addr = _address(ip)
        if addr is None or addr.is_unspecified or addr.is_multicast:
            return False
        if addr.version == 4 and str(addr) == '255.255.255.255':
            return False
        return any(addr.version == net.version and addr in net for net in _NETS)
    except Exception:       # noqa: BLE001 - fail closed: a check that breaks lets nobody in
        return False
