"""
IP and ARP on AX.25 ports, PID 0xCC/0xCD (TNN manual: (ARP), IP-Router 3./4.; RFC 826;
netrom_popt_deviations.md 3.6).

Datagrams are sent as UI frames with PID 0xCC (TNN 'DG' mode). TNN's VC mode (an AX.25
connection as IP link) is not implemented yet: VC entries are sent as UI as well and counted
('ax25_vc_as_dg'). ARP requests go as UI to QST, rate limited per address (TNN sends one per
datagram).
"""
import time

from cfg.logger_config import logger
from core.routing.ip import ip_codec as c
from core.routing.ip.ip_tables import ARP_TIMER_MIN

# R75 (TESTBBS PRIO 146): IP and ARP UI frames go out as AX.25 commands (C bit in the destination), poll bit off,
# as Linux sends them and as PACSAT does (8f6c2af07). Before, send_UI_frame's default made them responses.
CMD_POLL = (True, False)


class Ax25IpIface:
    def __init__(self, service):
        self.svc = service
        self._arp_sent = {}         # ip -> monotonic time of the last request

    # ------------------------------------------------------------------ TX
    def _send_ui(self, port_id: int, dest: str, digis: list, payload: bytes, pid: int) -> bool:
        engine = self.svc.engine
        port = engine.get_port(port_id)
        if port is None or not engine.node_call:
            self.svc.drop('ax25_no_port', f'port {port_id}')
            return False
        try:
            ok = port.send_UI_frame(own_call=engine.node_call, add_str=' '.join([dest] + list(digis)),
                                    text=bytes(payload), pid=pid, cmd_poll=CMD_POLL)
        except Exception as ex:
            logger.error(f'IP: UI to {dest} on port {port_id} failed: {ex}', exc_info=True)
            ok = False
        if ok is False:
            self.svc.drop('ax25_send_failed', f'{dest} port {port_id}')
            return False
        engine.count_traffic('TX', dest, port_id, len(payload), 'ip' if pid == c.PID_IP else 'arp')
        return True

    def send(self, port_id: int, gateway: int, datagram: bytes, tos: int) -> bool:
        svc = self.svc
        entry = svc.arp.resolve(gateway, netrom=False)
        if entry is None:
            self.arp_request(gateway, port_id)
            svc.count('ipOutDiscards')
            svc.drop('ax25_no_arp', c.int2ip(gateway))
            return False
        if entry.mode == 2 or (entry.mode == 0 and not (tos & c.LOW_DELAY) and (tos & c.RELIABILITY)):
            svc.count('ax25_vc_as_dg')
        if self._send_ui(port_id, entry.call, entry.digis, datagram, c.PID_IP):
            svc.count('ax25_tx')
            return True
        svc.count('ipOutDiscards')
        return False

    def arp_request(self, address: int, port_id: int):
        svc = self.svc
        if not svc.my_ip:
            return
        now = time.monotonic()
        interval = 60.0 / max(1, svc.limit('arp_per_min'))
        if now - self._arp_sent.get(address, -1e9) < interval:
            svc.count('arp_rate_limited')
            return
        self._arp_sent[address] = now
        if len(self._arp_sent) > 256:
            for key in sorted(self._arp_sent, key=self._arp_sent.get)[:128]:
                del self._arp_sent[key]
        packet = c.build_arp(c.ARP_REQUEST, svc.engine.node_call, svc.my_ip, '', address)
        if self._send_ui(port_id, c.QST_CALL, [], packet, c.PID_ARP):
            svc.count('arp_requests')
            svc.log(f'ARP request {c.int2ip(address)} port {port_id}')

    # ------------------------------------------------------------------ RX
    def rx_ip(self, port_id: int, from_call: str, datagram: bytes, single_frame: bool = False):
        limit = self.svc.limit('rx_max_info') if single_frame else 0
        if limit and len(datagram) > limit:
            # like TNN (manual, (ARP)): longer IP frames are not taken, for FlexNet compatibility
            self.svc.count('ax25_rx_too_long')
            self.svc.drop('rx_too_long', f'{from_call} port {port_id}: {len(datagram)} > {limit} bytes')
            return
        self.svc.count('ax25_rx')
        self.svc.engine.count_traffic('RX', from_call, port_id, len(datagram), 'ip')
        self.svc.router.input(datagram, port_id, from_call=from_call)

    def rx_arp(self, port_id: int, data: bytes):
        """arp_service()"""
        svc = self.svc
        svc.engine.count_traffic('RX', '', port_id, len(data), 'arp')
        if not svc.arp_allowed(port_id):
            svc.drop('arp_disabled_on_port', f'port {port_id}')
            return
        try:
            arp = c.parse_arp(data)
        except c.IpError as ex:
            svc.count(ex.reason)
            return
        if arp.sender_call in ('INVALID', '', c.QST_CALL):
            svc.count('arp_badaddr')
            return
        svc.count('arp_rx')
        is_mine = bool(svc.my_ip) and arp.target_ip == svc.my_ip
        known = svc.arp.resolve(arp.sender_ip, netrom=False)
        if (is_mine and known is None) or (known is not None and known.timer):
            # learn the sender (TNN: mode VC, timer ARPtimer, published) and make sure the
            # host is routed on the port the ARP came from
            svc.arp.add(arp.sender_ip, port_id, arp.sender_call, mode=2, timer=ARP_TIMER_MIN, publish=True)
            route = svc.routes.lookup(arp.sender_ip)
            if route is None or route.iface != port_id:
                svc.routes.add(arp.sender_ip, 32, 0, port_id, auto=True, source=arp.sender_call)
            svc.log(f'ARP learned {c.int2ip(arp.sender_ip)} = {arp.sender_call} port {port_id}')
        if arp.opcode != c.ARP_REQUEST:
            return
        published = None if is_mine else svc.arp.resolve(arp.target_ip, netrom=False)
        if not is_mine and (published is None or not published.publish):
            return
        reply = c.build_arp(c.ARP_REPLY, svc.engine.node_call if is_mine else published.call,
                            arp.target_ip, arp.sender_call, arp.sender_ip)
        if self._send_ui(port_id, arp.sender_call, [], reply, c.PID_ARP):
            svc.count('arp_replies')
