"""Incoming L2 connect to the routing alias (TNN istome(): alias with any SSID)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_ports import ax25Port


def _frame(call):
    return SimpleNamespace(to_call=SimpleNamespace(call=call))


def _port(engine):
    return SimpleNamespace(port_id=0, _popt_handler=SimpleNamespace(get_routing_engine=lambda: engine))


class TestAliasTarget(unittest.TestCase):
    def setUp(self):
        self.engine = SimpleNamespace(enabled=True, alias='POPTNO', node_call='MD1TES')
        patcher = mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=['MD1TES'])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.target = ax25Port.AX25Port._routing_alias_target

    def test_alias_any_ssid(self):
        self.assertEqual(self.target(_port(self.engine), _frame('POPTNO')), 'MD1TES')
        self.assertEqual(self.target(_port(self.engine), _frame('poptno')), 'MD1TES')

    def test_other_call(self):
        self.assertEqual(self.target(_port(self.engine), _frame('OTHER')), '')

    def test_routing_off_or_node_not_on_port(self):
        self.engine.enabled = False
        self.assertEqual(self.target(_port(self.engine), _frame('POPTNO')), '')
        self.engine.enabled = True
        with mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=['MD2BOX']):
            self.assertEqual(self.target(_port(self.engine), _frame('POPTNO')), '')
        self.assertEqual(self.target(_port(None), _frame('POPTNO')), '')


if __name__ == '__main__':
    unittest.main()
