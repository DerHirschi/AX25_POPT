"""
R41 3a/3d (live capture 22.12., fbb_fwd_live_anon_2212 'funk'): a link over 'MD9DIG,MD9DIG' sent every frame twice
over the same digi. Outgoing: build_new_connection refuses a path with a digi twice (also with our own node in
front of a link). Incoming: the link is taken (the peer chose the path), one WARNING per link.
Calls made up (MD<n>xxx).
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25_path import duplicate_digi, norm_digi
from ax25.ax25_ports import ax25Port
from ax25.ax25_ports.ax25Port import AX25Port
from cfg.logger_config import logger
from tests.log_assert import assert_no_logs


class TestDuplicateDigi(unittest.TestCase):
    def test_cases(self):
        for path, dup in (([], ''), (None, ''), (['MD9DIG'], ''), (['MD9DIG', 'MD9DIG'], 'MD9DIG'),
                          (['MD9DIG*', 'md9dig'], 'MD9DIG'), (['MD9DIG-0', 'MD9DIG'], 'MD9DIG'),
                          (['MD9DIG', 'MD9DIG-1'], ''), (['MD1AAA-2', 'MD9DIG', 'MD1AAA-2'], 'MD1AAA-2'),
                          (['MD1AAA', 'MD9DIG', 'MD9DIG-3', 'MD9DIG-3'], 'MD9DIG-3'),
                          ([SimpleNamespace(call_str='MD9DIG'), SimpleNamespace(call_str='MD9DIG')], 'MD9DIG'),
                          (['', ''], '')):
            with self.subTest(path=path):
                self.assertEqual(duplicate_digi(path), dup)

    def test_norm(self):
        self.assertEqual(norm_digi(' md2abc-0* '), 'MD2ABC')
        self.assertEqual(norm_digi('MD2ABC-10'), 'MD2ABC-10')


class TestOutgoing(unittest.TestCase):
    def _port(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 2
        port._new_connection = mock.Mock(return_value='conn')
        return port

    def test_path_with_link_node(self):
        link = SimpleNamespace(port_id=2, my_call='MD1NOD', my_call_str='MD1NOD')
        self.assertEqual(AX25Port.outgoing_path(link, ['MD9DIG']), ['MD1NOD-2', 'MD9DIG'])
        self.assertEqual(AX25Port.outgoing_path(SimpleNamespace(port_id=0, my_call='MD1NOD', my_call_str='MD1NOD-5'),
                                                []), ['MD1NOD-5'])
        self.assertEqual(AX25Port.outgoing_path(None, ['MD9DIG']), ['MD9DIG'])
        self.assertEqual(AX25Port.outgoing_path(None, None), [])

    def test_refused(self):
        port = self._port()
        with self.assertLogs(logger, 'WARNING') as cm:
            self.assertFalse(port.build_new_connection('MD1CCC', 'MD1DDD', ['MD9DIG', 'MD9DIG']))
        port._new_connection.assert_not_called()
        self.assertIn('MD9DIG twice', cm.output[0])

    def test_own_node_again_behind_a_link(self):
        port = self._port()
        link = SimpleNamespace(port_id=2, my_call='MD1NOD', my_call_str='MD1NOD')
        with self.assertLogs(logger, 'WARNING'):
            self.assertFalse(port.build_new_connection('MD1USR', 'MD1DDD', ['MD1NOD-2'], link_conn=link))
        port._new_connection.assert_not_called()

    def test_clean_path_unchanged(self):
        port = self._port()
        self.assertEqual(port.build_new_connection('MD1CCC', 'MD1DDD', ['MD9DIG', 'MD9DIG-1']), 'conn')
        frame = port._new_connection.call_args.kwargs['ax25_frame']
        self.assertEqual([c.call_str for c in frame.via_calls], ['MD9DIG', 'MD9DIG-1'])


class TestIncoming(unittest.TestCase):
    def _rx(self, vias):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 2
        port.connections = {}
        port._block_incoming_conn = 0
        port._popt_handler = SimpleNamespace(get_gui=lambda: None)
        port._routing_alias_target = lambda frame: ''
        port._is_tnc_station = lambda call: False
        port._call_allowed = lambda *a: ''
        frame = SimpleNamespace(
            via_calls=[SimpleNamespace(call_str=v) for v in vias], addr_uid='MD1CCC:MD1DDD',
            ctl_byte=SimpleNamespace(flag='SABM'), axip_add=('', 0),
            to_call=SimpleNamespace(call_str='MD1DDD'), from_call=SimpleNamespace(call_str='MD1CCC', call='MD1CCC'))
        made = mock.Mock(return_value=SimpleNamespace(digi_call=''))
        with mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=['MD1DDD']), \
                mock.patch.object(ax25Port.POPT_CFG, 'get_block_list_by_id', return_value={}), \
                mock.patch.object(ax25Port, 'AX25Conn', made):
            self.assertTrue(port._rx_new_conn_handler(frame))
        made.assert_called_once()

    def test_taken_with_one_warning(self):
        with self.assertLogs(logger, 'WARNING') as cm:
            self._rx(['MD9DIG', 'MD8XYZ', 'MD9DIG'])
        self.assertEqual(len(cm.output), 1)
        self.assertIn('repeats digi MD9DIG', cm.output[0])

    def test_twice_in_a_row_debug_only(self):
        # R42 (DEV-Koordination, capture 22.12.): 'MD1NOD*,MD1NOD*' is how TNN builds its onward paths
        with assert_no_logs(self, logger, level='INFO'):
            self._rx(['MD9DIG', 'MD9DIG'])
        with self.assertLogs(logger, 'DEBUG') as cm:
            self._rx(['MD9DIG', 'MD9DIG'])
        self.assertEqual(len(cm.output), 1)
        self.assertIn('same digi MD9DIG twice in a row', cm.output[0])

    def test_in_a_row_and_again_later_warns(self):
        with self.assertLogs(logger, 'WARNING') as cm:
            self._rx(['MD9DIG', 'MD9DIG', 'MD8XYZ', 'MD9DIG'])
        self.assertEqual(len(cm.output), 1)
        self.assertIn('repeats digi MD9DIG', cm.output[0])

    def test_clean_path_quiet(self):
        with mock.patch.object(logger, 'warning') as warn:
            self._rx(['MD9DIG'])
        warn.assert_not_called()


if __name__ == '__main__':
    logging.basicConfig()
    unittest.main()
