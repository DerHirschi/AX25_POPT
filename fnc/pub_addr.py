"""
A public address that a sysop types in to be shown to others - one positive list for every such field
(SECURITY>KOORDINATION-716 MUSS 1, KOORDINATION>WEB-50): the AXIP address of the user DB sync (UserDB/sync/axip_pub,
PRIO 122 S2, field A) and the public address of an access in the station map MAP (P159, cli/cli_map_data).

    check(value, need_port=True, ipv6=False, max_len=MAX_LEN) -> normalized 'host[:port]' or None

Taken (everything else, and every error, is None):
  * printable ASCII only, at most max_len characters (blanks around are cut), no '%' (IPv6 zone index)
  * host = an IP literal that is_global and not multicast; IPv4 not in 100.64/10 (CGNAT) and only as a strict
    dotted quad; IPv6 only with ipv6=True, '[v6]' or (without port) bare; an IPv4-mapped IPv6 address is checked
    as its IPv4 address. Private, loopback, link-local, reserved and the documentation ranges are not global.
  * or host = a host name with a TLD (labels of 1-63 letters, digits, '-', not at the ends; at most 253)
  * a host of digits and dots only must be a strict dotted quad (no 3232235777, no 0300.0250.1.1)
  * port 1-65535 in ASCII digits, required with need_port
Host names are never resolved: what a name points to is the sysop's own choice.
Tk-free, standard library only, Python 3.8.
"""
import ipaddress
import re

MAX_LEN = 80
_CGNAT = ipaddress.IPv4Network('100.64.0.0/10')
_LABEL = r'(?!-)[A-Za-z0-9-]{1,63}(?<!-)'
_HOST_RE = re.compile(r'{0}(\.{0})*\.[A-Za-z]{{2,24}}'.format(_LABEL))


def _port_ok(port: str) -> bool:
    return 0 < len(port) <= 5 and all('0' <= c <= '9' for c in port) and 1 <= int(port) <= 65535


def _ip_text(host: str, ipv6: bool):
    """ normalized text of a public IP literal, '' if host is no IP literal, None if it is a refused one """
    if ':' in host:
        if not ipv6:
            return None
        try:
            ip = ipaddress.IPv6Address(host)
        except ValueError:
            return None
        mapped = ip.ipv4_mapped
        if mapped is None:
            return '[{}]'.format(ip) if ip.is_global and not ip.is_multicast else None
        return _v4_text(mapped)
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        return None if host.replace('.', '').isdigit() else ''   # a broken dotted number is no host name
    if str(ip) != host:
        return None                                     # older Python 3.8 still took '010.0.0.5'
    return _v4_text(ip)


def _v4_text(ip):
    if not ip.is_global or ip.is_multicast or ip in _CGNAT:
        return None
    return str(ip)


def check(value, need_port: bool = True, ipv6: bool = False, max_len: int = MAX_LEN):
    """ 'host[:port]' normalized (host name lower case, IPv6 in brackets) or None """
    try:
        if not isinstance(value, str):
            return None
        text = value.strip()
        if not text or len(text) > max_len or any(not (' ' < c <= '~') for c in text):
            return None
        if '%' in text:         # an IPv6 zone index (Python >= 3.9 takes 'fe80::1%eth0'): a local interface name
            return None         # (SECURITY>WEB-90 KANN)
        port = None
        if text.startswith('['):
            host, sep, rest = text[1:].partition(']')
            if not sep or not ipv6 or ':' not in host:
                return None
            if rest:
                if not rest.startswith(':'):
                    return None
                port = rest[1:]
        elif text.count(':') == 1:
            host, port = text.split(':', 1)
        elif ':' in text:
            if need_port:
                return None                             # a bare IPv6 literal has no port
            host = text
        else:
            host = text
        if port is not None and not _port_ok(port):
            return None
        if need_port and port is None:
            return None
        ip_text = _ip_text(host, ipv6)
        if ip_text is None:
            return None
        if not ip_text:
            if len(host) > 253 or not _HOST_RE.fullmatch(host):
                return None
            ip_text = host.lower()
        return ip_text if port is None else '{}:{}'.format(ip_text, int(port))
    except Exception:       # noqa: BLE001 - fail closed: every error is a refused address
        return None
