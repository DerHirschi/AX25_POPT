"""
L3 (TELNET-16): the guest status of a telnet login is bound to the connection and travels with
the user - over local links (node 'BBS', sysop alias 'C <station>'), into PRP function rights
and the converse host link check. A guest never gets the rights of the call it claims.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from UserDB.rights_manager import fixed_rights_level, PRPRightsManager, TELNET_GUEST_LEVEL
from tests import test_routing_local_link as _ll
from tests.test_converse_links import Clock, Wire, station, cfg, link_cfg, FakeConn


class TestFixedRightsLevel(unittest.TestCase):
    def test_attribute_wins(self):
        self.assertEqual(fixed_rights_level(SimpleNamespace(fixed_rights_level='guest')), 'guest')
        self.assertEqual(fixed_rights_level(SimpleNamespace()), '')
        self.assertEqual(fixed_rights_level(None), '')

    def test_mock_connection_is_no_guest(self):
        """ MagicMock connections in other tests: no str level, no real port check -> '' """
        self.assertEqual(fixed_rights_level(MagicMock()), '')

    def test_port_check(self):
        port = SimpleNamespace(is_guest_user=lambda conn: True)
        self.assertEqual(fixed_rights_level(SimpleNamespace(own_port=port)), TELNET_GUEST_LEVEL)
        port = SimpleNamespace(is_guest_user=lambda conn: False)
        self.assertEqual(fixed_rights_level(SimpleNamespace(own_port=port)), '')

    def test_port_check_fails_safe(self):
        port = SimpleNamespace(is_guest_user=lambda conn: 1 / 0)
        self.assertEqual(fixed_rights_level(SimpleNamespace(own_port=port)), TELNET_GUEST_LEVEL)


class TestGuestOverLocalLink(_ll.TestLocalLink):
    """ Reuses the local link fixture of DEV-NetRom/DEV-CLI (only the guest tests run here). """

    def test_guest_stays_guest_over_two_hops(self):
        self.user.fixed_rights_level = TELNET_GUEST_LEVEL
        uplink, err = self.connect('BBS')                 # node CLI 'BBS' or sysop alias 'C BBS'
        self.assertEqual(err, '')
        target = self.target_of(uplink)
        self.assertEqual(target.to_call_str, _ll.USER)
        self.assertEqual(fixed_rights_level(target), TELNET_GUEST_LEVEL)
        self.run_core()
        uplink2, err = local_link_connect(self, target, 'MD3BBB')    # BBS -> next station
        self.assertEqual(err, '')
        self.assertEqual(fixed_rights_level(self.target_of(uplink2)), TELNET_GUEST_LEVEL)

    def test_normal_user_keeps_call_rights(self):
        uplink, _err = self.connect('BBS')
        self.assertEqual(fixed_rights_level(self.target_of(uplink)), '')


def local_link_connect(case, conn, dest):
    from core.routing import local_link
    return local_link.connect(case.eng, conn, dest)


def _skip_inherited(cls):
    for name in dir(_ll.TestLocalLink):
        if name.startswith('test_') and name not in cls.__dict__:
            setattr(cls, name, None)
    return cls


_skip_inherited(TestGuestOverLocalLink)


class TestPRPFunctionRights(unittest.TestCase):
    def setUp(self):
        from UserDB.UserDBmain import UserDB
        self.user_db = UserDB()
        entry = self.user_db.get_entry('MD1ADM', add_new=True)
        entry.rights = 'admin'
        self.addCleanup(self.user_db.db.pop, 'MD1ADM', None)

    def rights(self, conn):
        prp_root = SimpleNamespace(connection=conn,
                                   prp_auth=SimpleNamespace(is_authenticated=lambda call: True))
        rm = PRPRightsManager(SimpleNamespace(userDB=self.user_db), prp_root=prp_root)
        rm._send_denied_response = lambda msg: None
        return rm

    def test_guest_has_no_prp_functions(self):
        rm = self.rights(SimpleNamespace(fixed_rights_level=TELNET_GUEST_LEVEL))
        for fnc in ('remote_monitor', 'cli_esc', 'prp_admin', 'gui_rem_mon'):
            self.assertFalse(rm.is_function_allowed('MD1ADM', fnc), fnc)

    def test_password_login_keeps_call_rights(self):
        rm = self.rights(SimpleNamespace())
        self.assertTrue(rm.is_function_allowed('MD1ADM', 'prp_admin'))
        self.assertTrue(rm.is_function_allowed('MD1ADM', 'remote_monitor'))


class TestConverseHostLink(unittest.TestCase):
    def setUp(self):
        patcher = patch('cli.cli_main.cliMain.DefaultCLI.__init__', lambda self, conn: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.wire = Wire()
        self.st = station('md2nod', self.wire, Clock(),
                          cfg(host_links=[link_cfg('md1nod', 'MD1NOD', mode='accept')]), {})

    def test_guest_with_partner_call_is_no_host_link(self):
        conn = FakeConn(self.wire, 'MD1NOD')
        conn.fixed_rights_level = TELNET_GUEST_LEVEL
        self.assertFalse(self.st.lc.is_host_partner(conn))
        self.assertFalse(self.st.lc.accept_host_link(conn))

    def test_partner_without_guest_status(self):
        conn = FakeConn(self.wire, 'MD1NOD')
        self.assertTrue(self.st.lc.is_host_partner(conn))
        self.assertTrue(self.st.lc.accept_host_link(conn))


class TestTelnetGuestLocalLinkConnect(unittest.TestCase):
    """ End to end (KOORDINATION>TELNET-19): real TelnetPort guest login -> local link to another own
    station (its CLI runs on a _DummyPort, no port gate) -> C / C! there. The guest status travels
    with the link (fixed_rights_level) and the CLI rule (A) refuses the connect over a port, even when
    the levels 'telnet_guest'/'guest' allow CONNECT. A password user gets through to the connect. """

    def setUp(self):
        import copy
        from cfg.popt_config import POPT_CFG
        from tests.test_telnet_port import setup_popt_cfg, make_handler, FakeServer, NODE
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        self.node = NODE
        setup_popt_cfg(7)
        old = copy.deepcopy(POPT_CFG.right_level_tab)
        self.addCleanup(POPT_CFG.set_right_level_tab, old)
        tab = copy.deepcopy(old)
        for level in ('guest', TELNET_GUEST_LEVEL):         # even a sysop who adds CONNECT gets no connect
            tab[level] = {'no_login': list(tab.get(level, {}).get('no_login', [])) + ['CONNECT', 'C!'],
                          'with_login': []}
        POPT_CFG.set_right_level_tab(tab)
        self.handler = make_handler()
        self.handler.connection_manager.new_outgoing_connection.return_value = (None, 'busy')
        self.port = TelnetPort(7, self.handler, server_factory=FakeServer)
        self.port.set_block_incoming_conn(0)
        stats = dict(POPT_CFG.get_stat_CFGs())
        stats['MD2BOX'] = dict(stats[NODE], stat_parm_Call='MD2BOX')
        orig = POPT_CFG.get_stat_CFG_fm_call
        for p in (patch.object(POPT_CFG, 'get_stat_CFGs', return_value=stats),
                  patch.object(POPT_CFG, 'get_stat_CFG_fm_call',
                               side_effect=lambda c: dict(stats['MD2BOX']) if c == 'MD2BOX' else orig(c))):
            p.start()
            self.addCleanup(p.stop)

    def run_port(self, rounds=100):
        import time
        for _ in range(rounds):
            buf = self.port._rx()
            if buf and buf.raw_data:
                self.port._process_rx_buf(buf)
            self.port._task_Port()
            self.port._tx_handler()
            time.sleep(0.002)

    def linked_target(self, call, mode):
        from tests.test_telnet_port import FakeSession
        from core.routing import local_link
        session = FakeSession(call)
        session.mode = mode
        self.assertTrue(self.port.reserve_call(call))
        self.port.submit_session(session)
        self.run_port()
        conn = self.port.connections[f'{call}:{self.node}']
        engine = SimpleNamespace(node_call=self.node, alias='', popt=self.handler)
        uplink, err = local_link.connect(engine, conn, 'MD2BOX')
        self.assertEqual(err, '')
        target = uplink._wire
        out = []
        target.send_data = lambda data, **kw: out.append(bytes(data)) or True
        target.cron()                                   # starts the station CLI of MD2BOX
        self.assertFalse(hasattr(target.own_port, 'is_guest_user'))      # no port gate behind the link
        return target, out

    def test_guest_cannot_connect_behind_local_link(self):
        target, out = self.linked_target('MD9XYZ', 'guest')
        self.assertTrue(target.cli.is_unproven_guest())
        self.assertIn('CONNECT', target.cli.get_allowed_cmds())          # the level would allow it
        out.clear()
        for line in (b'C MD1ABC\r', b'C! MD1ABC 1\r', b'CONNECT MD1ABC\r'):
            target.cli.cli_exec(line)
        text = b''.join(out)
        self.assertEqual(text.count(b'only local stations'), 3, text)
        self.handler.connection_manager.new_outgoing_connection.assert_not_called()

    def test_second_line_below_the_cli(self):
        """ TELNET-20: with the CLI rule switched off, the connection manager still refuses the guest
        behind the local link - nothing reaches the radio port. """
        from core.connection_manager import ConnectionManager
        from cli.cli_main.cliMain import DefaultCLI
        built = []
        radio = SimpleNamespace(dualPort_primaryPort=None, port_typ='KISSTCP',
                                build_new_connection=lambda **kw: built.append(kw) or False)
        mgr = SimpleNamespace(_popt_handler=SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={1: radio})),
                              _mh=lambda: SimpleNamespace(mh_get_data_fm_call=lambda c, p: None,
                                                          get_AXIP_fm_DB_MH=lambda c: ('', 0)))
        self.handler.connection_manager.new_outgoing_connection.side_effect = \
            lambda **kw: ConnectionManager.new_outgoing_connection(mgr, **kw)
        target, out = self.linked_target('MD9XYZ', 'guest')
        with patch.object(DefaultCLI, 'is_unproven_guest', return_value=False):
            out.clear()
            target.cli.cli_exec(b'C MD1ABC\r')         # no port: the manager looks it up (MH)
            target.cli.cli_exec(b'C! MD1ABC\r')
        self.assertEqual(self.handler.connection_manager.new_outgoing_connection.call_count, 2, b''.join(out))
        self.assertEqual(built, [])
        self.assertIn(b'Not allowed', b''.join(out))

    def test_password_user_connects_behind_local_link(self):
        from tests.test_telnet_port import USER
        target, out = self.linked_target(USER, 'password')
        self.assertFalse(target.cli.is_unproven_guest())
        target.cli.cli_exec(b'C MD1ABC\r')
        self.assertNotIn(b'only local stations', b''.join(out))
        self.handler.connection_manager.new_outgoing_connection.assert_called()


class TestSecondLineUnits(unittest.TestCase):
    """ TELNET-20: the gates below the CLI on their own (any non-empty fixed level = unproven guest,
    like DefaultCLI.is_unproven_guest). """

    def test_outgoing_connection(self):
        from core.connection_manager import ConnectionManager
        guest = SimpleNamespace(fixed_rights_level=TELNET_GUEST_LEVEL)
        self.assertEqual(ConnectionManager.new_outgoing_connection(SimpleNamespace(), 'MD2ABC', 'MD9XYZ',
                                                                   port_id=1, link_conn=guest),
                         (False, 'Error: Not allowed'))
        # a normal user passes the gate (fails later at the empty fake manager, not with 'Not allowed')
        mgr = SimpleNamespace(_popt_handler=SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={})),
                              _mh=lambda: SimpleNamespace(mh_get_data_fm_call=lambda c, p: None,
                                                          get_AXIP_fm_DB_MH=lambda c: ('', 0)))
        ok, msg = ConnectionManager.new_outgoing_connection(mgr, 'MD2ABC', 'MD9XYZ', port_id=1,
                                                            axip_add=('', 0), link_conn=SimpleNamespace())
        self.assertNotEqual(msg, 'Error: Not allowed')

    def test_l4_connect(self):
        from core.routing.engine import RoutingEngine
        engine = SimpleNamespace(enabled=True, node_call='MD1NOD')
        guest = SimpleNamespace(fixed_rights_level=TELNET_GUEST_LEVEL, to_call_str='MD9XYZ')
        self.assertEqual(RoutingEngine.cli_l4_connect(engine, guest, 'MD2NOD'), (None, 'Not allowed'))
        port = SimpleNamespace(is_guest_user=lambda conn: 1 / 0)       # port cannot answer: guest
        self.assertEqual(RoutingEngine.cli_l4_connect(engine, SimpleNamespace(own_port=port), 'MD2NOD'),
                         (None, 'Not allowed'))


if __name__ == '__main__':
    unittest.main()
