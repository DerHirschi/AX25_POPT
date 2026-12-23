"""
IP over AX.25: longest IP datagram taken from one UI frame (ip.limits.rx_max_info, default 256 like TNN,
TNN manual (ARP): "only 256 bytes info for FlexNet compatibility"; spec netrom_popt_deviations.md 3.6).
"""
import unittest

from core.routing.config import normalize_routing_cfg, getNew_routing_cfg
from core.routing.ip import ip_codec as c
from core.routing.ip.ip_config import DEFAULT_LIMITS, LIMITS_RANGE, normalize_ip_cfg
from core.routing.admin import AdminError
try:
    from test_routing_sim import RoutingSimBase                     # unittest discover -s tests
    from test_routing_ip import set_ip
except ImportError:
    from tests.test_routing_sim import RoutingSimBase
    from tests.test_routing_ip import set_ip

IP = c.ip2int


def datagram(size: int) -> bytes:
    """ICMP echo request 10.91.1.7 -> 10.91.1.1 of exactly `size` bytes."""
    data = b'x' * (size - c.IPLEN - 8)
    header = c.IpHeader(ident=1, ttl=32, protocol=c.ICMP_PTCL, src=IP('10.91.1.7'), dst=IP('10.91.1.1'))
    frame = c.build_ip(header, c.build_echo(c.ICMP_ECHO, 7, 1, data))
    assert len(frame) == size
    return frame


class RxLimitBase(RoutingSimBase):
    def setUp(self):
        super().setUp()
        set_ip(self.a, '10.91.1.1', 24)
        self.sent = []
        self.a.ip.ax25._send_ui = lambda port, dest, digis, data, pid: self.sent.append((port, dest, pid, data)) or True

    def rx_ui(self, size: int, single_frame=True):
        with self.a.db.lock:
            self.a.ip.rx_ax25(2, c.PID_IP, datagram(size), 'MD1XYZ', single_frame=single_frame)

    def taken(self) -> int:
        return self.a.ip.counters.get('ax25_rx', 0)

    def too_long(self) -> int:
        return self.a.ip.counters.get('ax25_rx_too_long', 0)

    def set_limit(self, value: int):
        with self.a.db.lock:
            self.a.ip.cfg['limits']['rx_max_info'] = value


class TestRxLimit(RxLimitBase):
    def test_default_is_256(self):
        self.assertEqual(DEFAULT_LIMITS['rx_max_info'], 256)
        self.assertEqual(self.a.ip.limit('rx_max_info'), 256)

    def test_256_bytes_taken(self):
        self.rx_ui(256)
        self.assertEqual((self.taken(), self.too_long()), (1, 0))

    def test_257_bytes_dropped_counted_and_logged(self):
        self.rx_ui(257)
        self.assertEqual((self.taken(), self.too_long()), (0, 1))
        reason, text = self.a.ip.drops[-1][1:]
        self.assertEqual(reason, 'rx_too_long')
        self.assertIn('257 > 256', text)
        self.assertIn('MD1XYZ', text)
        self.assertEqual(self.sent, [])         # no echo reply, no ICMP error

    def test_zero_means_no_limit(self):
        self.set_limit(0)
        self.rx_ui(1000)
        self.assertEqual((self.taken(), self.too_long()), (1, 0))

    def test_own_limit(self):
        self.set_limit(512)
        self.rx_ui(512)
        self.rx_ui(513)
        self.assertEqual((self.taken(), self.too_long()), (1, 1))

    def test_reassembled_datagram_on_an_interlink_not_limited(self):
        self.rx_ui(600, single_frame=False)
        self.assertEqual((self.taken(), self.too_long()), (1, 0))

    def test_old_call_without_flag_not_limited(self):
        """Foreign callers of rx_ax25 (4 arguments) keep the old behaviour."""
        with self.a.db.lock:
            self.a.ip.rx_ax25(2, c.PID_IP, datagram(600), 'MD1XYZ')
        self.assertEqual((self.taken(), self.too_long()), (1, 0))


class TestEnginePaths(RxLimitBase):
    def calls(self):
        seen = []
        self.a.ip.rx_ax25 = lambda *args, **kw: seen.append(kw.get('single_frame', False))
        return seen

    def test_ui_frame_is_single_frame(self):
        seen = self.calls()
        with self.a.db.lock:
            self.a._handle(('ip_ui', 2, c.PID_IP, dict(payload=datagram(300), from_call_str='MD1XYZ')))
        self.assertEqual(seen, [True])


class TestConfig(unittest.TestCase):
    def test_old_config_gets_default(self):
        routing = getNew_routing_cfg()
        routing['ip'] = dict(my_ip='10.91.1.1', limits=dict(arp_per_min=2))
        limits = normalize_routing_cfg(routing)['ip']['limits']
        self.assertEqual((limits['rx_max_info'], limits['arp_per_min']), (256, 2))

    def test_range_clamped(self):
        self.assertEqual(LIMITS_RANGE['rx_max_info'], (0, 4096))
        self.assertEqual(normalize_ip_cfg(dict(limits=dict(rx_max_info=99999)))['limits']['rx_max_info'], 4096)
        self.assertEqual(normalize_ip_cfg(dict(limits=dict(rx_max_info=-5)))['limits']['rx_max_info'], 0)

    def test_admin_checks_range(self):
        from core.routing.admin import RoutingAdmin
        self.assertTrue(hasattr(RoutingAdmin, 'ip_set_limits'))
        admin = RoutingAdmin.__new__(RoutingAdmin)
        with self.assertRaises(AdminError):
            admin.ip_set_limits(rx_max_info=5000)


class TestTexts(unittest.TestCase):
    def test_label_in_all_languages_and_param_doc(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING
        from core.routing.param_doc import DOC, default, value_range
        texts = STR_TABLE_ROUTING['rt_lim_rx_max_info']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all(t.strip() for t in texts))
        self.assertIn('ip.limits.rx_max_info', DOC)
        self.assertEqual((default('ip.limits.rx_max_info'), value_range('ip.limits.rx_max_info')), (256, (0, 4096)))


if __name__ == '__main__':
    unittest.main()
