"""
IP over NET/ROM (TheNetNode-CB src/l3ip.c nr_iface(), src/l3netrom.c L3TCPUDP to us).

Frame: L3 header + 0x0C 0x0C 0x00 0x00 0x00 + IP datagram (a datagram, no circuit).
The gateway IP is resolved over the ARP table (hardware type NET/ROM) to a node call;
the best NET/ROM route (DG) carries it – alternative NET/ROM paths are invisible to IP.
No ARP requests over NET/ROM (TNN drops the datagram silently).
"""
from ax25.ax25_netrom import codec
from core.routing.constants import DG
from core.routing.ip.ip_codec import NR_IP_HEADER, int2ip


def is_ip_frame(payload: bytes) -> bool:
    """L3 frame with L4 opcode 0 that is no NRR (TNN only checks the opcode, not index/id)."""
    return (len(payload) >= 20 and (payload[19] & codec.OP_MASK) == 0
            and not codec.is_nrr(payload) and payload[0] != codec.NODES_SIGNATURE)


class NetromIpIface:
    def __init__(self, service):
        self.svc = service

    def send(self, gateway: int, datagram: bytes) -> bool:
        svc = self.svc
        engine = svc.engine
        entry = svc.arp.resolve(gateway, netrom=True)
        if entry is None:
            svc.count('ipOutDiscards')
            svc.drop('netrom_no_arp', int2ip(gateway))
            return False
        node, best, quality = engine.db.iscall(entry.call, DG)
        if node is None or best is None or not quality:
            svc.count('ipOutDiscards')
            svc.drop('netrom_unreachable', f'{int2ip(gateway)} = {entry.call}')
            return False
        if engine.is_own_call(node.call):
            svc.drop('netrom_own_call', entry.call)
            return False
        if engine.transit_blocked(engine.rx_peer, best, getattr(engine, 'rx_origin', ''), node.call):
            svc.count('ipOutDiscards')
            svc.drop('transit_blocked', f'{engine.rx_peer.call} -> {best.call}')
            return False
        limit = svc.limit('netrom_queue')
        if limit and best.is_up and engine.l3.congested(best, limit):
            svc.count('ipOutDiscards')
            svc.drop('netrom_congested', f'{entry.call} via {best.call}')
            return False
        if engine.l3.send_l4(node.call, NR_IP_HEADER + bytes(datagram)):
            svc.count('netrom_tx')
            svc.count_bytes('netrom_tx_bytes', len(datagram))
            return True
        svc.count('ipOutDiscards')
        svc.drop('netrom_send_failed', entry.call)
        return False

    def rx(self, origin: str, payload: bytes):
        """payload: complete L3 frame addressed to us (opcode 0)."""
        self.svc.count('netrom_rx')
        self.svc.count_bytes('netrom_rx_bytes', max(0, len(payload) - 20))
        self.svc.router.input(bytes(payload[20:]), 'NETROM', from_call=origin)
