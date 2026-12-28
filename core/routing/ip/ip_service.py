"""
IpService – IP over NET/ROM and AX.25 inside the routing engine (TheNetNode-CB IPROUTE).

Owner: the routing worker thread; everything here runs with engine.db.lock held (worker,
or CLI/GUI threads that take the lock, as for NRR). The kernel reader thread only posts
events into the routing queue.
"""
import time
from collections import deque

from cfg.logger_config import logger
from core.routing.debug_log import get as get_debug_log
from core.routing.ip import ip_codec as c
from core.routing.ip.ip_ax25 import Ax25IpIface
from core.routing.ip.ip_config import DEFAULT_LIMITS, AX25_MTU_MIN, normalize_ip_cfg
from core.routing.ip.ip_inp import IpInpBinding
from core.routing.ip.ip_kernel import KernelTun
from core.routing.ip.ip_netrom import NetromIpIface
from core.routing.ip.ip_reasm import Reassembly
from core.routing.ip.ip_ping import PingService
from core.routing.ip.ip_router import IpRouter
from core.routing.ip.ip_tables import ArpTable, IpRouteTable, NETROM, KERNEL

DLOG = get_debug_log('ip')

# order as TNN shows them in STAT I (names from RFC 1213)
MIB_NAMES = ('ipForwarding', 'ipDefaultTTL', 'ipInReceives', 'ipInHdrErrors', 'ipInAddrErrors',
             'ipForwDatagrams', 'ipInUnknownProtos', 'ipInDiscards', 'ipInDelivers', 'ipOutRequests',
             'ipOutDiscards', 'ipOutNoRoutes', 'ipReasmTimeout', 'ipReasmReqds', 'ipReasmOKs',
             'ipReasmFails', 'ipFragOKs', 'ipFragFails', 'ipFragCreates')
DROP_LOG_MAX = 200
EVENT_LOG_MAX = 200


class IpService:
    def __init__(self, engine):
        self.engine = engine
        self.cfg = normalize_ip_cfg({})
        self.my_ip = 0
        self.my_bits = 0
        self.routes = IpRouteTable()
        self.arp = ArpTable()
        self.mib = {name: 0 for name in MIB_NAMES}
        self.mib.update(ipForwarding=1, ipDefaultTTL=c.DEFAULT_TTL, ipReasmTimeout=30)
        self.counters = {}
        self.drops = deque(maxlen=DROP_LOG_MAX)       # (time, reason, text)
        self.events = deque(maxlen=EVENT_LOG_MAX)     # (time, text)
        self.router = IpRouter(self)
        self.inp = IpInpBinding(self)
        self.netrom = NetromIpIface(self)
        self.ax25 = Ax25IpIface(self)
        self.ping = PingService(self)
        self.reasm = Reassembly(self)
        self.kernel = None
        self._icmp_window = (0, 0)       # (second, count)

    # ------------------------------------------------------------------ config
    def autoipr(self) -> int:
        return int(self.engine.params.get('autoipr', 3))

    def limit(self, name: str) -> int:
        return int(self.cfg['limits'].get(name, DEFAULT_LIMITS.get(name, 0)))

    def load_config(self, routing: dict, autoipr_before: int = None):
        """Engine.load_config() (worker or start, db.lock held)."""
        old_ip, old_bits = self.my_ip, self.my_bits
        self.cfg = normalize_ip_cfg(routing.get('ip', {}))
        self.mib['ipReasmTimeout'] = self.limit('reasm_timeout')
        self.my_ip = c.ip2int(self.cfg['my_ip']) if self.cfg['my_ip'] else 0
        self.my_bits = self.cfg['my_bits'] if self.my_ip else 0
        # static entries are rebuilt from the config, automatic ones stay
        for route in [r for r in self.routes.entries() if not r.auto]:
            self.routes.routes.remove(route)
        for entry in [a for a in self.arp.entries() if not a.auto and not a.timer]:
            self.arp.entries_list.remove(entry)
        for route in self.cfg['routes']:
            gateway = c.ip2int(route['gateway']) if route['gateway'] else 0
            self.routes.add(c.ip2int(route['dest']), route['bits'], gateway, route['iface'],
                            route['metric'], route['dynamic'])
        for entry in self.cfg['arp']:
            self.arp.add(c.ip2int(entry['ip']), entry['iface'], entry['call'], entry['digis'],
                         entry['mode'], 0, entry['publish'])
        self._setup_kernel()
        ip_changed = (self.my_ip, self.my_bits) != (old_ip, old_bits)
        if ip_changed or (autoipr_before is not None and autoipr_before != self.autoipr()):
            self.inp.reapply_all()
        if ip_changed:
            self.log(f'own ip {self.my_ip_text or "-"}')
        return ip_changed

    def _setup_kernel(self):
        kcfg = self.cfg['kernel']
        want = bool(kcfg['enabled']) and self.engine.enabled
        if self.kernel is not None and (not want or self.kernel.dev != kcfg['dev']):
            self.kernel.stop()
            self.kernel = None
        if want and self.kernel is None:
            self.kernel = KernelTun(lambda data: self.engine.post('ip_kernel_rx', data), kcfg['dev'])
        if self.kernel is not None and not self.kernel.active:
            if not self.kernel.start():
                self.log(f'kernel interface: {self.kernel.error}')
                logger.warning(f'IP: {self.kernel.error}')
        if want and kcfg['ip']:
            # route to the host side (TNN KERNELIF UP: rt_add(kernel_ip, maskbits, KERNEL) – masked here)
            self.routes.add(c.ip2int(kcfg['ip']), kcfg['bits'], 0, KERNEL)

    def stop(self):
        self.reasm.clear()
        if self.kernel is not None:
            self.kernel.stop()
            self.kernel = None

    @property
    def my_ip_text(self) -> str:
        return f'{c.int2ip(self.my_ip)}/{self.my_bits}' if self.my_ip else ''

    def inp_option_for(self, peer) -> str:
        """Own IP option for the INP node beacon to `peer` ('' = none / filtered)."""
        if not self.my_ip or peer.call in self.cfg['no_ip_links']:
            return ''
        return self.my_ip_text

    def ip_filtered(self, peer) -> bool:
        return peer.call in self.cfg['no_ip_links']

    # ------------------------------------------------------------------ policy
    @property
    def kernel_ip(self) -> int:
        kcfg = self.cfg['kernel']
        return c.ip2int(kcfg['ip']) if kcfg['enabled'] and kcfg['ip'] else 0

    def kernel_host_only(self) -> bool:
        """ PRIO 105: a server listens on the NET/ROM IP - from NET/ROM / AX.25 only kernel.ip is reachable in
        the kernel, never the host's other networks (doc/protokolle/SERVER_NETROM_IP.md §4) """
        return any(entry['on'] for entry in self.cfg.get('servers', {}).values())

    def kernel_server_ports(self, iface=None) -> frozenset:
        """ PRIO 105 (BBS>CORE-19 a, SECURITY-454 MUSS 1): the TCP ports of the servers switched on for the
        NET/ROM IP whose second listener listens right now - a switched-on port without a PoPT listener stays shut
        (another program of the host could hold it). FILETRANSFER>CORE-5 2 (F5): iface an AX.25 port (int, IP over
        AX.25): only the servers with their switch 'ax25' on as well; NETROM or None: every switched-on one """
        from core.routing.ip import ip_servers
        from core.routing.ip.ip_config import ax25_way
        ax25 = isinstance(iface, int) and not isinstance(iface, bool)
        # one truth for the way (SECURITY>CORE-126 KANN 2): ip_config.ax25_way, as normalize_ip_cfg
        names = {name for name, entry in self.cfg.get('servers', {}).items()
                 if entry['on'] and entry['port'] and (not ax25 or ax25_way(name, entry))}
        wanted = {self.cfg['servers'][name]['port'] for name in names}
        # PRIO 145: and the data ports of such a server (passive FTP) while they and their owner listen
        return frozenset(wanted & ip_servers.listening_ports()) | ip_servers.data_ports_listening(names)

    def forwarding_allowed(self, iface) -> bool:
        if iface == NETROM or iface == KERNEL:
            return True
        return self.cfg['ports'].get(int(iface), {}).get('ip', True)

    def arp_allowed(self, port_id: int) -> bool:
        return self.cfg['ports'].get(int(port_id), {}).get('arp', True)

    def allow_icmp_error(self) -> bool:
        per_sec = self.limit('icmp_per_sec')
        if per_sec <= 0:
            return False
        second = int(time.monotonic())
        last, count = self._icmp_window
        if last != second:
            self._icmp_window = (second, 1)
            return True
        if count >= per_sec:
            return False
        self._icmp_window = (second, count + 1)
        return True

    def mtu(self, iface) -> int:
        if iface == NETROM:
            return c.NETROM_MTU
        if iface == KERNEL:
            state = self.kernel.snapshot() if self.kernel is not None else {}
            return int(state.get('mtu') or 1500)
        # AX.25 port (IP-RX1, Testwache 22.12.): the peer takes only rx_max_info (factory 256, TNN 256), so
        # datagrams are fragmented to ip.limits.ax25_mtu; 0 = no limit (one UI frame, as before)
        limit = self.limit('ax25_mtu')
        return max(AX25_MTU_MIN, limit) if limit else 65535

    # ------------------------------------------------------------------ I/O
    def send(self, iface, gateway: int, datagram: bytes, tos: int = 0) -> bool:
        if iface == NETROM:
            return self.netrom.send(gateway, datagram)
        if iface == KERNEL:
            if self.kernel is None or not self.kernel.write(datagram):
                self.count('ipOutDiscards')
                self.drop('kernel_down', c.int2ip(gateway))
                return False
            return True
        return self.ax25.send(int(iface), gateway, datagram, tos)

    def rx_netrom(self, origin: str, payload: bytes):
        self.netrom.rx(origin, payload)

    def rx_ax25(self, port_id: int, pid: int, data: bytes, from_call: str, single_frame: bool = False):
        """single_frame: data is the info field of one UI frame (not reassembled from PID 0x08 segments)."""
        if pid == c.PID_IP:
            self.ax25.rx_ip(port_id, from_call, data, single_frame)
        elif pid == c.PID_ARP:
            self.ax25.rx_arp(port_id, data)

    def kernel_rx(self, datagram: bytes):
        self.count('kernel_rx')
        self.router.input(datagram, KERNEL)

    # ------------------------------------------------------------------ INP / nodes
    def node_ip(self, call: str, text: str) -> bool:
        return self.inp.node_ip(call, text)

    def node_removed(self, call: str):
        self.inp.node_removed(call)

    # ------------------------------------------------------------------ timers
    def second_tick(self):
        if self.reasm.buffers:
            self.reasm.expire()

    def minute_tick(self):
        for entry in self.arp.minute_tick():
            # arpsrv(): with the entry its automatic /32 route goes
            self.routes.drop(entry.dest, 32, automatic=True)
            self.log(f'ARP {c.int2ip(entry.dest)} = {entry.call} expired')

    # ------------------------------------------------------------------ counters / logs
    def count(self, name: str, value: int = 1):
        if name in self.mib:
            self.mib[name] += value
        else:
            self.counters[name] = self.counters.get(name, 0) + value

    def count_bytes(self, name: str, value: int):
        self.counters[name] = self.counters.get(name, 0) + int(value)

    def drop(self, reason: str, text: str = ''):
        self.drops.append((time.time(), reason, text))
        if DLOG.isEnabledFor(10):
            DLOG.debug('drop %s %s', reason, text)

    def log(self, text: str):
        self.events.append((time.time(), text))
        self.engine.db.log_change('ip', text)

    def clear_stats(self):
        for name in MIB_NAMES:
            if name not in ('ipForwarding', 'ipDefaultTTL', 'ipReasmTimeout'):
                self.mib[name] = 0
        self.counters.clear()

    def snapshot(self) -> dict:
        return dict(
            my_ip=self.my_ip_text, autoipr=self.autoipr(),
            routes=[dict(dest=c.int2ip(r.dest), bits=r.bits, gateway=c.int2ip(r.gateway) if r.gateway else '',
                         iface=r.iface, metric=r.metric, dynamic=r.dynamic, auto=r.auto, source=r.source)
                    for r in self.routes.entries()],
            arp=[dict(ip=c.int2ip(a.dest), iface=a.iface, call=a.call, digis=list(a.digis), mode=a.mode,
                      publish=a.publish, timer=a.timer, auto=a.auto) for a in self.arp.entries()],
            announcements=self.inp.snapshot(),
            mib=dict(self.mib), counters=dict(self.counters),
            drops=[dict(time=t, reason=r, text=x) for t, r, x in list(self.drops)[-50:]],
            events=[dict(time=t, text=x) for t, x in list(self.events)[-50:]],
            kernel=self.kernel.snapshot() if self.kernel is not None else dict(
                dev=self.cfg['kernel']['dev'], active=False, error='disabled'),
            no_ip_links=list(self.cfg['no_ip_links']),
            servers={k: dict(v) for k, v in self.cfg.get('servers', {}).items()},
            allowed_nets=list(self.cfg.get('allowed_nets', [])),
        )
