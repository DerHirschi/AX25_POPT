"""
Configuration of IP over NET/ROM / AX.25: routing['ip'] (AutoIPR lives in routing['params']).

    my_ip, my_bits         own address and announced subnet (TNN IPA)
    routes                 static routes: dest, bits, iface ('NETROM' | 'KERNEL' | port id),
                           gateway, metric, dynamic  (TNN IPR + …)
    arp                    static ARP entries: ip, iface ('NETROM' | port id), call, digis,
                           mode (0/1 DG/2 VC), publish  (TNN ARP + …)
    kernel                 enabled, dev, ip/bits of the host side (route to the kernel)
    ports                  {port_id: {'ip': bool, 'arp': bool}}  (TNN IPpar[].ipMode; default on)
    no_ip_links            link calls that get no IP options (own and learned) in INP updates
    limits                 arp_per_min, icmp_per_sec, netrom_queue (frames in the L2 TX queue),
                           rx_max_info (longest IP frame taken from AX.25, 0 = no limit; TNN manual
                           (ARP): TNN takes only 256 bytes for FlexNet compatibility),
                           ax25_mtu (longest IP datagram sent in one UI frame; longer ones are fragmented
                           (RFC 791), with DF ICMP 'fragmentation needed'; 0 = no limit, as before),
                           reasm_timeout (seconds a fragment of a datagram to the own address waits for the rest,
                           RFC 791; ipReasmTimeout in IPSTAT)
    servers                PRIO 105 (doc/protokolle/SERVER_NETROM_IP.md): {name: {on, port, ax25}} - PoPT's servers also
                           on the host side of the TUN (kernel.ip), each off by default; names SERVER_NAMES (the
                           remote GUI and the system web are not among them: no switch at all, F1); ax25: also over
                           IP over AX.25 (FILETRANSFER>CORE-5, F5; 'on' alone: NET/ROM; default off for ftp, on for
                           the older servers)
    allowed_nets           senders a server listener over the NET/ROM IP takes ('a.b.c.d/bits'); empty = the own
                           net my_ip/my_bits
"""
import re
from core.routing.ip.ip_codec import parse_cidr, int2ip

DEFAULT_LIMITS = dict(arp_per_min=1, icmp_per_sec=1, netrom_queue=16, rx_max_info=256, ax25_mtu=256,
                      reasm_timeout=30)
LIMITS_RANGE = dict(arp_per_min=(1, 60), icmp_per_sec=(0, 100), netrom_queue=(0, 1000), rx_max_info=(0, 4096),
                    ax25_mtu=(0, 4096), reasm_timeout=(5, 255))
AX25_MTU_MIN = 68              # RFC 791: every host must take a datagram of 68 bytes unfragmented
# PRIO 105: the servers that may listen on the NET/ROM IP (telnet.<port id>: a telnet port of PoPT)
SERVER_NAMES = ('web.bbs', 'pop3', 'nntp', 'smtp', 'ftp')     # ftp: PRIO 145 (doc/protokolle/ftp_ipoax25.md)
SERVER_TELNET = re.compile(r'^telnet\.(\d{1,3})\Z')
ALLOWED_NETS_MAX = 32


# FILETRANSFER>CORE-5 2 (user decision F5): a server also over IP over AX.25 (PID 0xCC on an AX.25 port, not
# NET/ROM) - its own switch 'ax25' beside 'on'. Off by default for these (new) servers; the older ones keep what
# they did (both ways) when the key is missing
AX25_WAY_OFF = frozenset({'ftp'})


def ax25_way(name, entry) -> bool:
    if 'ax25' in entry:
        return entry.get('ax25') is True
    return str(name) not in AX25_WAY_OFF


def ax25_written(name, *entries) -> bool:
    """ the key is kept in the config: set in one of the entries, or a server off by default (an older entry
    without it stays as it was) """
    return str(name) in AX25_WAY_OFF or any(isinstance(e, dict) and 'ax25' in e for e in entries)


def server_name_ok(name) -> bool:
    name = str(name or '')
    m = SERVER_TELNET.match(name)
    return name in SERVER_NAMES or (m is not None and int(m.group(1)) <= 255)


def getNew_ip_cfg() -> dict:
    return dict(my_ip='', my_bits=32, routes=[], arp=[],
                kernel=dict(enabled=False, dev='popt0', ip='', bits=32),
                ports={}, no_ip_links=[], limits=dict(DEFAULT_LIMITS), servers={}, allowed_nets=[])


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def norm_iface(value):
    text = str(value).strip().upper()
    if text in ('NETROM', 'NET/ROM', ''):
        return 'NETROM'
    if text in ('KERNEL', 'K'):
        return 'KERNEL'
    return _int(value, 0)


def _norm_ip(text, allow_empty=True) -> str:
    text = str(text or '').strip()
    if not text:
        return ''
    try:
        address, _bits = parse_cidr(text)
    except ValueError:
        return ''
    return int2ip(address)


def _norm_call(value) -> str:
    call = str(value or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def normalize_ip_cfg(cfg) -> dict:
    result = getNew_ip_cfg()
    if not isinstance(cfg, dict):
        return result
    result['my_ip'] = _norm_ip(cfg.get('my_ip', ''))
    result['my_bits'] = max(1, min(32, _int(cfg.get('my_bits', 32), 32))) if result['my_ip'] else 0
    for entry in list(cfg.get('routes', []) or []):
        if not isinstance(entry, dict):
            continue
        dest = _norm_ip(entry.get('dest', ''))
        if not dest and str(entry.get('dest', '')).strip() not in ('0.0.0.0',):
            continue
        result['routes'].append(dict(
            dest=dest or '0.0.0.0', bits=max(0, min(32, _int(entry.get('bits', 32), 32))),
            iface=norm_iface(entry.get('iface', 'NETROM')), gateway=_norm_ip(entry.get('gateway', '')),
            metric=max(0, _int(entry.get('metric', 0))), dynamic=bool(entry.get('dynamic', False))))
    for entry in list(cfg.get('arp', []) or []):
        if not isinstance(entry, dict):
            continue
        address, call = _norm_ip(entry.get('ip', '')), _norm_call(entry.get('call', ''))
        if not address or not call:
            continue
        result['arp'].append(dict(
            ip=address, iface=norm_iface(entry.get('iface', 'NETROM')), call=call,
            digis=[_norm_call(d) for d in list(entry.get('digis', []) or []) if _norm_call(d)][:2],
            mode=max(0, min(2, _int(entry.get('mode', 0)))), publish=bool(entry.get('publish', False))))
    kernel = cfg.get('kernel', {}) if isinstance(cfg.get('kernel'), dict) else {}
    dev = str(kernel.get('dev', 'popt0') or 'popt0').strip()[:15]
    result['kernel'] = dict(enabled=bool(kernel.get('enabled', False)), dev=dev,
                            ip=_norm_ip(kernel.get('ip', '')),
                            bits=max(1, min(32, _int(kernel.get('bits', 32), 32))))
    ports = cfg.get('ports', {}) if isinstance(cfg.get('ports'), dict) else {}
    for port_id, mode in ports.items():
        if isinstance(mode, dict):
            result['ports'][_int(port_id)] = dict(ip=bool(mode.get('ip', True)), arp=bool(mode.get('arp', True)))
    result['no_ip_links'] = sorted({_norm_call(c) for c in list(cfg.get('no_ip_links', []) or []) if _norm_call(c)})
    limits = cfg.get('limits', {}) if isinstance(cfg.get('limits'), dict) else {}
    for key, default in DEFAULT_LIMITS.items():
        low, high = LIMITS_RANGE[key]
        result['limits'][key] = max(low, min(high, _int(limits.get(key, default), default)))
    servers = cfg.get('servers', {}) if isinstance(cfg.get('servers'), dict) else {}
    for name, entry in servers.items():
        if not server_name_ok(name) or not isinstance(entry, dict):
            continue        # an unknown name (web.gui, web.sys ...) is dropped: never a switch for it
        result['servers'][str(name)] = dict(on=entry.get('on') is True,
                                            port=max(0, min(65535, _int(entry.get('port', 0)))))
        if ax25_written(name, entry):
            result['servers'][str(name)]['ax25'] = ax25_way(name, entry)
    nets = []
    for text in list(cfg.get('allowed_nets', []) or [])[:ALLOWED_NETS_MAX]:
        net = norm_net(text)
        if net and net not in nets:
            nets.append(net)
    result['allowed_nets'] = nets
    return result


def norm_net(text) -> str:
    """ 'a.b.c.d/bits' (the host part cleared) or '' """
    import ipaddress
    try:
        return str(ipaddress.IPv4Network(str(text or '').strip(), strict=False))
    except ValueError:
        return ''
