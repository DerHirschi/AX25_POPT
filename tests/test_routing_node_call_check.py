"""R37 R3 (DEV-AX25 BEFUND_L3DIGI_NODECONNECT): the engine's node call is always a PoPT station of
CLI type NODE (resolve_node_call at load). If that station is deleted or changed while routing runs,
the worker notices it within 30 s and reloads the config (engine then without node call)."""
import unittest
from unittest import mock

from core.routing import engine as E
from core.routing.engine import RoutingEngine


class _Eng:
    _check_node_call = RoutingEngine._check_node_call

    def __init__(self, node_call):
        self.node_call = node_call
        self.loads = 0

    def load_config(self):
        self.loads += 1
        self.node_call = ''


class TestNodeCallCheck(unittest.TestCase):
    def test_station_still_node(self):
        eng = _Eng('MD1NOD')
        with mock.patch.object(E, 'get_node_stations', return_value=['MD1NOD', 'MD2NOD']):
            eng._check_node_call()
        self.assertEqual(eng.loads, 0)

    def test_station_gone_reloads_once(self):
        eng = _Eng('MD1NOD')
        with mock.patch.object(E, 'get_node_stations', return_value=['MD2NOD']), \
                mock.patch.object(E, 'logger') as log:
            eng._check_node_call()
            eng._check_node_call()                  # no node call any more: nothing to do
        self.assertEqual(eng.loads, 1)
        self.assertEqual(log.warning.call_count, 1)

    def test_no_node_call(self):
        eng = _Eng('')
        with mock.patch.object(E, 'get_node_stations', side_effect=AssertionError('not asked')):
            eng._check_node_call()
        self.assertEqual(eng.loads, 0)

    def test_second_tick_calls_it_every_30_s(self):
        calls = []
        eng = mock.MagicMock()
        eng._guarded = lambda name, fnc, *a: calls.append(name)
        eng.db.peers = []
        eng.db.drop_unreachable_nodes.return_value = []
        eng._inventory_wanted = None
        eng.params = {'l3_max_lt': 25}
        for second in (29, 30, 31, 60):
            RoutingEngine._second_tick(eng, second)
        self.assertEqual(calls.count('node_call'), 2)


if __name__ == '__main__':
    unittest.main()
