"""
    DEV-Testwache R78 (audit C8, KOORDINATION>TESTWACHE-107), blind from doc/protokolle/netrom_popt_deviations.md
    3.6 / 5 and the help text of ip.limits.icmp_per_sec: ICMP errors are limited to icmp_per_sec per second
    (default 1, 0 = none, range 0-100); echo replies are no ICMP errors.
    IpService with a fake engine, the NET/ROM way caught; datagrams with TTL 1 to a routed address make
    'time exceeded'. Addresses 10.0.0.x; nothing leaves the process.
"""
import time
import unittest
from unittest import mock

import cli  # noqa: F401
from core.routing.routing_db import RoutingDB
from core.routing.ip import ip_codec as c
from core.routing.ip import ip_service
from core.routing.ip.ip_service import IpService
from core.routing.ip.ip_tables import NETROM

MY_IP, PEER_IP, FAR_IP = '10.0.0.2', '10.0.0.77', '10.0.0.150'


class _Time:
    """ the time module of ip_service with a test clock for monotonic() """
    def __init__(self, t):
        self.t = t

    def monotonic(self):
        return self.t

    def __getattr__(self, name):
        return getattr(time, name)


class IcmpRate(unittest.TestCase):
    def make(self, **limits):
        engine = mock.MagicMock()
        engine.params = {'autoipr': 1}
        engine.db = RoutingDB()
        engine.enabled = True
        svc = IpService(engine)
        svc.load_config({'ip': dict(my_ip=MY_IP, my_bits=32, limits=limits)})
        svc.routes.add(c.ip2int(PEER_IP), 32, 0, NETROM)
        svc.routes.add(c.ip2int(FAR_IP), 32, 0, NETROM)
        self.out = []
        svc.netrom = mock.Mock()
        svc.netrom.send.side_effect = lambda gw, dg: self.out.append(dg) or True
        self.addCleanup(svc.stop)
        self.clock = _Time(5000.25)
        patch = mock.patch.object(ip_service, 'time', self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.svc = svc
        return svc

    def icmp_types(self):
        types = []
        for dg in self.out:
            ihl = (dg[0] & 0x0F) * 4
            if dg[9] == c.ICMP_PTCL:
                types.append(dg[ihl])
        return types

    def errors(self):
        return sum(1 for t in self.icmp_types() if t not in (c.ICMP_ECHO_REPLY, c.ICMP_ECHO))

    def ttl1(self, n, ident=100):
        for i in range(n):
            payload = b'\x00' * 8 + bytes([i]) * 20
            dg = c.build_ip(c.IpHeader(src=c.ip2int(PEER_IP), dst=c.ip2int(FAR_IP), ttl=1, protocol=17,
                                       ident=ident + i), payload)
            self.svc.router.input(dg, NETROM, 'MD2RAD')

    def echo(self, n):
        for i in range(n):
            body = c.build_echo(c.ICMP_ECHO, 7, i, b'ping')
            dg = c.build_ip(c.IpHeader(src=c.ip2int(PEER_IP), dst=c.ip2int(MY_IP), ttl=20, protocol=c.ICMP_PTCL,
                                       ident=300 + i), body)
            self.svc.router.input(dg, NETROM, 'MD2RAD')

    def test_default_one_error_per_second(self):
        self.make()
        self.assertEqual(self.svc.limit('icmp_per_sec'), 1, 'default 1')
        self.ttl1(5)
        self.assertEqual(self.errors(), 1, '5 errors in one second: 1 ICMP out')
        self.assertIn(c.ICMP_TIME_EXCEED, self.icmp_types())
        self.clock.t += 1.0
        self.ttl1(3, ident=200)
        self.assertEqual(self.errors(), 2, 'next second: one more')

    def test_three_per_second(self):
        self.make(icmp_per_sec=3)
        self.ttl1(10)
        self.assertEqual(self.errors(), 3)
        self.clock.t += 0.5         # still the same second? whatever the window, never more than 3 + 3 in 1.5 s
        self.ttl1(10, ident=200)
        self.assertLessEqual(self.errors(), 6)
        self.clock.t += 1.0
        before = self.errors()
        self.ttl1(10, ident=400)
        self.assertEqual(self.errors() - before, 3, 'a later second: 3 again')

    def test_zero_means_none(self):
        self.make(icmp_per_sec=0)
        self.ttl1(4)
        self.clock.t += 2
        self.ttl1(4, ident=200)
        self.assertEqual(self.errors(), 0)

    def test_range_bounded_to_100(self):
        self.make(icmp_per_sec=100000)
        self.assertLessEqual(self.svc.limit('icmp_per_sec'), 100)
        self.make(icmp_per_sec=-5)
        self.assertGreaterEqual(self.svc.limit('icmp_per_sec'), 0)

    def test_echo_replies_not_limited(self):
        self.make()
        self.echo(5)
        self.assertEqual(self.icmp_types().count(c.ICMP_ECHO_REPLY), 5, 'echo replies are no ICMP errors')

    def test_errors_counted_when_limited(self):
        self.make()
        self.ttl1(4)
        limited = sum(v for k, v in self.svc.counters.items() if 'icmp' in k.lower() and 'limit' in k.lower())
        self.assertEqual(limited, 3, f'the held-back errors are counted: {self.svc.counters}')


if __name__ == '__main__':
    unittest.main()
