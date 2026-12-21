"""
Direction of NET/ROM L4 and local link sessions (review R18, BBS login): the direction must be
set before the CLI is built. An incoming session that looks outgoing while its CLI is created
would run the BBS auto sys login (BayCom/MD5) for any caller.
The sessions are created over the real paths: engine._new_incoming_session(),
engine.start_downlink(), engine.l2_uplink_to_l4() and core.routing.local_link.connect().
requested_call (review R19 MUSS 1, like AX25Conn): the destination our side chose on an outgoing
session, '' on an incoming one; DEV-CLI's auto login compares it with to_call_str.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg.popt_config import POPT_CFG
from ax25.ax25_netrom.l4 import LINK_SETUP
from ax25.ax25_netrom.l4_session import NetRomL4Session, _DummyPRP
from ax25.ax25_netrom.local_link import LocalLinkSession
from core.routing import local_link
from core.routing.engine import RoutingEngine

USER = 'MD9USR'
STATIONS = {'MD1NOD': dict(stat_parm_cli='NODE'), 'MD2BOX': dict(stat_parm_cli='BOX')}
ROUTING = dict(local=[dict(call='MD2BOX', alias='BBS')])


class RecCLI:
    """Records the direction the session had while its CLI was built and every CLI state."""

    def __init__(self, conn):
        self.conn = conn
        self.built_incoming = conn.is_incoming_conn
        self.built_level = getattr(conn, 'fixed_rights_level', None)
        self.states = []
        self._StateManager = SimpleNamespace(state_exec=lambda: '')

    def change_cli_state(self, state=1):
        self.states.append(int(state))

    def send_output(self, text, env_vars=False):
        return

    def send_prompt(self):
        return

    def cli_exec(self, inp=b''):
        return

    def cli_cron(self):
        return


class DirectionBase(unittest.TestCase):
    def setUp(self):
        patches = [
            mock.patch.object(POPT_CFG, 'get_stat_CFGs', lambda: dict(STATIONS)),
            mock.patch.object(POPT_CFG, 'get_routing_cfg', lambda: dict(ROUTING)),
            mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', RecCLI(s))),
            mock.patch.object(NetRomL4Session, '_init_prp', lambda s: _DummyPRP()),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        # Every station has auto sys login: it must only run on our own outgoing connections.
        entry = SimpleNamespace(sys_pw_autologin=True, sys_pw='x' * 10, sys_pw_parm=[1, 10, 'SYS'],
                                last_conn=None, Name='', Language=-1)
        self.popt = mock.MagicMock()
        self.cm = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None, end_connection=lambda c: None,
                                  insert_new_connection_PH=self._insert,
                                  accept_new_connection=lambda conn: None)
        self.popt.connection_manager = self.cm
        self.popt.userDB = SimpleNamespace(get_entry=lambda c, add_new=True: entry)
        self.popt.get_gui = lambda: None
        self.log = []
        self.inserted = []
        self.eng = SimpleNamespace(
            popt=self.popt, node_call='MD1NOD', alias='POPTNO', _peer_port=lambda call: 0,
            db=SimpleNamespace(log_change=lambda *a: self.log.append(a), lock=threading.RLock()), post=lambda *a: self.log.append(a),
            l4=SimpleNamespace(request_disconnect=lambda cir: self.log.append(('disc', cir))))

    def _insert(self, new_conn, ind=1, is_service=False):
        self.inserted.append((new_conn, is_service))

    def assert_incoming(self, session):
        self.assertTrue(session.is_incoming_conn)
        self.assertTrue(session.cli.built_incoming, 'direction set only after the CLI was built')
        self.assertNotIn(6, session.cli.states, 'auto sys login on an incoming session')

    def only_session(self):
        self.assertEqual(len(self.cm.l4_sessions), 1, self.log)
        return list(self.cm.l4_sessions.values())[0]


class TestEnginePaths(DirectionBase):
    def test_incoming_circuit(self):
        cir = SimpleNamespace(user_call=USER, local_call='MD1NOD', l3node='MD3NBR', origin_node='MD3NBR')
        RoutingEngine._new_incoming_session(self.eng, cir)
        session = self.only_session()
        self.assertIs(cir.session, session)
        self.assert_incoming(session)
        self.assertEqual(session.cli.states[-1], 0)            # start_cli(): normal C-text start

    def test_downlink(self):
        cir = SimpleNamespace(state=LINK_SETUP, downlink=True, user_call=USER, index=1)
        with mock.patch.object(NetRomL4Session, 'start_downlink') as start:
            RoutingEngine.start_downlink(self.eng, cir, 'MD5LOC', [], 0, ('', 0))
        start.assert_called_once()
        self.assert_incoming(self.only_session())


class TestLocalLinkPath(DirectionBase):
    def test_target_incoming_uplink_outgoing(self):
        user = SimpleNamespace(my_call_str='MD1NOD', to_call_str=USER, port_id=0, is_link=False,
                               LINK_Connection=None, cli=None)
        uplink, err = local_link.connect(self.eng, user, 'BBS')
        self.assertEqual(err, '')
        target = uplink._wire
        self.assert_incoming(target)
        self.assertFalse(uplink.is_incoming_conn)
        self.assertFalse(uplink.cli.built_incoming)
        self.assertEqual(uplink.cli.states, [6])               # own outgoing side keeps its auto login
        self.assertEqual(target.cli.built_level, '')           # no fixed level: normal rights

    def test_guest_level_reaches_the_target_before_its_cli(self):
        user = SimpleNamespace(my_call_str='MD1NOD', to_call_str=USER, port_id=0, is_link=False,
                               LINK_Connection=None, cli=None, fixed_rights_level='telnet_guest')
        uplink, err = local_link.connect(self.eng, user, 'BBS')
        self.assertEqual(err, '')
        self.assertEqual(uplink._wire.cli.built_level, 'telnet_guest')
        self.assertEqual(uplink._wire.fixed_rights_level, 'telnet_guest')


class TestServiceChannel(DirectionBase):
    """BBS>NETROM-9 (live): like AX25Conn the CLI decides the channel. An incoming BBS forward over
    L4 (BOX CLI) goes to a service channel >= 11, never to channel 1 of the operator."""

    def _incoming(self, service_cli):
        cli_cls = type('SvcCLI', (RecCLI,), dict(service_cli=service_cli))
        with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', cli_cls(s))):
            cir = SimpleNamespace(user_call=USER, local_call='MD2BOX', l3node='MD3NBR', origin_node='MD3NBR')
            RoutingEngine._new_incoming_session(self.eng, cir)
        self.assertEqual(len(self.inserted), 1)
        return self.inserted[0]

    def test_box_cli_gets_a_service_channel(self):
        session, is_service = self._incoming(True)
        self.assertTrue(is_service)
        self.assertTrue(session._is_service_connection)

    def test_user_cli_keeps_a_normal_channel(self):
        self.assertFalse(self._incoming(False)[1])

    def test_cli_without_flag(self):
        self.assertFalse(self._incoming(None)[1])          # RecCLI-like fakes: no service_cli

    def test_local_link_target(self):
        cli_cls = type('SvcCLI', (RecCLI,), dict(service_cli=True))
        user = SimpleNamespace(my_call_str='MD1NOD', to_call_str=USER, port_id=0, is_link=False,
                               LINK_Connection=None, cli=None)
        with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', cli_cls(s))):
            uplink, err = local_link.connect(self.eng, user, 'BBS')
        self.assertEqual(err, '')
        self.assertEqual([(c, s) for c, s in self.inserted], [(uplink._wire, True)])

    def test_real_channel_manager(self):
        """The real insert_new_connection_PH puts it at SERVICE_CH_START or above."""
        from cfg.constant import SERVICE_CH_START
        from core.connection_manager import ConnectionManager
        cm = ConnectionManager.__new__(ConnectionManager)
        cm.get_all_connections = lambda: {}
        cm._gui = lambda: None
        conn = SimpleNamespace(ch_index=0)
        ConnectionManager.insert_new_connection_PH(cm, conn, ind=1, is_service=True)
        self.assertGreaterEqual(conn.ch_index, SERVICE_CH_START)


class TestConstructor(DirectionBase):
    def test_fixed_rights_level(self):
        self.assertEqual(NetRomL4Session(self.popt, USER, 'MD1NOD', port_id=0).fixed_rights_level, '')
        s = NetRomL4Session(self.popt, USER, 'MD1NOD', port_id=0, incoming=True,
                            fixed_rights_level='telnet_guest')
        self.assertEqual(s.cli.built_level, 'telnet_guest')     # set before the CLI was built
        s = LocalLinkSession(self.popt, USER, 'MD1NOD', port_id=0, incoming=True, fixed_rights_level=None)
        self.assertEqual(s.fixed_rights_level, '')

    def test_default_is_outgoing(self):
        s = NetRomL4Session(self.popt, USER, 'MD1NOD', port_id=0)
        self.assertFalse(s.is_incoming_conn)
        self.assertEqual(s.cli.states, [6])
        s.start_cli()                                          # outgoing: no C-text start
        self.assertEqual(s.cli.states, [6])

    def test_incoming_start_never_logs_in(self):
        s = NetRomL4Session(self.popt, USER, 'MD1NOD', port_id=0, incoming=True)
        self.assertEqual(s.cli.states, [1])
        s.start_cli()
        self.assertEqual(s.cli.states, [1, 0])
        self.assert_incoming(s)


class TestRequestedCall(DirectionBase):
    def test_incoming_paths_have_none(self):
        cir = SimpleNamespace(user_call=USER, local_call='MD1NOD', l3node='MD3NBR', origin_node='MD3NBR')
        RoutingEngine._new_incoming_session(self.eng, cir)
        s = self.only_session()
        self.assertEqual(s.requested_call, '')
        self.assertFalse(s.is_requested_call())
        self.assertFalse(s.is_requested_call(USER))

    def test_downlink_has_none(self):
        cir = SimpleNamespace(state=LINK_SETUP, downlink=True, user_call=USER, index=1)
        with mock.patch.object(NetRomL4Session, 'start_downlink'):
            RoutingEngine.start_downlink(self.eng, cir, 'MD5LOC', [], 0, ('', 0))
        self.assertEqual(self.only_session().requested_call, '')

    def test_l2_uplink_keeps_the_chosen_node(self):
        queued = []
        self.eng._q = SimpleNamespace(put=queued.append)
        conn = SimpleNamespace(to_call_str=USER, port_id=0, LINK_Connection=None, is_link=False)
        RoutingEngine.l2_uplink_to_l4(self.eng, conn, 'md4dst', [])
        s = self.only_session()
        self.assertEqual(s.requested_call, 'MD4DST')
        self.assertTrue(s.is_requested_call())
        self.assertEqual(queued[0][0], 'l4_connect')

    def test_local_link(self):
        user = SimpleNamespace(my_call_str='MD1NOD', to_call_str=USER, port_id=0, is_link=False,
                               LINK_Connection=None, cli=None)
        uplink, _err = local_link.connect(self.eng, user, 'BBS')
        self.assertEqual(uplink.requested_call, 'MD2BOX')      # outgoing side: the station chosen
        self.assertEqual(uplink._wire.requested_call, '')       # target side: incoming

    def test_compare_rules(self):
        s = NetRomL4Session(self.popt, 'md2bbb', 'MD1NOD', port_id=0)
        self.assertEqual(s.requested_call, 'MD2BBB')
        self.assertTrue(s.is_requested_call())
        self.assertTrue(s.is_requested_call('md2bbb-0 '))
        self.assertFalse(s.is_requested_call('MD2BBB-1'))
        self.assertFalse(s.is_requested_call('MD3XXX'))
        s7 = NetRomL4Session(self.popt, 'MD2BBB-7', 'MD1NOD', port_id=0)
        self.assertFalse(s7.is_requested_call('MD2BBB'))
        self.assertFalse(NetRomL4Session(self.popt, USER, 'MD1NOD', port_id=0, incoming=True).is_requested_call())


if __name__ == '__main__':
    unittest.main()
