"""PRIO 63 round 3: 'seen in the net' summary for the user DB window and the CLI (core/net_inventory/seen.py).

Feed -> NetInventory -> SQLite like test_net_inventory_runtime, then the read side. Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from db_fixtures import make_memory_db
from core.net_inventory.inventory import NetInventory, register_netrom
from core.net_inventory.seen import seen_line, seen_summary, SUMMARY_KEYS
from test_net_inventory_runtime import T0, Clock, FakeEngine, FakeHandler, nr_sight


class SeenTest(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(False)
        self.engine = FakeEngine()
        self.clock = Clock()
        self.inv = NetInventory(self.db, {'enabled': True}, clock=self.clock, sleep=mock.Mock(),
                                ports=lambda: {1: 'KISS-1', 2: 'AXIP'}, own_bases=lambda: ())
        register_netrom(self.inv, FakeHandler(self.db, self.engine))

    def feed(self, *sights):
        self.engine.batches.append(dict(time=self.clock.t, src='NR', sights=list(sights), links=[]))
        self.inv.tick()

    def test_summary_and_line(self):
        self.feed(nr_sight('MD1ABC', alias='DBABC', software='INP'))
        self.clock.t += 86400
        self.feed(nr_sight('MD1ABC', ts=self.clock.t, port=2, alias='DBABC'))
        s = seen_summary(self.db, 'md1abc', now=self.clock.t + 300)
        self.assertEqual(tuple(s), SUMMARY_KEYS)
        self.assertEqual((s['call'], s['typ'], s['alias'], s['last_src'], s['last_port']),
                         ('MD1ABC', 'NODE', 'DBABC', 'NR', 2))
        self.assertEqual((s['days_seen'], s['sources'], s['ports']), (2, ['NR'], [1, 2]))
        self.assertEqual(seen_line(s, now=self.clock.t + 300), '-5 min · NODE · NR · DBABC · Port 2 · 2/7 d · 2×')

    def test_hidden_alias_only_for_the_sysop(self):
        self.feed(nr_sight('MD2ABC-7', alias='#HID'))
        self.assertEqual(seen_summary(self.db, 'MD2ABC-7', now=T0)['alias'], 'HID')
        user_view = seen_summary(self.db, 'MD2ABC-7', now=T0, sysop=False)
        self.assertEqual(user_view['alias'], '')
        self.assertNotIn('HID', seen_line(user_view, now=T0))

    def test_unknown_bad_or_broken_is_none(self):
        self.assertIsNone(seen_summary(self.db, 'MD5ZZZ', now=T0))
        self.assertIsNone(seen_summary(self.db, 'not a call'))
        self.assertIsNone(seen_summary(None, 'MD1ABC'))
        broken = mock.Mock(net_station_info=mock.Mock(side_effect=RuntimeError('db gone')))
        self.assertIsNone(seen_summary(broken, 'MD1ABC'))
        odd = mock.Mock(net_station_info=mock.Mock(return_value={'last_seen': 'x', 'days': [None, {'n': 'y'}]}))
        s = seen_summary(odd, 'MD1ABC')
        self.assertEqual((s['last_seen'], s['sightings'], s['days_seen']), (None, 0, 0))
        self.assertEqual(seen_line(s), '')
        self.assertEqual(seen_line(None), '')



class NetSeenLineTest(unittest.TestCase):
    def test_no_port_handler_or_db(self):
        from core.net_inventory.seen import net_seen_line
        self.assertEqual(net_seen_line(None, 'MD1ABC'), '---')

        class PH:
            @staticmethod
            def get_database():
                return None
        self.assertEqual(net_seen_line(PH(), 'MD1ABC', empty=''), '')


if __name__ == '__main__':
    unittest.main()
