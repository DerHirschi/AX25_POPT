"""
IP over AX.25: datagrams longer than ip.limits.ax25_mtu (factory 256) are fragmented before they go out on an AX.25
port (RFC 791), with DF set ICMP 'fragmentation needed' goes back (IP-RX1, Testwache 22.12.; spec
netrom_popt_deviations.md 3.6). Peers (PoPT rx_max_info, TNN) take only 256 bytes per UI frame by default.
Calls MD<n>xxx, addresses 10.91.x.x, invented.
"""
import unittest

from core.routing.config import normalize_routing_cfg, getNew_routing_cfg
from core.routing.ip import ip_codec as c
from core.routing.ip.ip_config import DEFAULT_LIMITS, LIMITS_RANGE
try:
    from test_routing_sim import RoutingSimBase                     # unittest discover -s tests
    from test_routing_ip import set_ip
except ImportError:
    from tests.test_routing_sim import RoutingSimBase
    from tests.test_routing_ip import set_ip

IP = c.ip2int


class FragBase(RoutingSimBase):
    def setUp(self):
        super().setUp()
        set_ip(self.a, '10.91.1.1', 24)
        self.sent = []
        self.a.ip.ax25._send_ui = lambda port, dest, digis, data, pid: self.sent.append((port, dest, pid, data)) or True
        with self.a.db.lock:
            self.a.ip.arp.add(IP('10.91.1.2'), 2, 'MD7DST')
            self.a.ip.routes.add(IP('10.91.1.2'), 32, 0, 2)
            self.a.ip.arp.add(IP('10.91.7.7'), 3, 'MD7SRC')
            self.a.ip.routes.add(IP('10.91.7.7'), 32, 0, 3)

    def set_mtu(self, value):
        with self.a.db.lock:
            self.a.ip.cfg['limits']['ax25_mtu'] = value

    def forward(self, size, df=False):
        """datagram from 10.91.7.7 (port 3) to 10.91.1.2 (port 2), A forwards it"""
        header = c.IpHeader(ident=55, ttl=32, df=df, protocol=c.ICMP_PTCL, src=IP('10.91.7.7'), dst=IP('10.91.1.2'))
        datagram = c.build_ip(header, c.build_echo(c.ICMP_ECHO, 5, 1, b'z' * (size - c.IPLEN - 8)))
        assert len(datagram) == size
        with self.a.db.lock:
            self.a.ip.rx_ax25(3, c.PID_IP, datagram, 'MD7SRC')       # as from an interlink (not limited)
        return datagram

    def frames(self, port):
        return [s[3] for s in self.sent if s[0] == port and s[2] == c.PID_IP]


def reassemble(frames):
    parts = sorted((c.parse_ip(f) for f in frames), key=lambda hp: hp[0].offset)
    data = b''.join(p for _h, p in parts)
    return parts, data


class TestFragmentOnAx25(FragBase):
    def test_default_mtu_256(self):
        self.assertEqual(DEFAULT_LIMITS['ax25_mtu'], 256)
        self.assertEqual(LIMITS_RANGE['ax25_mtu'], (0, 4096))

    def test_long_datagram_fragmented_to_256(self):
        datagram = self.forward(600)
        frames = self.frames(2)
        self.assertGreater(len(frames), 1)
        self.assertLessEqual(max(len(f) for f in frames), 256)
        parts, data = reassemble(frames)
        self.assertEqual(data, c.parse_ip(datagram)[1])                     # payload complete and in order
        self.assertEqual([h.mf for h, _p in parts], [True] * (len(parts) - 1) + [False])
        self.assertTrue(all(h.ident == 55 for h, _p in parts))
        self.assertTrue(all(h.offset % 8 == 0 for h, _p in parts))
        self.assertGreater(self.a.ip.mib['ipFragCreates'], 0)

    def test_256_bytes_one_frame(self):
        self.forward(256)
        self.assertEqual([len(f) for f in self.frames(2)], [256])

    def test_df_gives_icmp_fragmentation_needed(self):
        self.forward(600, df=True)
        self.assertEqual(self.frames(2), [])
        back = self.frames(3)
        self.assertEqual(len(back), 1)
        header, payload = c.parse_ip(back[0])
        self.assertEqual((header.src, header.dst), (IP('10.91.1.1'), IP('10.91.7.7')))
        icmp = c.parse_icmp(payload)
        self.assertEqual((icmp['type'], icmp['code']), (c.ICMP_DEST_UNREACH, c.ICMP_FRAG_NEEDED))
        self.assertEqual(payload[6:8], bytes([1, 0]))                     # next-hop MTU 256 (RFC 1191)
        self.assertEqual(self.a.ip.mib['ipFragFails'], 1)

    def test_zero_keeps_one_frame(self):
        self.set_mtu(0)
        self.forward(600)
        self.assertEqual([len(f) for f in self.frames(2)], [600])

    def test_own_mtu_and_minimum(self):
        self.set_mtu(512)
        self.forward(600)
        self.assertLessEqual(max(len(f) for f in self.frames(2)), 512)
        self.assertEqual(len(self.frames(2)), 2)
        self.sent.clear()
        self.set_mtu(20)                                                  # below RFC 791's 68: counts as 68
        self.forward(300)
        self.assertLessEqual(max(len(f) for f in self.frames(2)), 68)
        self.assertGreater(len(self.frames(2)), 4)

    def test_own_datagram_fragmented_too(self):
        with self.a.db.lock:
            self.a.ip.router.send(self.a.ip.my_ip, IP('10.91.1.2'), c.ICMP_PTCL,
                                  c.build_echo(c.ICMP_ECHO, 9, 1, b'y' * 500))
        frames = self.frames(2)
        self.assertGreater(len(frames), 1)
        self.assertLessEqual(max(len(f) for f in frames), 256)


class TestFragmentOptions(unittest.TestCase):
    """RFC 791 3.1: the first fragment keeps all options, later ones only those with the copy bit"""
    def parts(self, options):
        header = c.IpHeader(ident=3, ttl=32, protocol=c.ICMP_PTCL, src=IP('10.91.7.7'), dst=IP('10.91.1.2'),
                            options=options)
        return [c.parse_ip(f)[0] for f in c.fragment(header, b'q' * 500, 256)]

    def test_record_route_only_in_first(self):
        rr = bytes([7, 7, 4, 0, 0, 0, 0, 0])                           # record route (no copy bit) + EOL
        parts = self.parts(rr)
        self.assertEqual(parts[0].options, rr)
        self.assertTrue(all(h.options == b'' for h in parts[1:]))

    def test_copied_option_in_every_fragment(self):
        sec = bytes([0x82, 4, 0, 0])                                   # copy bit set (security class)
        rr = bytes([7, 7, 4, 0, 0, 0, 0, 0])
        parts = self.parts(sec + rr)
        self.assertEqual(parts[0].options, sec + rr)
        self.assertTrue(all(h.options == sec for h in parts[1:]))
        self.assertTrue(all(len(c.build_ip(h, b'')) <= 256 for h in parts))


class TestConfig(unittest.TestCase):
    def test_old_config_gets_default(self):
        routing = getNew_routing_cfg()
        routing['ip'] = dict(my_ip='10.91.1.1', limits=dict(rx_max_info=300))
        limits = normalize_routing_cfg(routing)['ip']['limits']
        self.assertEqual((limits['ax25_mtu'], limits['rx_max_info']), (256, 300))

    def test_texts(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING
        from core.routing.param_doc import DOC, default, value_range
        self.assertEqual(len([t for t in STR_TABLE_ROUTING['rt_lim_ax25_mtu'] if t.strip()]), 11)
        self.assertIn('ip.limits.ax25_mtu', DOC)
        self.assertEqual((default('ip.limits.ax25_mtu'), value_range('ip.limits.ax25_mtu')), (256, (0, 4096)))


if __name__ == '__main__':
    unittest.main()
