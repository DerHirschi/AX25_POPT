"""
Allowlist per port (DEV-Security, DEV-Security/berichte/SKIZZE_PORT_ALLOWLIST.md; KOORDINATION R39/R40): the port
asks get_security().call_allowed(port_id, call, kind, station) -> '' | 'reject' | 'ignore'
- new connection (_rx_new_conn_handler): after the block list, new links only; 'reject' DM, 'ignore' nothing;
- routing digi and L2 digi SABM (kind 'digi'): dropped either way, no DM;
- L2 -> NET/ROM bridge (kind 'sabm', no own station): 'reject' DM;
- a security without the API (older core): as before; the API raising or answering nonsense: refused (B-0318).
Here against a stand-in with the agreed signature (SECURITY>AX25-10). Calls are made up (MD<n>xxx).
"""
import logging
import types
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port
from ax25.ax25_ports.ax25Port import AX25Port

NODE = 'MD1NOD'


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class _Sec:
    """ stand-in for core/security with call_allowed (signature of SECURITY>AX25-10) """
    def __init__(self, answers=None, fail=False):
        self.answers = dict(answers or {})      # call -> verdict
        self.fail = fail
        self.asked = []

    def call_allowed(self, port_id: int, call: str, kind: str = 'sabm', station: str = '') -> str:
        self.asked.append((port_id, call, kind, station))
        if self.fail:
            raise RuntimeError('security broken (test)')
        return self.answers.get(call, '')


def _frame(user='MD9USR', to='MD2STA', flag='SABM', vias=()):
    return SimpleNamespace(
        via_calls=list(vias), addr_uid=f'{user}:{to}', ctl_byte=SimpleNamespace(flag=flag),
        to_call=SimpleNamespace(call_str=to), from_call=SimpleNamespace(call_str=user, call=user.split('-')[0]),
        get_frame_conf=lambda: dict(from_call_str=user), digi_check_and_encode=lambda call, h_bit_enc: True)


class _Base(unittest.TestCase):
    def setUp(self):
        self.sec = _Sec()
        p = mock.patch.object(ax25Port, 'get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.dm, self.warned = [], []


class TestNewConnection(_Base):
    def _port(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 3
        port.connections = {}
        port._block_incoming_conn = 0
        port._popt_handler = SimpleNamespace(ui_events=SimpleNamespace(
            publish=lambda kind, **_f: self.warned.append(1) if kind == 'port_block_hit' else None))
        port.send_DM_frame = lambda ax25_frame_cfg: self.dm.append(ax25_frame_cfg)
        port._routing_alias_target = lambda frame: ''
        port._is_tnc_station = lambda call: False
        port._report_call_blocked = lambda frame, state: None
        return port

    def _rx(self, port, frame, block=None):
        made = mock.Mock(return_value=SimpleNamespace(digi_call=''))
        with mock.patch.object(ax25Port, 'POPT_CFG') as cfg, mock.patch.object(ax25Port, 'AX25Conn', made):
            cfg.get_stationCalls_fm_port.return_value = ['MD2STA']
            cfg.get_block_list_by_id.return_value = dict(block or {})
            handled = port._rx_new_conn_handler(frame)
        return handled, made

    def test_allowed_connects(self):
        port = self._port()
        handled, made = self._rx(port, _frame())
        self.assertTrue(handled)
        made.assert_called_once()
        self.assertEqual(self.sec.asked, [(3, 'MD9USR', 'sabm', 'MD2STA')])
        self.assertEqual((self.dm, self.warned), ([], []))

    def test_reject_sends_dm(self):
        self.sec.answers['MD9USR-2'] = 'reject'
        port = self._port()
        handled, made = self._rx(port, _frame('MD9USR-2'))
        self.assertTrue(handled)
        made.assert_not_called()
        self.assertEqual(len(self.dm), 1)
        self.assertEqual(len(self.warned), 1)
        self.assertEqual(port.connections, {})

    def test_ignore_sends_nothing(self):
        self.sec.answers['MD9USR'] = 'ignore'
        handled, made = self._rx(self._port(), _frame())
        self.assertTrue(handled)
        made.assert_not_called()
        self.assertEqual(self.dm, [])
        self.assertEqual(len(self.warned), 1)

    def test_block_list_first(self):
        """ a blocked call is handled by the block list; the allowlist is not asked """
        self.sec.answers['MD9USR'] = 'ignore'
        handled, _made = self._rx(self._port(), _frame(), block={'MD9USR': 2})
        self.assertTrue(handled)
        self.assertEqual(self.sec.asked, [])
        self.assertEqual(len(self.dm), 1)

    def test_running_link_not_asked(self):
        """ a SABM of a link that exists (link reset) is no new connection: the list does not cut it """
        self.sec.answers['MD9USR'] = 'reject'
        port = self._port()
        frame = _frame()
        port.connections[str(frame.addr_uid)] = object()
        self._rx(port, frame)
        self.assertEqual(self.sec.asked, [])
        self.assertEqual(self.dm, [])

    def test_only_connects_ask(self):
        """ KOORDINATION B2 (live corpus: XID without end from one station): an XID, RR or I of no link is no
        connect; the list is not asked, no DM from it. The XID goes to the new link object (S1, its answer B5);
        GCV-54: RR, I, UI of no link (without P) build no link object any more, the port drops them """
        self.sec.answers['MD9USR'] = 'reject'
        for flag in ('XID', 'RR', 'I', 'UI'):
            with self.subTest(flag=flag):
                handled, made = self._rx(self._port(), _frame(flag=flag))
                if flag == 'XID':
                    made.assert_called_once()
                else:
                    self.assertTrue(handled)
                    made.assert_not_called()
        self.assertEqual(self.sec.asked, [])
        self.assertEqual(self.dm, [])
        handled, made = self._rx(self._port(), _frame(flag='SABME'))
        made.assert_not_called()
        self.assertEqual(len(self.dm), 1)

    def _first_then_sabm(self, user, first):
        """ first frame of no link, then SABM of the same address through the normal RX order """
        port = self._port()
        conn = SimpleNamespace(digi_call='', rx=[], states=[], t1_stop=[])
        conn.handle_rx = lambda ax25_frame: conn.rx.append(ax25_frame.ctl_byte.flag)
        conn.change_l3_state = conn.states.append
        conn.set_T1 = lambda stop=False: conn.t1_stop.append(stop)
        made = mock.Mock(return_value=conn)
        with mock.patch.object(ax25Port, 'POPT_CFG') as cfg, mock.patch.object(ax25Port, 'AX25Conn', made):
            cfg.get_stationCalls_fm_port.return_value = ['MD2STA']
            cfg.get_block_list_by_id.return_value = {}
            for frame in (_frame(user, flag=first), _frame(user, flag='SABM')):
                if not port._rx_conn_handler(frame):
                    port._rx_new_conn_handler(frame)
        return port, conn, made

    def test_first_frame_before_sabm_does_not_pass_the_list(self):
        """ SECURITY>AX25-15 (MUSS): RR/XID/I without P first, then SABM: the list is asked at the SABM; a call
            not on it gets DM and no link (state 0, the object is cleaned up), the SABM does not reach S1 """
        self.sec.answers['MD9USR'] = 'reject'
        for first in ('RR', 'XID', 'I'):
            with self.subTest(first=first):
                self.dm.clear()
                self.sec.asked.clear()
                port, conn, made = self._first_then_sabm('MD9USR', first)
                self.assertEqual(self.sec.asked, [(3, 'MD9USR', 'sabm', 'MD2STA')])
                self.assertEqual(len(self.dm), 1)
                if first == 'XID':
                    made.assert_called_once()
                    self.assertEqual((conn.rx, conn.states, conn.t1_stop), ([], [0], [True]))
                else:
                    # GCV-54: the RR/I of no link built no link object, the SABM is a new connect: refused by
                    # the list before any link object exists (DM, nothing made)
                    made.assert_not_called()
                    self.assertEqual((conn.rx, conn.states), ([], []))
        self.sec.answers['MD9USR'] = 'ignore'
        self.dm.clear()
        port, conn, made = self._first_then_sabm('MD9USR', 'RR')
        made.assert_not_called()
        self.assertEqual((self.dm, conn.rx, conn.states), ([], [], []))
        port, conn, made = self._first_then_sabm('MD9USR', 'XID')
        self.assertEqual((self.dm, conn.rx, conn.states), ([], [], [0]))

    def test_listed_call_xid_then_sabm_connects(self):
        port, conn, made = self._first_then_sabm('MD8OK', 'XID')
        self.assertEqual(self.sec.asked, [(3, 'MD8OK', 'sabm', 'MD2STA')])
        self.assertEqual((self.dm, conn.rx, conn.states), ([], ['SABM'], []))
        self.assertIsNone(conn._allow_station)                  # asked once: a later SABM (link reset) is not
        port._rx_conn_handler(_frame('MD8OK', flag='SABM'))
        self.assertEqual((len(self.sec.asked), conn.rx), (1, ['SABM', 'SABM']))

    def test_alias_target_is_the_station(self):
        port = self._port()
        port._routing_alias_target = lambda frame: 'MD2STA-1'
        self._rx(port, _frame(to='MDALIAS'))
        self.assertEqual(self.sec.asked[0][3], 'MD2STA-1')

    def test_security_raises_refused(self):
        self.sec.fail = True
        handled, made = self._rx(self._port(), _frame())
        self.assertTrue(handled)
        made.assert_not_called()
        self.assertEqual(len(self.dm), 1)

    def test_unknown_answer_refused(self):
        self.sec.answers['MD9USR'] = 'maybe'
        handled, made = self._rx(self._port(), _frame())
        made.assert_not_called()
        self.assertEqual(len(self.dm), 1)

    def test_older_security_without_api(self):
        self.sec = SimpleNamespace()
        handled, made = self._rx(self._port(), _frame())
        made.assert_called_once()


def _via(call, repeated=False):
    return SimpleNamespace(call_str=call, c_bit=repeated)


class TestRoutingWays(_Base):
    """ routing digi and L2 -> NET/ROM bridge; same stand-in port as tests/test_routing_l4_blocked.py """

    def setUp(self):
        super().setUp()
        self.engine = SimpleNamespace(enabled=True, node_call=NODE,
                                      digi_route=mock.Mock(return_value=dict(call='DEST', port_id=1,
                                                                             digis=['MD2NBR'], axip=('', 0))),
                                      l4_target=mock.Mock(return_value='MD4DST'), l2_uplink_to_l4=mock.Mock())
        self.port = SimpleNamespace(
            _popt_handler=SimpleNamespace(get_routing_engine=lambda: self.engine,
                                          ui_events=SimpleNamespace(
                                              publish=lambda kind, **_f: self.warned.append(1) if kind == 'port_block_hit' else None)),
            _digi_connections={}, connections={}, port_id=1, _block_incoming_conn=False, _logTag='test: ',
            send_DM_frame=lambda ax25_frame_cfg: self.dm.append(ax25_frame_cfg),
            _report_call_blocked=lambda frame, state: None)
        for name in ('_rx_routing_l4', '_routing_call_blocked', '_routing_node_unconfigured'):
            setattr(self.port, name, types.MethodType(getattr(AX25Port, name), self.port))
        for name, value in (('get_digi_is_enabled', False), ('get_stationCalls_fm_port', []),
                            ('get_block_list_by_id', {}), ('get_stat_CFG_fm_call', {'stat_parm_Call': NODE})):
            p = mock.patch.object(ax25Port.POPT_CFG, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch('UserDB.rights_manager.is_blocked', return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def bridge(self, user):
        self.engine.digi_route.return_value = None
        with mock.patch.object(ax25Port, 'AX25Conn', mock.Mock(return_value=SimpleNamespace(digi_call=''))):
            return AX25Port._rx_routing_digi(self.port, _frame(user, to='MD4DST', vias=[_via(NODE)]))

    def digi(self, user):
        made = mock.Mock()
        with mock.patch.object(ax25Port, 'AX25DigiConnection', made):
            AX25Port._rx_routing_digi(self.port, _frame(user, to='MD4DST', vias=[_via(NODE), _via('MD2NBR')]))
        return made

    def test_bridge_allowed(self):
        self.assertTrue(self.bridge('MD9USR'))
        self.engine.l2_uplink_to_l4.assert_called_once()
        self.assertEqual(self.sec.asked, [(1, 'MD9USR', 'sabm', NODE)])     # SECURITY>AX25-12 SOLL-1

    def test_bridge_reject_dm(self):
        self.sec.answers['MD9USR'] = 'reject'
        self.assertTrue(self.bridge('MD9USR'))
        self.engine.l2_uplink_to_l4.assert_not_called()
        self.assertEqual(len(self.dm), 1)
        self.assertEqual(len(self.warned), 1)

    def test_bridge_ignore(self):
        self.sec.answers['MD9USR'] = 'ignore'
        self.assertTrue(self.bridge('MD9USR'))
        self.engine.l2_uplink_to_l4.assert_not_called()
        self.assertEqual(self.dm, [])

    def test_bridge_security_raises(self):
        self.sec.fail = True
        self.assertTrue(self.bridge('MD9USR'))
        self.engine.l2_uplink_to_l4.assert_not_called()
        self.assertEqual(len(self.dm), 1)

    def test_routing_digi_asks_without_station(self):
        self.digi('MD9USR')
        self.assertEqual(self.sec.asked[-1][3], '')

    def test_routing_digi(self):
        made = self.digi('MD9USR')
        made.assert_called_once()
        self.assertEqual(self.sec.asked[-1][2], 'digi')
        for verdict in ('reject', 'ignore'):
            with self.subTest(verdict=verdict):
                self.sec.answers['MD8OTH'] = verdict
                self.dm.clear()
                made = self.digi('MD8OTH')
                made.assert_not_called()
                self.assertEqual(self.dm, [])          # digi: never a DM

    def test_routing_digi_security_raises(self):
        self.sec.fail = True
        self.digi('MD9USR').assert_not_called()
        self.assertEqual(self.dm, [])


class TestL2Digi(_Base):
    """ L2 digi (_digi_blocked): only SABM/SABME ask the list, kind 'digi' """

    def _blocked(self, flag):
        port = SimpleNamespace(port_id=2, _logTag='test: ', send_DM_frame=lambda **kw: self.dm.append(kw),
                               _report_call_blocked=lambda frame, state: None,
                               _popt_handler=SimpleNamespace(get_gui=lambda: None))
        with mock.patch.object(ax25Port.POPT_CFG, 'get_block_list_by_id', return_value={}), \
                mock.patch('UserDB.rights_manager.is_blocked', return_value=False):
            return AX25Port._digi_blocked(port, _frame(flag=flag))

    def test_sabm_asks(self):
        self.sec.answers['MD9USR'] = 'ignore'
        self.assertTrue(self._blocked('SABM'))
        self.assertTrue(self._blocked('SABME'))
        self.assertEqual([a[2] for a in self.sec.asked], ['digi', 'digi'])
        self.assertEqual(self.dm, [])

    def test_other_frames_do_not_ask(self):
        self.sec.answers['MD9USR'] = 'reject'
        for flag in ('I', 'RR', 'UI', 'DISC'):
            self.assertFalse(self._blocked(flag))
        self.assertEqual(self.sec.asked, [])

    def test_allowed_passes(self):
        self.assertFalse(self._blocked('SABM'))


if __name__ == '__main__':
    unittest.main()
