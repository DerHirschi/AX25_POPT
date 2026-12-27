# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
Text views of the IP tables in TheNetNode-CB format (IPR, ARP, IPA, KERNELIF STATUS, 'STAT I';
layout as TNN shows it on the console).
Call with engine.db.lock held.
"""
from __future__ import annotations
from core.routing import cli_view
from core.routing.ip.ip_codec import int2ip
from core.routing.ip.ip_service import MIB_NAMES
from core.routing.ip.ip_tables import NETROM, KERNEL


def iface_name(iface, port_name) -> str:
    if iface == NETROM:
        return 'NET/ROM'
    if iface == KERNEL:
        return 'KERNEL'
    return port_name(iface)


def show_routes(engine, port_name, sysop_syntax: bool, only=None) -> str:
    """ccpipr(): only = (dest, bits) shows the one entry."""
    ip = engine.ip
    line = cli_view.Line()
    if sysop_syntax:
        line.put('IPROUTE DestIP/HostBts [+/-] [Port/NETROM] GateIP Metric\r')
    line.put(f'IP-Routes of {cli_view.node_id(engine)}')
    line.put('\rDestination------Len--Flags-Interface--Gateway----------Metric----\r')
    for route in ip.routes.entries():
        if only is not None and (route.dest, route.bits) != only:
            continue
        line.set_mark()
        line.put(int2ip(route.dest))
        line.spa(17)
        line.put(str(route.bits))
        line.spa(22)
        line.put('D' if route.dynamic else ' ')
        line.spa(28)
        line.put(iface_name(route.iface, port_name))
        line.spa(39)
        if route.gateway:
            line.put(int2ip(route.gateway))
        line.spa(58)
        if route.metric:
            line.put(str(route.metric))
        line.put('\r')
    return line.text()


def show_arp(engine, port_name, sysop_syntax: bool, only: int = 0) -> str:
    """ccparp()"""
    ip = engine.ip
    line = cli_view.Line()
    if sysop_syntax:
        line.put('ARP DestIP + [Publ.] PORT [DG/VC] CALL [DIGI1[DIGI2]]\rARP DestIP - PORT\r')
    line.put(f'ARP-Table of {cli_view.node_id(engine)}')
    line.put('\rDestination      P Interface  Callsign  Digi                    Mode Timer\r')
    for entry in ip.arp.entries():
        if only and entry.dest != only:
            continue
        line.set_mark()
        line.put(int2ip(entry.dest))
        line.spa(17)
        line.put('P ' if entry.publish else '  ')
        line.put(iface_name(entry.iface, port_name))
        line.spa(30)
        line.put(cli_view.putid(entry.call))
        line.spa(39)
        line.put(' '.join(cli_view.putid(d) for d in entry.digis))
        line.spa(64)
        line.put(('', 'DG', 'VC')[entry.mode] if 0 <= entry.mode <= 2 else '')
        if entry.timer:
            line.spa(70)
            line.put(str(entry.timer))
        line.put('\r')
    return line.text()


def show_my_ip(engine, notified: list | None = None) -> str:
    """ccpipa(). TNN prints '/bits' after the notify list (output bug); here it stays
    with the address."""
    ip = engine.ip
    text = f'My IP address: {int2ip(ip.my_ip)}/{ip.my_bits}\r'
    if notified:
        text += f'Notifying INP-neighbours about changes. ({" ".join(notified)})\r'
    return text


def show_kernel_status(engine) -> str:
    ip = engine.ip
    kcfg = ip.cfg['kernel']
    kernel = ip.kernel.snapshot() if ip.kernel is not None else None
    lines = ['Kernel-Interface status:']
    if kernel is None:
        from core.routing.ip.ip_kernel import interface_state
        state = interface_state(kcfg['dev'])
        lines.append('Kernel feature available : '
                     + (f"yes, TUN device {kcfg['dev']}" if state['exists']
                        else f"NO, TUN device {kcfg['dev']} missing (setup by root, see KERNELIF HELP)"))
        lines.append('Kernel-Interface active  : no')
    else:
        lines.append(f"Kernel feature available : {'yes, TUN device ' + kernel['dev'] if kernel['exists'] else 'NO'}")
        note = kernel['error']
        if kernel['active'] and kernel['operstate'] == 'down':
            note = f"{kernel['dev']} is DOWN, needs root: ip addr add <host-ip>/<bits> dev {kernel['dev']}; " \
                   f"ip link set {kernel['dev']} mtu 236 up"
        lines.append(f"Kernel-Interface active  : {'yes' if kernel['active'] else 'no'}"
                     + (f" ({note})" if note else ''))
    lines.append('IP-Adress of Kernel is   : '
                 + (f"{kcfg['ip']}/{kcfg['bits']}" if kcfg['ip'] else 'not defined'))
    lines.append(f"Bytes sent via Kernel    : {kernel['bytes_tx'] if kernel else 0}")
    lines.append(f"Bytes rcvd via Kernel    : {kernel['bytes_rx'] if kernel else 0}")
    lines += _server_lines(ip.cfg)
    return '\r'.join(lines) + '\r'


def _server_lines(cfg) -> list:
    """ PRIO 105: the servers switched on for the NET/ROM IP and their second listener """
    servers = sorted(name for name, entry in (cfg.get('servers') or {}).items() if entry.get('on'))
    if not servers:
        return []
    from core.routing.ip import ip_servers
    listening = {li['name']: li for li in ip_servers.state().get('listeners', [])}
    out = ['Servers on the NET/ROM IP (host side only):']
    for name in servers:
        li = listening.get(name)
        port = cfg['servers'][name]['port']
        if li is None:
            out.append(f'  {name:<10} port {port:<5} not started (server off or restart needed)')
        else:
            out.append(f"  {name:<10} port {port:<5} {li['state']}" + (f" ({li['reason']})" if li['reason'] else ''))
    return out


def show_ip_stat(engine) -> str:
    """STAT I: 3 counters per line, columns 26*j and 26*j+19."""
    mib = engine.ip.mib
    line = cli_view.Line()
    line.put('IP-Gateway-Statistics:\r\r')
    names = list(MIB_NAMES)
    for start in range(0, len(names), 3):
        line.set_mark()
        for j, name in enumerate(names[start:start + 3]):
            line.spa(26 * j)
            line.put(f'{name}:')
            line.spa(26 * j + 19)
            line.put(str(mib.get(name, 0)))
        line.put('\r')
    return line.text()


def show_ip_details(engine, num: int = 10) -> str:
    """PoPT extension (IPSTAT *): PoPT counters, INP announcements, last drops."""
    import time
    ip = engine.ip
    out = ['', 'PoPT IP counters:']
    counters = sorted(ip.counters.items())
    out += [f'  {k:<22s} {v}' for k, v in counters] or ['  -']
    out += ['', 'INP IP announcements (AutoIPR ' + str(ip.autoipr()) + '):']
    announcements = ip.inp.snapshot()
    for item in announcements:
        out.append(f"  {item['call']:<10s} {item['ip']:<19s} {item['reason'] or 'used'}")
    if not announcements:
        out.append('  -')
    out += ['', f'Last {num} drops:']
    drops = list(ip.drops)[-num:]
    for stamp, reason, text in drops:
        out.append(f"  {time.strftime('%H:%M:%S', time.localtime(stamp))} {reason:<20s} {text}")
    if not drops:
        out.append('  -')
    return '\r'.join(out) + '\r'
