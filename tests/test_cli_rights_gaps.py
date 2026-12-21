"""Rights gaps of the CLI found by DEV-Rechte (BESTAND_RECHTE.md §3, KOORDINATION>CLI-51)."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cli_fake import make_cli
from test_cli_alias import FakeEngine, run

AUTO_TYPES = ('SYSOP', 'CONV')       # CLI types that use the DefaultCLI auto login (no override)


class TestL2AutoLoginOnlyOutgoing(unittest.TestCase):
    """ L2: the BayCom auto login answers a challenge of the other station with characters of our
        sys_pw. Only on our own outgoing connection; an incoming one (faked call) never gets it. """

    def _cli(self, typ, incoming, requested='MD1USR'):
        c, sent = make_cli(typ)
        c._sys_login = None
        c._connection.is_incoming_conn = incoming
        c._connection.requested_call = requested
        c._user_db_ent.sys_pw_autologin = True
        c._user_db_ent.sys_pw = 'abcdefghijklmnop'
        c._user_db_ent.sys_pw_parm = [5, 80, 'SYS']
        return c

    def test_incoming_never(self):
        for typ in AUTO_TYPES:
            for incoming in (True, None, 1):
                c = self._cli(typ, incoming)
                self.assertFalse(c._baycom_auto_login(), (typ, incoming))
                self.assertIsNone(c._sys_login)

    def test_unknown_direction_never(self):
        c = self._cli('SYSOP', False)
        c._connection = object()                 # no attribute at all: treated as incoming
        self.assertFalse(c._baycom_auto_login())

    def test_outgoing_still_works(self):
        for typ in AUTO_TYPES:
            c = self._cli(typ, False)
            self.assertTrue(c._baycom_auto_login(), typ)
            self.assertIsNotNone(c._sys_login)

    def test_only_the_requested_call(self):
        # KOORDINATION>CLI-52 (d): a node on the way fakes '*** connected to MD9BAD' -> to_call_str
        # changes, but the user asked for MD1USR: no auto login (conn.requested_call, DEV-AX25).
        # SSID 0 is the same station; an empty target never matches.
        for requested, ok in (('MD1USR', True), ('md1usr', True), (' MD1USR ', True), ('MD1USR-0', True),
                              ('MD1USR-1', False), ('MD9BAD', False), ('', False)):
            c = self._cli('SYSOP', False, requested)
            self.assertEqual(c._baycom_auto_login(), ok, requested)

    def test_without_requested_call_r18_rule(self):
        # review R19 MUSS 1: a connection without requested_call (NET/ROM L4 session until DEV-NetRom
        # has it, None, other types) keeps the r18 rule: outgoing yes, incoming no
        for requested in (None, b'MD1USR'):
            self.assertTrue(self._cli('SYSOP', False, requested)._baycom_auto_login(), requested)
            self.assertFalse(self._cli('SYSOP', True, requested)._baycom_auto_login(), requested)
        c = self._cli('SYSOP', False)
        c._connection = SimpleNamespace(is_incoming_conn=False)      # no attribute at all
        self.assertTrue(c._baycom_auto_login())

    def test_s6_stops_when_target_changed(self):
        # the auto login runs (state 6); then '*** connected to MD9BAD' switches the call: no answer
        c = self._cli('SYSOP', False, 'MD1USR')
        self.assertTrue(c._baycom_auto_login())
        c._to_call_str = 'MD9BAD'
        c._StateManager.state_exec = lambda: ''
        c._s6()
        self.assertIsNone(c._sys_login)

    def test_s0_drops_login_prepared_before_direction(self):
        # the CLI was built while the session still looked outgoing (direction set late, old L4
        # engine): the C-text start (state 0) drops the prepared login, a manual SYS works again
        c = self._cli('SYSOP', False)
        self.assertTrue(c._baycom_auto_login())
        c._connection.is_incoming_conn = True
        c.change_cli_state(0)
        c._s0()
        self.assertIsNone(c._sys_login)
        c = self._cli('SYSOP', False)
        self.assertTrue(c._baycom_auto_login())
        c._s0()                                  # still outgoing: the login stays
        self.assertIsNotNone(c._sys_login)

    def test_overrides_stay_off(self):
        for typ in ('NODE', 'BOX', 'MCAST'):
            c = self._cli(typ, False)
            self.assertFalse(c._baycom_auto_login(), typ)


class TestL12BlockedStations(unittest.TestCase):
    """ L12: a blocked station (global block list or User-DB) gets no CLI in SYSOP/NODE/CONV
        (BOX and MCAST had it already) and never the sysop alias 'C <station>'. """

    def _cli(self, typ, blocked, incoming=True):
        c, sent = make_cli(typ, call='MD1BAD')
        c._connection.is_incoming_conn = incoming
        c.rights_manager.is_blocked.return_value = blocked
        return c, sent

    def test_blocked_incoming_disconnected(self):
        for typ in ('SYSOP', 'NODE', 'CONV'):
            c, sent = self._cli(typ, True)
            c._crone_state_index = 0
            c._s0()
            self.assertEqual(c._crone_state_index, 100, typ)
            if typ != 'CONV':
                self.assertEqual(b''.join(sent), b'\r # No access\r', typ)     # no C-text, no prompt
            c.rights_manager.is_blocked.assert_called_with('MD1BAD')

    def test_blocked_runs_no_command_before_disconnect(self):
        # review R19 MUSS 2: until the send buffer is empty and the link is down, input still comes;
        # none of it may run (NODE would answer MH, converse would send the text to the channel)
        for typ in ('SYSOP', 'NODE'):
            c, sent = self._cli(typ, True)
            c._find_cmd = MagicMock(return_value='EXECUTED')
            c._s0()
            for line in (b'MH\r', b'C MD2BOX\r', b'SYS\r', b'BBS\r'):
                c.cli_exec(line)
            c._find_cmd.assert_not_called()
            self.assertEqual(b''.join(sent), b'\r # No access\r', typ)
            self.assertEqual(c._crone_state_index, 100)
        c, sent = self._cli('CONV', True)
        c._engine_cmd = MagicMock()
        c._s0()
        c.cli_exec(b'hallo\r/who\r')
        c._engine_cmd.assert_not_called()
        self.assertNotIn(b'Converse-Mode', b''.join(sent))

    def test_not_blocked_or_outgoing_unchanged(self):
        for typ in ('SYSOP', 'NODE', 'CONV'):
            for blocked, incoming in ((False, True), (True, False)):
                c, sent = self._cli(typ, blocked, incoming)
                c._crone_state_index = 0
                c._s0()
                self.assertNotEqual(c._crone_state_index, 100, (typ, blocked, incoming))

    def test_fallback_without_is_blocked(self):
        # until DEV-UserDB's rights_manager.is_blocked (48044140) is in: block list and User-DB flag
        c, _ = self._cli('NODE', False)
        users = {'MD1BAD': True}
        c.rights_manager = SimpleNamespace(_global_rights={'block_list': ['MD2BLK']},
                                           _get_user_prop=lambda call, key, default: users.get(call, default))
        self.assertTrue(c.is_blocked_incoming())
        c._connection.to_call_str = 'MD2BLK-7'
        self.assertTrue(c.is_blocked_incoming())                 # SSID of a blocked base call
        c._connection.to_call_str = 'MD1ABC'
        self.assertFalse(c.is_blocked_incoming())
        c.rights_manager = SimpleNamespace()                     # broken: logged, not blocked
        self.assertFalse(c.is_blocked_incoming())

    def test_alias_connect_never_for_blocked(self):
        cfg = {'NODE': {'BBS': 'C MD2BOX'}}
        with patch('cfg.popt_config.POPT_CFG.get_cli_alias_cfg', create=True, side_effect=lambda: cfg):
            for blocked, calls in ((True, []), (False, ['MD2BOX'])):
                c, _ = self._cli('NODE', blocked)
                link = FakeEngine()
                c._port_handler = MagicMock()
                c._port_handler.get_routing_engine.return_value = link
                c.change_cli_state = MagicMock()
                out = run(c, 'BBS')
                self.assertEqual(link.calls, calls, blocked)
                if blocked:
                    self.assertIn('No access', out)


class TestTelnetGuestNoRadioConnect(unittest.TestCase):
    """ KOORDINATION>CLI-55 (A): a telnet guest (call not proven) never connects over a port (C, C!,
        routed C / L4), it would send on air under the claimed call; local stations stay allowed. """

    def _cli(self, typ, guest_by):
        c, sent = make_cli(typ)
        conn = c._connection
        conn.fixed_rights_level = ''
        conn.own_port.is_guest_user = lambda cn: False
        if guest_by == 'level':
            conn.fixed_rights_level = 'guest'
        elif guest_by == 'port':
            conn.own_port.is_guest_user = lambda cn: True
        elif guest_by == 'port_error':
            def broken(cn):
                raise RuntimeError('x')
            conn.own_port.is_guest_user = broken
        cm = conn.own_port.popt_handler.connection_manager
        cm.new_outgoing_connection = MagicMock(return_value=(None, 'busy'))
        c._port_handler.connection_manager.new_outgoing_connection = cm.new_outgoing_connection
        c._connect_local = lambda: None
        if hasattr(c, '_routing_cmds'):
            c._routing_cmds.connect_routed = MagicMock(return_value='')
        return c, cm.new_outgoing_connection

    def test_guest_never_connects_over_a_port(self):
        for typ in ('NODE', 'SYSOP'):
            for guest_by in ('level', 'port', 'port_error'):
                for exclusive in (False, True):
                    c, out_conn = self._cli(typ, guest_by)
                    c._parameter = [b'MD1ABC']
                    ret = c._cmd_connect(exclusive=exclusive)
                    self.assertIn('only local stations', ret, (typ, guest_by, exclusive))
                    out_conn.assert_not_called()
                    if typ == 'NODE':
                        c._routing_cmds.connect_routed.assert_not_called()

    def test_guest_local_station_still_works(self):
        c, out_conn = self._cli('NODE', 'level')
        c._connect_local = lambda: '\r*** connected to MD1BOX\r'
        c._parameter = [b'MD1BOX']
        self.assertIn('connected to MD1BOX', c._cmd_connect())

    def test_others_unchanged(self):
        # radio guests (N54) and proven users: the normal connect runs
        for typ in ('NODE', 'SYSOP'):
            c, out_conn = self._cli(typ, None)
            self.assertFalse(c.is_unproven_guest())
            c._parameter = [b'MD1ABC']
            c._cmd_connect()
            out_conn.assert_called_once()


class TestL13RoutingSysopOnlyRouting(unittest.TestCase):
    """ L13: the right 'routing_sysop' (or 'all') is the routing sysop (TNN issyso) for the routing
        and IP commands only. Alias, converse host links, TNLOG, User-DB sysop view and DX alarm
        need the SYS login. """

    def _cli(self, sys_login, routing_right):
        c, _ = make_cli('NODE', sysop=sys_login)
        c.rights_manager.is_cli_right.return_value = routing_right
        return c

    def test_properties(self):
        for sys_login, right, auth, login in ((False, False, False, False), (False, True, True, False),
                                              (True, False, True, True), (True, True, True, True)):
            c = self._cli(sys_login, right)
            self.assertEqual((c.is_sysop_auth, c.is_sysop_login), (auth, login), (sys_login, right))

    def test_foreign_sysop_functions_need_sys(self):
        from cli.cli_commands.cli_cmd_conv import CliCmdConv
        for sys_login, right, allowed in ((False, True, False), (True, False, True)):
            c = self._cli(sys_login, right)
            self.assertEqual(c._alias_cmds._is_sysop(), allowed)
            self.assertEqual(CliCmdConv(c)._sysop(), allowed)
            self.assertEqual(c._user_db_cmds._sysop(), allowed)
            self.assertEqual('TNLOG' in c.get_allowed_cmds(), allowed)
            self.assertEqual('EXTPROC' in c.get_allowed_cmds(), allowed)
            self.assertEqual('Sysop login (SYS) required' in c._extproc_cmds.cmd_extproc(), not allowed)
            refused = 'Sysop login (SYS) required' in c._telnet_cmds.cmd_tnlog()
            self.assertEqual(refused, not allowed)
            self.assertEqual('Sysop login (SYS) required' in c._my_heard_cmds._dx_alarm_reset(), not allowed)



class TestMeshConsoleRight(unittest.TestCase):
    """ MESH (DEV-Meshtastic, KOORDINATION): only after the SYS login or with the right
        'mesh_console'; never through a right level, never for a telnet guest. """

    def _cli(self, sys_login, rights, guest=False, typ='SYSOP'):
        c, _ = make_cli(typ, sysop=sys_login)
        c._command_set['MESH'] = c._command_set['MH']           # stands in for the mesh module
        c.rights_manager.get_allowed_cli_commands.return_value = ['MH', 'MESH']   # a level listing it
        c.rights_manager.is_cli_right.side_effect = lambda call, right, auth, **kw: right in rights
        c._connection.fixed_rights_level = 'guest' if guest else ''
        c._connection.own_port.is_guest_user = lambda cn: False
        return c

    def test_who_gets_mesh(self):
        for sys_login, rights, guest, allowed in (
                (False, (), False, False),                      # a right level alone: no
                (False, ('routing_sysop',), False, False),      # routing sysop: no (L13)
                (False, ('mesh_console',), False, True),
                (True, (), False, True),
                (False, ('mesh_console',), True, False),        # telnet guest, claimed call: no
                (True, (), True, True)):                        # guest with the real SYS password
            c = self._cli(sys_login, rights, guest)
            self.assertEqual('MESH' in c.get_allowed_cmds(), allowed, (sys_login, rights, guest))

    def test_extproc_sys_login_only(self):
        # EXTPROC (DEV-Direwolf): only the SYS login; no own right, no right level, not routing sysop
        for sys_login, rights, allowed in ((False, ('mesh_console', 'routing_sysop', 'all'), False),
                                           (True, (), True)):
            c = self._cli(sys_login, rights)
            c._command_set['EXTPROC'] = c._command_set['MH']
            c.rights_manager.get_allowed_cli_commands.return_value = ['MH', 'EXTPROC']
            self.assertEqual('EXTPROC' in c.get_allowed_cmds(), allowed, (sys_login, rights))

    def test_right_check_error_means_no(self):
        c = self._cli(False, ())
        c.rights_manager.is_cli_right.side_effect = RuntimeError('x')
        self.assertNotIn('MESH', c.get_allowed_cmds())


if __name__ == '__main__':
    unittest.main()
