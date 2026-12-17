"""AX.25 -> routing link events: SABM on an established interlink is a link reset
(TNN l2tol3() L2MLRESF), and the routing digi only reacts to frames via the node call."""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ports import ax25Port


class _Handler:
    def __init__(self):
        self.resets = 0

    def on_l3_link_reset(self, conn):
        self.resets += 1


def _conn(state: int, handler):
    conn = SimpleNamespace(l3_link=handler, l3_state_id=state, set_T3=lambda: None)
    conn._l3_state_exec = SimpleNamespace(state_rx_handle=lambda ax25_frame: None)
    conn._l3_link_reset_event = lambda: AX25Conn._l3_link_reset_event(conn)
    conn.uid = 'TEST'
    return conn


def _frame(flag: str):
    return SimpleNamespace(ctl_byte=SimpleNamespace(nr=0, ns=0, flag=flag), payload=b'',
                           pid_byte=SimpleNamespace(hex=0xF0))


class TestLinkReset(unittest.TestCase):
    def test_sabm_on_established_link(self):
        handler = _Handler()
        AX25Conn.handle_rx(_conn(5, handler), _frame('SABM'))
        self.assertEqual(handler.resets, 1)

    def test_no_reset_during_setup_or_for_other_frames(self):
        handler = _Handler()
        AX25Conn.handle_rx(_conn(2, handler), _frame('SABM'))     # link setup (UA crossed)
        AX25Conn.handle_rx(_conn(5, handler), _frame('I'))
        self.assertEqual(handler.resets, 0)

    def test_no_routing_link(self):
        AX25Conn.handle_rx(_conn(5, None), _frame('SABM'))        # plain user connection

    def test_handler_without_reset_support(self):
        AX25Conn.handle_rx(_conn(5, SimpleNamespace()), _frame('SABM'))


def _via(call, repeated=False):
    return SimpleNamespace(call_str=call, c_bit=repeated)


class TestRoutingDigiFilter(unittest.TestCase):
    """_rx_routing_digi() returns False (frame goes the old way) unless the next digi is the node call."""

    def setUp(self):
        self.engine = SimpleNamespace(enabled=True, node_call='MD1TES',
                                      digi_route=mock.Mock(return_value=None))
        self.port = SimpleNamespace(
            _popt_handler=SimpleNamespace(get_routing_engine=lambda: self.engine),
            _digi_connections={}, port_id=1)
        patcher = mock.patch.object(ax25Port.POPT_CFG, 'get_digi_is_enabled', return_value=False)
        self.digi_enabled = patcher.start()
        self.addCleanup(patcher.stop)

    def _rx(self, vias, flag='SABM'):
        frame = SimpleNamespace(via_calls=vias, addr_uid='X', ctl_byte=SimpleNamespace(flag=flag),
                                to_call=SimpleNamespace(call_str='DEST'))
        return ax25Port.AX25Port._rx_routing_digi(self.port, frame)

    def test_next_digi_not_node(self):
        self.assertFalse(self._rx([_via('OTHER'), _via('MD1TES')]))
        self.assertFalse(self._rx([_via('MD1TES', True), _via('OTHER')]))
        self.engine.digi_route.assert_not_called()

    def test_routing_disabled(self):
        self.engine.enabled = False
        self.assertFalse(self._rx([_via('MD1TES')]))

    def test_configured_popt_digi_wins(self):
        self.digi_enabled.return_value = True
        self.assertFalse(self._rx([_via('MD1TES')]))
        self.engine.digi_route.assert_not_called()

    def test_unknown_target(self):
        with mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=[]):
            self.assertFalse(self._rx([_via('MD1TES')]))
        self.engine.digi_route.assert_called_once_with('DEST')

    def test_only_sabm_opens_a_routed_digi(self):
        with mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=[]):
            self.assertFalse(self._rx([_via('MD1TES')], flag='I'))
        self.engine.digi_route.assert_not_called()


if __name__ == '__main__':
    unittest.main()
