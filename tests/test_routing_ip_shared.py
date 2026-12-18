"""INP IP announcements of the same network by several nodes (core/routing/ip/ip_inp.py)."""
import unittest
from unittest.mock import MagicMock

from core.routing.ip import ip_codec as c
from core.routing.ip.ip_service import IpService
from core.routing.ip.ip_tables import NETROM
from core.routing.routing_db import RoutingDB

NET = c.ip2int('192.168.24.0')


def make_service(autoipr=1):
    engine = MagicMock()
    engine.params = {'autoipr': autoipr}
    engine.db = RoutingDB()
    svc = IpService(engine)
    svc.my_ip, svc.my_bits = c.ip2int('172.25.255.1'), 24
    return svc


class TestSharedNetwork(unittest.TestCase):
    def setUp(self):
        self.svc = make_service()

    def route(self):
        return self.svc.routes.find_exact(NET, 24)

    def ann(self):
        return {a['call']: a for a in self.svc.inp.snapshot()}

    def changes(self):
        return [text for _t, kind, text in self.svc.engine.db.changes if kind == 'ip']

    def test_first_announcer_keeps_route(self):
        for call in ('DNO533', 'CT0DIG', 'CB0CBS'):
            self.svc.node_ip(call, '192.168.24.0/24')
        self.assertEqual(self.route().source, 'DNO533')
        self.assertEqual(self.svc.arp.find(NET, NETROM).call, 'DNO533')
        ann = self.ann()
        self.assertTrue(ann['DNO533']['used'])
        self.assertTrue(ann['CT0DIG']['standby'])
        self.assertIn('route via DNO533', ann['CB0CBS']['reason'])
        self.assertEqual(ann['DNO533']['shared_with'], ['CB0CBS', 'CT0DIG'])
        self.assertEqual(self.svc.counters['inp_ip_shared'], 2)

    def test_repeated_broadcasts_do_not_count_again(self):
        for _ in range(5):
            for call in ('DNO533', 'CT0DIG'):
                self.svc.node_ip(call, '192.168.24.0/24')
        self.assertEqual(self.route().source, 'DNO533')
        self.assertEqual(self.svc.counters['inp_ip_shared'], 1)
        self.assertEqual(sum('also announced by' in t for t in self.changes()), 1)

    def test_holder_lost_standby_takes_over(self):
        for call in ('DNO533', 'CT0DIG', 'CB0CBS'):
            self.svc.node_ip(call, '192.168.24.0/24')
        self.svc.inp.node_removed('DNO533')
        self.assertEqual(self.route().source, 'CB0CBS')         # next standby, sorted by call
        self.assertEqual(self.svc.arp.find(NET, NETROM).call, 'CB0CBS')
        self.assertTrue(self.ann()['CT0DIG']['standby'])
        self.assertEqual(self.svc.counters['inp_ip_takeover'], 1)
        self.assertTrue(any('now via CB0CBS' in t for t in self.changes()))

    def test_standby_lost_keeps_route(self):
        """TNN would drop 192.168.24.0/24 here although DNO533 still announces it."""
        for call in ('DNO533', 'CT0DIG'):
            self.svc.node_ip(call, '192.168.24.0/24')
        self.svc.inp.node_removed('CT0DIG')
        self.assertEqual(self.route().source, 'DNO533')
        self.assertEqual(self.svc.arp.find(NET, NETROM).call, 'DNO533')
        self.assertTrue(any('CT0DIG lost' in t and 'was not used' in t for t in self.changes()))

    def test_holder_withdraws_or_changes(self):
        for call in ('DNO533', 'CT0DIG'):
            self.svc.node_ip(call, '192.168.24.0/24')
        self.svc.node_ip('DNO533', '')
        self.assertEqual(self.route().source, 'CT0DIG')
        self.svc.node_ip('DNO533', '192.168.24.0/24')          # comes back: standby now
        self.assertEqual(self.route().source, 'CT0DIG')
        self.assertTrue(self.ann()['DNO533']['standby'])
        self.svc.node_ip('CT0DIG', '10.10.10.1/24')             # holder moves to another net
        self.assertEqual(self.route().source, 'DNO533')
        self.assertEqual(self.svc.routes.find_exact(c.ip2int('10.10.10.0'), 24).source, 'CT0DIG')

    def test_different_prefix_lengths_are_separate(self):
        self.svc.node_ip('DNO533', '192.168.24.0/24')
        self.svc.node_ip('DAB563-9', '192.168.24.0/27')
        self.assertEqual(self.route().source, 'DNO533')
        self.assertEqual(self.svc.routes.find_exact(NET, 27).source, 'DAB563-9')
        self.assertFalse(self.ann()['DAB563-9']['standby'])

    def test_manual_route_is_not_removed(self):
        self.svc.routes.add(NET, 24, gateway=c.ip2int('172.25.255.9'), iface=NETROM)
        self.svc.node_ip('DNO533', '192.168.24.0/24')
        self.svc.inp.node_removed('DNO533')
        self.assertIsNotNone(self.route())

    def test_reapply_all_rebuilds(self):
        self.svc.my_ip = 0
        for call in ('DNO533', 'CT0DIG'):
            self.svc.node_ip(call, '192.168.24.0/24')
        self.assertIsNone(self.route())
        self.svc.my_ip = c.ip2int('172.25.255.1')
        self.svc.inp.reapply_all()
        self.assertEqual(self.route().source, 'DNO533')
        self.assertTrue(self.ann()['CT0DIG']['standby'])

    def test_autoipr_rejection_still_wins(self):
        svc = make_service(autoipr=2)
        svc.node_ip('DNO533', '192.168.24.0/24')
        svc.node_ip('CT0DIG', '192.168.24.0/24')
        ann = {a['call']: a for a in svc.inp.snapshot()}
        self.assertEqual(ann['CT0DIG']['reason'], 'host byte 0/255')
        self.assertFalse(ann['CT0DIG']['standby'])
        self.assertEqual(ann['CT0DIG']['shared_with'], ['DNO533'])
        self.assertIsNone(svc.routes.find_exact(NET, 24))


if __name__ == '__main__':
    unittest.main()
