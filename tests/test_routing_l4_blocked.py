"""
Review L9 (DEV-Rechte BESTAND_RECHTE.md): blocked stations must not use the NET/ROM ways that
have no station CLI to check them.
- Incoming L4 circuit (CONREQ): a blocked user_call gets a choked CONACK, no session, no downlink.
- Routing digi and L2 -> NET/ROM bridge on the port: the port block list (base call) and blocked
  stations (global block list, user DB) count there like for a new L2 connection.
Calls are free inventions (MD<n>xxx).
"""
import logging
import types
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom import codec
from ax25.ax25_netrom.l4 import NetRomL4, DISCONNECTED
from ax25.ax25_ports import ax25Port
from cfg.popt_config import POPT_CFG
from core.routing import engine as engine_mod
from core.routing.engine import RoutingEngine
import UserDB.UserDBmain as userdb_main

NODE = 'MD1NOD'


class FakeUserDB:
    def __init__(self, blocked=()):
        self.blocked = set(blocked)

    def get_entry(self, call, add_new=True):
        return SimpleNamespace(blocked=True) if call in self.blocked else None


class BlockBase(unittest.TestCase):
    def setUp(self):
        self.rights = dict(block_list=['MD6BAD'])
        self.udb = FakeUserDB(blocked={'MD7UDB'})
        patches = [
            mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                              side_effect=lambda: self.rights),
            mock.patch.object(userdb_main, 'USER_DB', self.udb),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)


class TestIncomingCircuit(BlockBase):
    def setUp(self):
        super().setUp()
        self.sent, self.events = [], []
        eng = SimpleNamespace(
            enabled=True, node_call=NODE, params=dict(t_window=4, timeout=600),
            l3=SimpleNamespace(send_l4=lambda node, data, port_ok=None: self.sent.append(bytes(data)) or True),
            stat=lambda name: None, is_local_station=lambda call: call == NODE,
            downlink_route=lambda call: dict(call=call) if call == 'MD5LOC' else None,
            l4_event=lambda cir, kind, session=None: self.events.append(kind),
            db=SimpleNamespace(log_change=lambda *a: None), _l4_refused={})
        eng.accept_l4 = types.MethodType(RoutingEngine.accept_l4, eng)
        self.eng = eng
        self.l4 = NetRomL4(eng)

    def conreq(self, user, dest=NODE, idx=3, cid=7):
        data = bytearray(codec.l4_header(idx, cid, 0, 0, codec.OP_CONNECT_REQUEST))
        data.append(4)
        data += codec.encode_ax25call(user)
        data += codec.encode_ax25call('MD3ORG')
        payload = bytes(15) + bytes(data)       # L3 header (not read by l4.rx_frame) + transport
        self.l4.rx_frame(None, 'MD3ORG', dest, payload)

    def refused(self) -> bool:
        return bool(self.sent) and self.sent[-1][4] == codec.encode_opcode(codec.OP_CONNECT_ACK, choke=True)

    def test_free_caller_gets_a_session(self):
        self.conreq('MD9USR')
        self.assertEqual(self.events, ['incoming'])
        self.assertFalse(self.refused())

    def test_block_list_base_call(self):
        with self.assertLogs(engine_mod.logger, logging.INFO) as cm:
            self.conreq('MD6BAD-3')
        self.assertTrue(self.refused())
        self.assertEqual(self.events, [])
        self.assertTrue(all(c.state == DISCONNECTED and c.session is None for c in self.l4.circuits))
        self.assertIn('MD6BAD-3 > MD1NOD refused, station blocked', cm.output[0])

    def test_user_db_flag(self):
        self.conreq('MD7UDB')
        self.assertTrue(self.refused())
        self.assertEqual(self.events, [])

    def test_no_downlink_for_blocked(self):
        self.conreq('MD6BAD', dest='MD5LOC')
        self.assertTrue(self.refused())
        self.assertEqual(self.events, [])
        self.conreq('MD9USR', dest='MD5LOC', idx=4)
        self.assertEqual(self.events, ['downlink'])

    def test_refusal_logged_once(self):
        with self.assertLogs(engine_mod.logger, logging.INFO) as cm:
            self.conreq('MD6BAD', idx=1)
            self.conreq('MD6BAD', idx=2)
            engine_mod.logger.info('end')
        self.assertEqual(sum('refused' in line for line in cm.output), 1)
        self.assertEqual(sum(s[4] == self.sent[-1][4] for s in self.sent), 2)   # both refused

    def test_fail_closed(self):
        with mock.patch('UserDB.rights_manager.blocked_reason', side_effect=RuntimeError('db gone')), \
                self.assertLogs(engine_mod.logger, logging.ERROR):
            self.conreq('MD9USR')
        self.assertTrue(self.refused())
        self.assertEqual(self.events, [])


def _via(call, repeated=False):
    return SimpleNamespace(call_str=call, c_bit=repeated)


class TestPortRoutingWays(BlockBase):
    """Same fake port as tests/test_l3_link_events.py, now with the real block check."""

    def setUp(self):
        super().setUp()
        self.engine = SimpleNamespace(enabled=True, node_call=NODE,
                                      digi_route=mock.Mock(return_value=dict(call='DEST', port_id=1,
                                                                             digis=['MD2NBR'], axip=('', 0))),
                                      l4_target=mock.Mock(return_value='MD4DST'), l2_uplink_to_l4=mock.Mock())
        self.warned = []
        self.dm, self.reports = [], []
        self.port = SimpleNamespace(
            _popt_handler=SimpleNamespace(get_routing_engine=lambda: self.engine,
                                          ui_events=SimpleNamespace(
                                              publish=lambda kind, **_f: self.warned.append(1) if kind == 'port_block_hit' else None)),
            _digi_connections={}, connections={}, port_id=1, _block_incoming_conn=False, _logTag='test: ',
            send_DM_frame=lambda ax25_frame_cfg: self.dm.append(ax25_frame_cfg),
            _report_call_blocked=lambda frame, state: self.reports.append(state))
        for name in ('_rx_routing_l4', '_routing_call_blocked', '_routing_node_unconfigured'):
            setattr(self.port, name, types.MethodType(getattr(ax25Port.AX25Port, name), self.port))
        self.port_block = {}
        for target, kw in ((ax25Port.POPT_CFG, dict(get_digi_is_enabled=False)),
                           (ax25Port.POPT_CFG, dict(get_stationCalls_fm_port=[])),
                           (ax25Port.POPT_CFG, dict(get_block_list_by_id=None)),
                           (ax25Port.POPT_CFG, dict(get_stat_CFG_fm_call={'stat_parm_Call': NODE}))):
            name, value = list(kw.items())[0]
            p = mock.patch.object(target, name, return_value=value)
            m = p.start()
            self.addCleanup(p.stop)
            if name == 'get_block_list_by_id':
                m.side_effect = lambda port_id: self.port_block

    def frame(self, user, vias):
        call = user.split('-')[0]
        return SimpleNamespace(
            via_calls=vias, addr_uid='X', ctl_byte=SimpleNamespace(flag='SABM'),
            to_call=SimpleNamespace(call_str='MD4DST'), from_call=SimpleNamespace(call_str=user, call=call),
            get_frame_conf=lambda: dict(from_call_str=user), digi_check_and_encode=lambda call, h_bit_enc: True)

    def bridge(self, user):
        self.engine.digi_route.return_value = None
        conn = SimpleNamespace(digi_call='')
        with mock.patch.object(ax25Port, 'AX25Conn', mock.Mock(return_value=conn)):
            ok = ax25Port.AX25Port._rx_routing_digi(self.port, self.frame(user, [_via('MD1NOD')]))
        return ok

    def digi(self, user):
        made = mock.Mock()
        with mock.patch.object(ax25Port, 'AX25DigiConnection', made):
            ok = ax25Port.AX25Port._rx_routing_digi(self.port, self.frame(user, [_via('MD1NOD'), _via('MD2NBR')]))
        return ok, made

    def test_bridge_free(self):
        self.assertTrue(self.bridge('MD9USR'))
        self.engine.l2_uplink_to_l4.assert_called_once()
        self.assertEqual(self.dm, [])

    def test_bridge_port_block_list(self):
        self.port_block = {'MD8PBL': 1}                     # ignore
        self.assertTrue(self.bridge('MD8PBL-2'))
        self.port_block = {'MD8PBL': 2}                     # reject: DM
        self.assertTrue(self.bridge('MD8PBL'))
        self.engine.l2_uplink_to_l4.assert_not_called()
        self.assertEqual(self.connections_made(), 0)
        self.assertEqual(len(self.dm), 1)
        self.assertEqual(self.reports, [1, 2])
        self.assertEqual(len(self.warned), 2)

    def connections_made(self):
        return len(self.port.connections)

    def test_bridge_blocked_station(self):
        for user in ('MD6BAD-1', 'MD7UDB'):
            with self.subTest(user=user):
                self.dm.clear()
                self.assertTrue(self.bridge(user))
                self.assertEqual(len(self.dm), 1)
        self.engine.l2_uplink_to_l4.assert_not_called()
        self.assertEqual(self.reports, [])                  # port statistics only for the port list

    def test_digi_free(self):
        ok, made = self.digi('MD9USR')
        self.assertTrue(ok)
        made.assert_called_once()

    def test_digi_blocked_is_ignored(self):
        self.port_block = {'MD8PBL': 2}
        for user in ('MD8PBL', 'MD6BAD', 'MD7UDB-4'):
            with self.subTest(user=user):
                ok, made = self.digi(user)
                self.assertTrue(ok)
                made.assert_not_called()
        self.assertEqual(self.dm, [])                       # a digi never answers for the destination
        self.assertEqual(self.port._digi_connections, {})


if __name__ == '__main__':
    unittest.main()
