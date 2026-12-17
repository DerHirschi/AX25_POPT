"""
IP over NET/ROM / AX.25 (TheNetNode-CB IPROUTE): codec, tables, INP binding, router,
and a 3-node simulation AAA - BBB - CCC (INP) with PING end to end.
"""
import unittest

from ax25.ax25_netrom import codec as nr_codec
from core.routing.config import normalize_routing_cfg, getNew_routing_cfg
from core.routing.constants import INP
from core.routing.ip import ip_codec as c
from core.routing.ip import ip_view
from core.routing.ip.ip_config import normalize_ip_cfg
from core.routing.ip.ip_netrom import is_ip_frame
from core.routing.ip.ip_tables import ArpTable, IpRouteTable, NETROM, KERNEL
try:
    from test_routing_sim import RoutingSimBase, pump, run_seconds, WIRE        # unittest discover -s tests
    from test_routing_cli import FakeCfg
except ImportError:
    from tests.test_routing_sim import RoutingSimBase, pump, run_seconds, WIRE
    from tests.test_routing_cli import FakeCfg

IP = c.ip2int


def echo_datagram(src, dst, ttl=32, data=b'x' * 8, ident=1):
    header = c.IpHeader(ident=ident, ttl=ttl, protocol=c.ICMP_PTCL, src=IP(src), dst=IP(dst))
    return c.build_ip(header, c.build_echo(c.ICMP_ECHO, 7, 1, data))


class TestCodec(unittest.TestCase):
    def test_build_parse_roundtrip(self):
        dgram = echo_datagram('10.1.1.1', '10.1.2.1')
        header, payload = c.parse_ip(dgram)
        self.assertEqual((c.int2ip(header.src), c.int2ip(header.dst), header.ttl), ('10.1.1.1', '10.1.2.1', 32))
        self.assertEqual(c.checksum(dgram[:20]), 0)
        icmp = c.parse_icmp(payload)
        self.assertEqual((icmp['type'], icmp['ident'], icmp['seq'], icmp['data']), (c.ICMP_ECHO, 7, 1, b'x' * 8))

    def test_bad_checksum_and_version(self):
        dgram = bytearray(echo_datagram('10.1.1.1', '10.1.2.1'))
        dgram[10] ^= 0xFF
        with self.assertRaises(c.IpError):
            c.parse_ip(bytes(dgram))
        dgram = bytearray(echo_datagram('10.1.1.1', '10.1.2.1'))
        dgram[0] = 0x65
        with self.assertRaises(c.IpError):
            c.parse_ip(bytes(dgram))

    def test_fragment_tnn_sizes(self):
        """fragsize = (mtu - ihl) & ~7, every fragment fits into the NET/ROM MTU."""
        header = c.IpHeader(ident=5, ttl=30, protocol=17, src=IP('10.1.1.1'), dst=IP('10.1.2.1'))
        payload = bytes(range(256)) * 4
        parts = c.fragment(header, payload, c.NETROM_MTU)
        self.assertTrue(all(len(p) <= c.NETROM_MTU for p in parts))
        data = b''
        for i, part in enumerate(parts):
            h, p = c.parse_ip(part)
            self.assertEqual(h.offset, len(data))
            self.assertEqual(h.mf, i < len(parts) - 1)
            data += p
        self.assertEqual(data, payload)
        self.assertEqual(len(c.parse_ip(parts[0])[1]), (c.NETROM_MTU - 20) & ~7)

    def test_icmp_error_rules(self):
        """icmp_output(): no error about an ICMP error, header + 8 bytes returned."""
        header, payload = c.parse_ip(echo_datagram('10.1.1.1', '10.1.2.1'))
        body = c.icmp_error_body(header, payload, c.ICMP_DEST_UNREACH, c.ICMP_HOST_UNREACH)
        self.assertEqual(len(body), 8 + 20 + 8)
        err_header = c.IpHeader(protocol=c.ICMP_PTCL, src=IP('10.1.1.1'), dst=IP('10.1.2.1'))
        err_payload = c.build_icmp(c.ICMP_DEST_UNREACH, 1, b'\0' * 4, b'')
        self.assertIsNone(c.icmp_error_body(err_header, err_payload, c.ICMP_TIME_EXCEED, 0))

    def test_arp_roundtrip(self):
        packet = c.build_arp(c.ARP_REQUEST, 'TEST01', IP('10.1.1.1'), '', IP('10.1.1.2'))
        arp = c.parse_arp(packet)
        self.assertEqual((arp.opcode, arp.sender_call, c.int2ip(arp.target_ip)), (c.ARP_REQUEST, 'TEST01', '10.1.1.2'))
        reply = c.parse_arp(c.build_arp(c.ARP_REPLY, 'TEST02', IP('10.1.1.2'), 'TEST01', IP('10.1.1.1')))
        self.assertEqual((reply.sender_call, reply.target_call), ('TEST02', 'TEST01'))

    def test_netrom_ip_frame_detection(self):
        l3 = nr_codec.encode_l3('AAA', 'BBB', 16) if hasattr(nr_codec, 'encode_l3') else None
        frame = (l3 or bytes(15)) + c.NR_IP_HEADER + echo_datagram('10.1.1.1', '10.1.2.1')
        self.assertTrue(is_ip_frame(frame))
        nrr = bytearray(frame)
        nrr[15], nrr[16] = 0, 1
        self.assertFalse(is_ip_frame(bytes(nrr)))


class TestTables(unittest.TestCase):
    def test_longest_prefix_and_default(self):
        table = IpRouteTable()
        table.add(0, 0, IP('10.9.9.9'), NETROM)
        table.add(IP('10.1.0.0'), 16, 0, NETROM)
        table.add(IP('10.1.2.77'), 24, 0, 3)          # masked to 10.1.2.0/24
        self.assertEqual(table.lookup(IP('10.1.2.5')).iface, 3)
        self.assertEqual(table.lookup(IP('10.1.3.5')).bits, 16)
        self.assertEqual(table.lookup(IP('44.1.1.1')).bits, 0)
        self.assertEqual([r.bits for r in table.entries()], [24, 16, 0])

    def test_automatic_never_removes_manual(self):
        table = IpRouteTable()
        table.add(IP('10.1.2.0'), 24, 0, NETROM)
        self.assertFalse(table.drop(IP('10.1.2.0'), 24, automatic=True))
        self.assertTrue(table.drop(IP('10.1.2.0'), 24, automatic=False))

    def test_arp_timer(self):
        arp = ArpTable()
        arp.add(IP('10.1.1.2'), 1, 'TEST02', timer=2)
        arp.add(IP('10.1.1.3'), NETROM, 'TEST03')
        self.assertEqual(arp.minute_tick(), [])
        self.assertEqual([e.call for e in arp.minute_tick()], ['TEST02'])
        self.assertEqual(len(arp), 1)
        self.assertIsNone(arp.resolve(IP('10.1.1.3'), netrom=False))
        self.assertEqual(arp.resolve(IP('10.1.1.3'), netrom=True).call, 'TEST03')


class TestConfig(unittest.TestCase):
    def test_normalize_keeps_ip(self):
        routing = getNew_routing_cfg()
        routing['ip'] = dict(my_ip='172.25.255.1', my_bits=24, no_ip_links=['cb0saw'],
                             routes=[dict(dest='0.0.0.0', bits=0, gateway='172.25.1.1', iface='netrom')],
                             arp=[dict(ip='172.25.1.1', iface='NETROM', call='test01-0')],
                             limits=dict(arp_per_min=999))
        ip = normalize_routing_cfg(routing)['ip']
        self.assertEqual((ip['my_ip'], ip['my_bits'], ip['no_ip_links']), ('172.25.255.1', 24, ['CB0SAW']))
        self.assertEqual(ip['routes'][0]['iface'], 'NETROM')
        self.assertEqual(ip['arp'][0]['call'], 'TEST01')
        self.assertEqual(ip['limits']['arp_per_min'], 60)
        self.assertEqual(normalize_ip_cfg(None)['my_ip'], '')


def set_ip(eng, address, bits, **extra):
    """Like engine.load_config(): a changed own IP goes to the INP neighbours (ccpipa())."""
    routing = dict(ip=dict(my_ip=address, my_bits=bits, **extra))
    with eng.db.lock:
        if eng.ip.load_config(routing):
            for peer in eng.db.peers:
                if peer.is_up and peer.typ == INP:
                    eng.l3.send_inp_nodebeacon(peer)


class TestIpOverNetrom(RoutingSimBase):
    """AAA - BBB - CCC (INP). IPs are announced with the INP node beacon / broadcasts."""

    def setUp(self):
        super().setUp()
        set_ip(self.a, '10.91.1.1', 24)
        set_ip(self.b, '10.91.2.1', 24)
        set_ip(self.c, '10.91.3.1', 24)
        pump()
        run_seconds((self.a, self.b, self.c), 40)

    def test_inp_learns_routes(self):
        route = self.a.ip.routes.lookup(IP('10.91.3.9'))
        self.assertIsNotNone(route)
        self.assertEqual((route.bits, route.iface, route.auto, c.int2ip(route.gateway)),
                         (24, NETROM, True, '10.91.3.1'))
        self.assertEqual(self.a.ip.arp.resolve(IP('10.91.3.1'), netrom=True).call, 'CCC')
        self.assertEqual(self.a.db.find_node('CCC').ip, '10.91.3.1/24')

    def test_ping_end_to_end_via_transit(self):
        token = self.a.ip_ping(IP('10.91.3.1'), requester='TEST')
        self.assertTrue(token)
        pump()
        results = self.a.get_ping_results()
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]['text'].startswith('Ping response from 10.91.3.1 rtt = '))
        self.assertTrue(results[0]['text'].endswith('ttl = 31'))
        self.assertEqual(self.c.ip.mib['ipInDelivers'], 1)
        self.assertEqual(self.b.ip.mib['ipInReceives'], 0)        # transit on L3, IP invisible

    def test_no_route(self):
        self.assertEqual(self.a.ip_ping(IP('192.168.77.1')), 0)

    def test_announcement_withdrawn(self):
        set_ip(self.c, '10.91.3.1', 25)
        pump()
        run_seconds((self.a, self.b, self.c), 40)
        self.assertEqual(self.a.ip.routes.lookup(IP('10.91.3.9')).bits, 25)
        self.assertIsNone(self.a.ip.routes.find_exact(IP('10.91.3.0'), 24))

    def test_autoipr_3_other_network(self):
        set_ip(self.a, '44.1.1.1', 24)
        self.assertIsNone(self.a.ip.routes.lookup(IP('10.91.3.1')))
        self.assertIn('other network', ''.join(i['reason'] for i in self.a.ip.inp.snapshot()))
        set_ip(self.a, '10.91.1.1', 24)
        self.assertIsNotNone(self.a.ip.routes.lookup(IP('10.91.3.1')))

    def test_ttl_exceeded_and_icmp_back(self):
        dgram = echo_datagram('10.91.1.1', '10.91.3.1', ttl=1)
        with self.a.db.lock:
            self.a.ip.router.input(dgram, 'NETROM', from_call='AAA')
        self.assertIn('ttl_exceeded', [d[1] for d in self.a.ip.drops])

    def test_large_ping_fragmented(self):
        with self.a.db.lock:
            self.a.ip.router.send(self.a.ip.my_ip, IP('10.91.3.1'), c.ICMP_PTCL,
                                  c.build_echo(c.ICMP_ECHO, 1, 1, b'z' * 600))
        self.assertGreaterEqual(self.a.ip.mib['ipFragCreates'], 3)
        pump()
        # TNN does not reassemble: fragments for the node itself are no echo request
        self.assertGreaterEqual(self.c.ip.mib['ipInReceives'], 3)

    def test_link_filter(self):
        """no_ip_links: no own IP in the beacon, no IP options in broadcasts to that link."""
        set_ip(self.b, '10.91.2.1', 24, no_ip_links=['AAA'])
        sent = []
        orig = self.b.l3._send_i
        self.b.l3._send_i = lambda peer, payload: sent.append((peer.call, bytes(payload))) or orig(peer, payload)
        peer_a = self.b.db.find_peer('AAA', 0)
        self.b.l3.send_inp_nodebeacon(peer_a)
        self.b.l3._send_i = orig
        WIRE.clear()
        frames = [p for call, p in sent if call == 'AAA']
        self.assertTrue(frames)
        self.assertNotIn(b'10.91', b''.join(frames))
        rips = nr_codec.decode_RIF(frames[0]) if hasattr(nr_codec, 'decode_RIF') else []
        for rip in rips:
            self.assertFalse(rip.get('ip'))

    def test_views(self):
        with self.a.db.lock:
            routes = ip_view.show_routes(self.a, lambda p: f'P{p}', False)
            arp = ip_view.show_arp(self.a, lambda p: f'P{p}', False)
            stat = ip_view.show_ip_stat(self.a)
        self.assertIn('IP-Routes of NODEA:AAA', routes)
        row = [r for r in routes.split('\r') if r.startswith('10.91.3.0')][0]
        self.assertEqual((row[17:19], row[28:35], row[39:48]), ('24', 'NET/ROM', '10.91.3.1'))
        row = [r for r in arp.split('\r') if r.startswith('10.91.3.1')][0]
        self.assertEqual((row[19:26], row[30:33]), ('NET/ROM', 'CCC'))
        self.assertIn('ipInReceives:', stat)
        self.assertEqual(stat.split('\r')[2][26:40], 'ipDefaultTTL: ')

    def test_node_removed_drops_routes(self):
        with self.a.db.lock:
            self.a.ip.node_removed('CCC')
        self.assertIsNone(self.a.ip.routes.lookup(IP('10.91.3.1')))
        self.assertIsNone(self.a.ip.arp.resolve(IP('10.91.3.1'), netrom=True))


class TestArpService(RoutingSimBase):
    def setUp(self):
        super().setUp()
        set_ip(self.a, '10.91.1.1', 24)
        self.sent = []
        self.a.ip.ax25._send_ui = lambda port, dest, digis, data, pid: self.sent.append((port, dest, pid, data)) or True

    def test_request_answered_and_sender_learned(self):
        packet = c.build_arp(c.ARP_REQUEST, 'DL1XYZ', IP('10.91.1.7'), '', IP('10.91.1.1'))
        with self.a.db.lock:
            self.a.ip.rx_ax25(2, c.PID_ARP, packet, 'DL1XYZ')
        self.assertEqual(len(self.sent), 1)
        port, dest, pid, data = self.sent[0]
        reply = c.parse_arp(data)
        self.assertEqual((port, dest, pid, reply.opcode, reply.sender_call), (2, 'DL1XYZ', c.PID_ARP, c.ARP_REPLY, 'AAA'))
        entry = self.a.ip.arp.resolve(IP('10.91.1.7'), netrom=False)
        self.assertEqual((entry.call, entry.iface, entry.timer), ('DL1XYZ', 2, 60))
        self.assertEqual(self.a.ip.routes.lookup(IP('10.91.1.7')).iface, 2)

    def test_request_rate_limited(self):
        with self.a.db.lock:
            self.a.ip.routes.add(IP('10.91.5.0'), 24, 0, 2)
            for _ in range(5):
                self.a.ip.router.send(self.a.ip.my_ip, IP('10.91.5.5'), c.ICMP_PTCL,
                                      c.build_echo(c.ICMP_ECHO, 0, 0, b''))
        requests = [s for s in self.sent if s[2] == c.PID_ARP]
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0][1], 'QST')
        self.assertEqual(self.a.ip.counters.get('arp_rate_limited'), 4)


if __name__ == '__main__':
    unittest.main()


class TestCliParsing(unittest.TestCase):
    def test_parse_ip(self):
        from cli.cli_commands.cli_cmd_ip import parse_ip, parse_ip_bits
        self.assertEqual(parse_ip('10.91.1.1'), IP('10.91.1.1'))
        self.assertIsNone(parse_ip('10.91.1'))
        self.assertIsNone(parse_ip('10.91.1.256'))
        self.assertIsNone(parse_ip('host.example'))
        self.assertEqual(parse_ip_bits('10.91.1.0/24'), (IP('10.91.1.0'), 24))
        self.assertEqual(parse_ip_bits('10.91.1.1'), (IP('10.91.1.1'), 32))
        self.assertEqual(parse_ip_bits('10.91.1.1/x'), (None, 0))


class TestAdminIp(unittest.TestCase):
    def setUp(self):
        from unittest.mock import MagicMock
        from core.routing.admin import RoutingAdmin
        self.eng = MagicMock()
        self.cfg = FakeCfg()
        self.admin = RoutingAdmin(self.eng)
        self.admin._cfg = lambda: self.cfg

    def test_ip_config_changes(self):
        self.admin.set_my_ip('172.25.255.1', 24)
        self.admin.ip_route_add('0.0.0.0', 0, 'NETROM', '172.25.255.2', 0, False)
        self.admin.ip_route_add('0.0.0.0', 0, 'NETROM', '172.25.255.3', 5, True)     # replaces
        self.admin.arp_add('172.25.255.3', 'NETROM', 'TEST01', [], 0, False)
        self.admin.kernel_set(enabled=True, address='172.25.255.200', bits=32)
        ip = self.cfg.routing['ip']
        self.assertEqual((ip['my_ip'], ip['my_bits']), ('172.25.255.1', 24))
        self.assertEqual(ip['routes'], [dict(dest='0.0.0.0', bits=0, iface='NETROM', gateway='172.25.255.3',
                                             metric=5, dynamic=True)])
        self.assertEqual(ip['arp'][0]['call'], 'TEST01')
        self.assertEqual(ip['kernel']['ip'], '172.25.255.200')
        self.admin.ip_route_drop('0.0.0.0', 0)
        self.admin.arp_drop('172.25.255.3', 'NETROM')
        self.admin.set_my_ip('', 0)
        ip = self.cfg.routing['ip']
        self.assertEqual((ip['routes'], ip['arp'], ip['my_ip']), ([], [], ''))


class TestPid8Segmentation(unittest.TestCase):
    """AX.25 PID 0x08 segmentation of interlink frames > 256 bytes (TNN i3tolnk/pid8frag)."""

    def test_roundtrip(self):
        from ax25.ax25_l3.ax25Pid8 import segment, Pid8Reassembler, PID_SEGMENT
        self.assertEqual(segment(0xCF, b'a' * 256), [(0xCF, b'a' * 256)])
        payload = bytes(range(256)) * 6 + b'end'          # 1539 bytes
        frames = segment(0xCF, payload)
        self.assertEqual(len(frames), len(payload) // 255 + 1)
        self.assertTrue(all(pid == PID_SEGMENT and len(data) <= 256 for pid, data in frames))
        self.assertEqual(frames[0][1][:2], bytes([0x80 | (len(frames) - 1), 0xCF]))
        reasm = Pid8Reassembler()
        results = [reasm.rx(data) for _pid, data in frames]
        self.assertEqual(results[:-1], [None] * (len(frames) - 1))
        self.assertEqual(results[-1], (0xCF, payload))

    def test_tnn_capture_layout(self):
        """TEST01 -> MD1TES: 648-byte L3 frame as 3 segments (256, 256, rest)."""
        from ax25.ax25_l3.ax25Pid8 import segment
        frames = segment(0xCF, bytes(648))
        self.assertEqual([len(d) for _p, d in frames], [256, 256, 648 - 254 - 255 + 1])
        self.assertEqual([d[0] for _p, d in frames], [0x82, 0x01, 0x00])

    def test_errors(self):
        from ax25.ax25_l3.ax25Pid8 import Pid8Reassembler
        reasm = Pid8Reassembler()
        self.assertIsNone(reasm.rx(b'\x00abc'))            # following segment without first
        self.assertIsNone(reasm.rx(b'\x81\xcfabc'))
        self.assertEqual(reasm.rx(b'\x81\xccxyz'), None)   # new first: old one dropped
        self.assertEqual(reasm.rx(b'\x00!'), (0xCC, b'xyz!'))
        self.assertEqual(reasm.errors, 2)


class TestExportFilter(RoutingSimBase):
    """no_export_via: BBB keeps everything behind CCC away from AAA (test net vs. live net)."""

    def _set_filter(self, calls):
        peer_a = self.b.db.find_peer('AAA', 0)
        peer_a.no_export_via = frozenset(calls)

    def test_never_announced(self):
        self._set_filter(['CCC'])
        self.a.db.nodes.pop('CCC', None)
        for peer in self.a.db.peers:
            peer.routes.pop('CCC', None)
        self.b.db.find_peer('AAA', 0).routes.pop('CCC', None)
        run_seconds((self.a, self.b, self.c), 40)
        self.assertIsNone(self.a.db.find_node('CCC'))
        self.assertIsNotNone(self.c.db.find_node('AAA'))      # other direction unchanged

    def test_withdrawn_when_filter_set(self):
        run_seconds((self.a, self.b, self.c), 40)
        quality, _best = self.a.db.find_best('CCC', 0xFF)
        self.assertTrue(quality)
        self._set_filter(['CCC'])
        run_seconds((self.a, self.b, self.c), 40)
        quality, _best = self.a.db.find_best('CCC', 0xFF)
        self.assertFalse(quality)


class TestExportFilterConfig(unittest.TestCase):
    def test_normalize(self):
        from core.routing.config import normalize_link
        link = normalize_link(dict(call='cb0saw', typ='I', no_export_via=['test01', 'TEST01-0', 'CB0SAW', '']))
        self.assertEqual(link['no_export_via'], ['TEST01'])
        self.assertEqual(normalize_link(dict(call='X1ABC'))['no_export_via'], [])
