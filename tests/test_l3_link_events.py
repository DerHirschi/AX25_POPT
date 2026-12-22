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
    conn = SimpleNamespace(l3_link=handler, l3_state_id=state, set_T3=lambda: None,
                           rx_frame_count=0)     # handle_rx counts every frame of the peer (FT, r41)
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
                                      digi_route=mock.Mock(return_value=None),
                                      l4_target=mock.Mock(return_value=''),
                                      l2_uplink_to_l4=mock.Mock())
        self.port = SimpleNamespace(
            _popt_handler=SimpleNamespace(get_routing_engine=lambda: self.engine),
            _digi_connections={}, connections={}, port_id=1, _block_incoming_conn=False, _logTag='test: ')
        self.port._rx_routing_l4 = lambda *a: ax25Port.AX25Port._rx_routing_l4(self.port, *a)
        self.port._routing_call_blocked = lambda *a, **kw: False    # block lists: test_routing_l4_blocked
        self.port._routing_node_unconfigured = lambda *a: False      # node station missing: test_ax25_node_e2e_sim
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
        self.engine.l4_target.assert_called_once_with('DEST')      # no NET/ROM node either

    def test_l2_to_netrom_bridge(self):
        """'USER > NODE via X* NODECALL' with NODE a NET/ROM node: L2 accepted, L4 circuit requested."""
        self.engine.l4_target.return_value = 'DEST'
        frame = SimpleNamespace(
            via_calls=[_via('TEST03', True), _via('MD1TES')], addr_uid='X', ctl_byte=SimpleNamespace(flag='SABM'),
            to_call=SimpleNamespace(call_str='DEST'), from_call=SimpleNamespace(call_str='USER', call='USER'),
            digi_check_and_encode=lambda call, h_bit_enc: True)
        conn = SimpleNamespace(digi_call='')
        with mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=[]), \
                mock.patch.object(ax25Port, 'AX25Conn', mock.Mock(return_value=conn)) as ax_conn:
            self.assertTrue(ax25Port.AX25Port._rx_routing_digi(self.port, frame))
        self.assertEqual(ax_conn.call_args[1]['stat_cfg_fallback'], 'MD1TES')   # no CLI, node config
        self.assertEqual(conn.digi_call, 'MD1TES')
        self.assertIs(self.port.connections['X'], conn)
        self.engine.l2_uplink_to_l4.assert_called_once_with(conn, 'DEST', ['TEST03'])

    def test_only_sabm_opens_a_routed_digi(self):
        with mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=[]):
            self.assertFalse(self._rx([_via('MD1TES')], flag='I'))
        self.engine.digi_route.assert_not_called()

    def test_failed_setup_does_not_kill_the_port(self):
        """A ConnectionError while building the routed digi (e.g. no station config) is caught."""
        self.engine.digi_route.return_value = dict(call='DEST', port_id=1, digis=['NEIGH'], axip=('', 0))
        self.port._block_incoming_conn = False
        self.port._logTag = 'test: '
        frame = SimpleNamespace(
            via_calls=[_via('MD1TES')], addr_uid='X', ctl_byte=SimpleNamespace(flag='SABM'),
            to_call=SimpleNamespace(call_str='DEST'), from_call=SimpleNamespace(call_str='USER'),
            get_frame_conf=lambda: {}, digi_check_and_encode=lambda call, h_bit_enc: True)
        broken = mock.Mock(side_effect=ConnectionError)
        with mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=[]), \
                mock.patch.object(ax25Port, 'AX25DigiConnection', broken):
            self.assertTrue(ax25Port.AX25Port._rx_routing_digi(self.port, frame))
        self.assertEqual(self.port._digi_connections, {})
        # the routed digi borrows the node call's station config
        self.assertEqual(broken.call_args[0][0]['digi_call'], 'MD1TES')
        self.assertEqual(broken.call_args[0][0]['route']['via_calls'], ['MD1TES', 'NEIGH'])

    def test_running_connection_gets_its_frames(self):
        """Follow-up frames of a connection ending here: key is the TX-direction uid."""
        conn = mock.Mock()
        frame = SimpleNamespace(
            via_calls=[_via('X1', True), _via('MD1TES')], addr_uid='USER:DEST:X1:MD1TES',
            ctl_byte=SimpleNamespace(flag='RR'), to_call=SimpleNamespace(call_str='DEST'))
        self.port.connections = {'DEST:USER:MD1TES:X1': conn}

        def enc(call, h_bit_enc):
            frame.addr_uid = 'DEST:USER:MD1TES:X1'      # encode_ax25frame() -> _build_uid(dec=False)
            return True
        frame.digi_check_and_encode = enc
        self.port._rx_conn_handler = lambda ax25_frame: ax25Port.AX25Port._rx_conn_handler(self.port, ax25_frame)
        with mock.patch.object(ax25Port.POPT_CFG, 'get_stationCalls_fm_port', return_value=[]):
            self.assertTrue(ax25Port.AX25Port._rx_routing_digi(self.port, frame))
        conn.handle_rx.assert_called_once_with(ax25_frame=frame)
        self.engine.digi_route.assert_not_called()


if __name__ == '__main__':
    unittest.main()
