# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
IP router (TNN manual: (IPR)oute, IP-Router 2.; RFC 791/792/1812; netrom_popt_deviations.md 3.6).

Runs in the routing worker thread (or another thread holding engine.db.lock).
Interfaces: 'LOCAL' (own datagrams, ip_send()), NETROM, KERNEL, AX.25 port id.
"""
from core.routing.ip import ip_codec as c
from core.routing.ip.ip_tables import KERNEL

LOCAL = 'LOCAL'


class IpRouter:
    def __init__(self, service):
        self.svc = service
        self._ident = 0

    # ------------------------------------------------------------------ input
    def input(self, datagram: bytes, iface, from_call: str = ''):
        svc = self.svc
        if iface not in (LOCAL, KERNEL) and not svc.forwarding_allowed(iface):
            svc.drop('ip_disabled_on_port', f'from {from_call or iface}')
            return
        if iface != LOCAL:
            svc.count('ipInReceives')
        try:
            header, payload = c.parse_ip(datagram)
        except c.IpError as ex:
            svc.count(ex.reason)
            svc.drop(ex.reason, f'from {from_call or iface} len={len(datagram)}')
            return
        strict, error = c.process_options(header, svc.my_ip)
        if error:
            self.icmp_output(header, payload, c.ICMP_PARAM_PROB, 0)
            svc.drop('ipInHdrErrors', 'option record route full')
            return

        if svc.my_ip and header.dst == svc.my_ip:
            self._local(header, payload)
            return

        if iface != LOCAL:
            svc.count('ipForwDatagrams')
        header.ttl -= 1
        if header.ttl <= 0:
            self.icmp_output(header, payload, c.ICMP_TIME_EXCEED, 0)
            svc.count('ipInHdrErrors')
            svc.drop('ttl_exceeded', c.describe(c.build_ip(header, payload)))
            return

        route = svc.routes.lookup(header.dst)
        if route is None:
            self.icmp_output(header, payload, c.ICMP_DEST_UNREACH, c.ICMP_HOST_UNREACH)
            svc.count('ipOutNoRoutes')
            svc.drop('no_route', f'{c.int2ip(header.src)} > {c.int2ip(header.dst)}')
            return
        gateway = route.gateway or header.dst
        if strict and gateway != header.dst:
            self.icmp_output(header, payload, c.ICMP_DEST_UNREACH, c.ICMP_ROUTE_FAIL)
            svc.count('ipOutNoRoutes')
            svc.drop('strict_route', c.int2ip(header.dst))
            return
        if route.iface == KERNEL and iface == KERNEL:
            # never back into the kernel (loop between host and PoPT)
            svc.count('ipOutDiscards')
            svc.drop('kernel_loop', c.int2ip(header.dst))
            return
        if route.iface == KERNEL and iface != LOCAL and svc.kernel_host_only():
            reason = self._kernel_refused(header, payload, iface)
            if reason:
                self.icmp_output(header, payload, c.ICMP_DEST_UNREACH, c.ICMP_ADMIN_PROHIB)
                svc.count('ipOutDiscards')
                svc.drop(reason, f'{c.int2ip(header.src)} > {c.int2ip(header.dst)}')
                return

        mtu = svc.mtu(route.iface)
        if c.IPLEN + len(header.options) + len(payload) <= mtu:
            svc.send(route.iface, gateway, c.build_ip(header, payload), header.tos)
            return
        if route.iface != KERNEL:
            # NET/ROM and AX.25 ports (IP-RX1): fragment to the MTU (RFC 791), with DF tell the sender
            if header.df:
                self.icmp_output(header, payload, c.ICMP_DEST_UNREACH, c.ICMP_FRAG_NEEDED,
                                 rest=bytes([0, 0, (mtu >> 8) & 0xFF, mtu & 0xFF]))
                svc.count('ipFragFails')
                svc.drop('frag_needed_df', c.int2ip(header.dst))
                return
            try:
                parts = c.fragment(header, payload, mtu)
            except c.IpError:
                svc.count('ipFragFails')
                return
            for part in parts:
                svc.send(route.iface, gateway, part, header.tos)
            svc.count('ipFragCreates', len(parts))
        else:
            # kernel: the host has its own MTU (TUN)
            svc.send(route.iface, gateway, c.build_ip(header, payload), header.tos)
        svc.count('ipFragOKs')

    def _kernel_refused(self, header, payload, iface=None) -> str:
        """ PRIO 105 (doc/protokolle/SERVER_NETROM_IP.md §4), a server switched on for the NET/ROM IP: from NET/ROM
        and AX.25 the kernel takes only kernel.ip (never the LAN behind the host), there only ICMP and TCP to the
        port of a switched-on server - a server of the host bound to all addresses stays shut (BBS>CORE-19 a).
        A later fragment has no TCP header: refused (radio TCP uses MSS 196, no fragments). '' = passes.
        FILETRANSFER>CORE-5: iface - over IP over AX.25 only the servers with their switch 'ax25' (F5); a client
        port of PoPT (ip_servers.client_port) only from its one remote end, on either way. GCV-116: an accepted data
        connection (ip_servers.data_conn_open) from its remote end, no new SYN """
        svc = self.svc
        if header.dst != svc.kernel_ip:
            return 'kernel_not_host'
        if header.protocol == c.ICMP_PTCL:
            return ''
        if header.protocol != c.TCP_PTCL:
            return 'kernel_not_tcp'
        if header.offset or len(payload) < 4:
            return 'kernel_fragment'
        port = (payload[2] << 8) | payload[3]
        if port in svc.kernel_server_ports(iface):
            return ''
        from core.routing.ip import ip_servers
        if ip_servers.client_port_ok(port, header.src, (payload[0] << 8) | payload[1]):
            return ''
        if len(payload) >= 14 and ip_servers.data_conn_ok(port, header.src, (payload[0] << 8) | payload[1],
                                                           payload[13]):
            return ''                       # GCV-116: a running data connection (its listener is shut)
        if isinstance(iface, int) and port in svc.kernel_server_ports():
            return 'kernel_way_off'         # a server on for NET/ROM, not for IP over AX.25
        return 'kernel_port_shut'
        return ''

    # ------------------------------------------------------------------ local delivery
    def _local(self, header: c.IpHeader, payload: bytes):
        svc = self.svc
        if header.is_fragment:
            # IP-RX2: fragments never reach the protocol switch on their own (RFC 791, RFC 1122 3.2.2)
            whole = svc.reasm.add(header, payload)
            if whole is None:
                return
            header, payload = whole
        if header.protocol == c.ICMP_PTCL:
            svc.count('ipInDelivers')
            self.icmp_input(header, payload)
            return
        self.icmp_output(header, payload, c.ICMP_DEST_UNREACH, c.ICMP_PROT_UNREACH)
        svc.count('ipInUnknownProtos')
        svc.drop('unknown_protocol', f'proto {header.protocol} from {c.int2ip(header.src)}')

    def icmp_input(self, header: c.IpHeader, payload: bytes):
        try:
            icmp = c.parse_icmp(payload)
        except c.IpError:
            self.svc.drop('icmp_checksum', c.int2ip(header.src))
            return
        if icmp['type'] == c.ICMP_ECHO:
            reply = c.build_echo(c.ICMP_ECHO_REPLY, icmp['ident'], icmp['seq'], icmp['data'])
            self.send(header.dst, header.src, c.ICMP_PTCL, reply, tos=header.tos)
        elif icmp['type'] == c.ICMP_ECHO_REPLY:
            self.svc.ping.reply(header, icmp)
        else:
            self.svc.ping.icmp_error(header, icmp)

    def icmp_output(self, header: c.IpHeader, payload: bytes, icmp_type: int, code: int, rest: bytes = b''):
        """icmp_output(): never about ICMP errors; needs our own IP; rate limited."""
        svc = self.svc
        if not svc.my_ip or header.src in (0, svc.my_ip):
            return
        if not svc.allow_icmp_error():
            svc.count('icmp_rate_limited')
            return
        body = c.icmp_error_body(header, payload, icmp_type, code, rest)
        if body is None:
            return
        self.send(svc.my_ip, header.src, c.ICMP_PTCL, body)

    # ------------------------------------------------------------------ ip_send()
    def send(self, src: int, dst: int, protocol: int, payload: bytes, tos: int = 0, ttl: int = 0,
             df: bool = False) -> bool:
        """ip_send(): build our own datagram and route it like a received one (as TNN, the
        TTL is decremented once on the way out)."""
        self.svc.count('ipOutRequests')
        self._ident = (self._ident + 1) & 0xFFFF
        header = c.IpHeader(tos=tos, ident=self._ident, df=df, ttl=ttl or c.DEFAULT_TTL,
                            protocol=protocol, src=src, dst=dst)
        self.input(c.build_ip(header, payload), LOCAL)
        return True
