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
"""
from core.routing.ip.ip_codec import parse_cidr, int2ip

DEFAULT_LIMITS = dict(arp_per_min=1, icmp_per_sec=1, netrom_queue=16, rx_max_info=256, ax25_mtu=256,
                      reasm_timeout=30)
LIMITS_RANGE = dict(arp_per_min=(1, 60), icmp_per_sec=(0, 100), netrom_queue=(0, 1000), rx_max_info=(0, 4096),
                    ax25_mtu=(0, 4096), reasm_timeout=(5, 255))
AX25_MTU_MIN = 68              # RFC 791: every host must take a datagram of 68 bytes unfragmented


def getNew_ip_cfg() -> dict:
    return dict(my_ip='', my_bits=32, routes=[], arp=[],
                kernel=dict(enabled=False, dev='popt0', ip='', bits=32),
                ports={}, no_ip_links=[], limits=dict(DEFAULT_LIMITS))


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
    return result
