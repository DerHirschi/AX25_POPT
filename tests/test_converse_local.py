"""Tests of the converse frontend (cli/cli_frontends/cliConv.py) and the facade cli/LocalConverse.py.

Run without a running PoPT: connections, port handler and rights manager are mocks,
LocalConverse is the real class. Callsigns are invented (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock, patch

from cfg.converse_cfg import getNew_converse_cfg
from cli.LocalConverse import LocalConverse
from cli.cli_frontends.cliConv import ConverseCLI
from cli.cli_const import CLI_DEF_CMD_CONV


def make_conn(ch_index, call):
    """Connection mock; returns (conn, sent) - sent collects all bytes given to send_data."""
    conn = MagicMock()
    conn.ch_index = ch_index
    conn.to_call_str = call
    conn.my_call_str = 'MD1NOD'
    conn.get_stat_cfg = {'stat_parm_Call': 'MD1NOD'}
    conn.port_id = 0
    conn.is_link = False
    conn.bbs_connection = False
    conn.cli_type = 'NODE'
    conn.call_unproven = False
    conn.cli.call_unproven.return_value = False     # a proven caller (fail-closed check, SECURITY>CORE-53)
    conn.user_db_ent = SimpleNamespace(Encoding='UTF-8', software_str='', CText='', Language=1,
                                       cli_sidestop=0, sys_pw='', sys_pw_parm=[], TYP='', Name='x',
                                       bbs_newUser=False)
    sent = []
    conn.send_data.side_effect = lambda d, use_prp=False: sent.append(bytes(d))
    return conn, sent


def make_conv_cli(lc, ch_index, call, user_name='Max', channel=None, sys_login=False, lang=None):
    """ConverseCLI on a real LocalConverse. Returns (cli, conn, sent).
    sys_login: the station is logged in with SYS (BaycomLoginServer.is_auth)."""
    conn, sent = make_conn(ch_index, call)
    handler = conn.own_port.popt_handler
    handler.get_loConverse.return_value = lc
    handler.get_routing_engine.return_value = None
    handler.userDB.get_entry.return_value = SimpleNamespace(Name=user_name) if user_name else None
    if lang is not None:
        conn.user_db_ent.Language = lang         # language of the User-DB (cliMain.cli_lang)
    with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''), \
            patch('cli.cli_main.BaycomLoginServer.BaycomLoginServer.is_auth',
                  new_callable=PropertyMock, return_value=sys_login), \
            patch('UserDB.rights_manager.PRPRightsManager.sys_login_sysop', return_value=sys_login):
        # E12.08: the SYS user here is an admin (the join reads the sysop state while the CLI is built)
        # is_sysop_auth stays the real property (a callable mock hid the bug DEV-Rechte L29)
        cli = ConverseCLI(conn, channel=channel)
    cli._encoding = ('UTF-8', 'ignore')
    cli.rights_manager = MagicMock()
    cli.rights_manager.get_allowed_cli_commands.return_value = list(CLI_DEF_CMD_CONV)
    cli.rights_manager.sys_login_sysop.return_value = sys_login     # E12.08: the SYS user here is an admin
    conn.cli = cli
    return cli, conn, sent


def text(sent):
    return b''.join(sent).decode('UTF-8', 'replace')


TS = r'\*\*\* \([ \d]\d:\d\d\) '

_CFG_PATCH = patch('cfg.popt_config.POPT_CFG.get_converse_cfg', side_effect=getNew_converse_cfg)


def setUpModule():
    """ The converse settings are the defaults, whatever config the process loaded from its data/
    directory (a left over data/popt_cfg.popt with host partners made these tests depend on the
    directory and on earlier runs, U2 review). Single tests patch it again where they need values. """
    _CFG_PATCH.start()


def tearDownModule():
    _CFG_PATCH.stop()


class _Base(unittest.TestCase):
    def setUp(self):
        self.lc = LocalConverse(None, hostname='md1nod')
        self.a, self.conn_a, self.sent_a = make_conv_cli(self.lc, 1, 'MD1AAA')
        self.b, self.conn_b, self.sent_b = make_conv_cli(self.lc, 2, 'MD2BBB')
        self.sent_a.clear()
        self.sent_b.clear()


class TestFrontend(_Base):
    """ConverseCLI as thin adapter of the engine (V1: TNN formats and commands)."""

    def test_enter_sends_header_and_announces_join(self):
        lc = LocalConverse(None, hostname='md1nod')
        a, _, sent_a = make_conv_cli(lc, 1, 'MD1AAA')
        out = text(sent_a)
        self.assertIn('*** Looking up Converse-Mode', out)
        self.assertIn('conversd @ md1nod', out)
        make_conv_cli(lc, 2, 'MD2BBB')
        self.assertRegex(text(sent_a), TS + r'md2bbb@md1nod joined channel 0\r')
        self.assertEqual(lc.get_participant_count(), 2)

    def test_channel_message_format(self):
        self.a.cli_exec(b'Hello\r')
        self.assertEqual(text(self.sent_b), '<md1aaa>: Hello\r')
        self.assertEqual(self.sent_a, [])           # no echo to the sender

    def test_who(self):
        self.a.cli_exec(b'/who\r')
        self.assertIn('      0 md1aaa(@) md2bbb\r', text(self.sent_a))

    def test_quit_returns_to_prev_cli(self):
        prev = self.a._prev_cli
        self.a.cli_exec(b'/q\r')
        self.assertIn('*** Converse session terminated.', text(self.sent_a))
        self.assertRegex(text(self.sent_b), TS + r'md1aaa@md1nod left channel 0 \(/quit\)\.\r')
        self.assertIs(self.conn_a.cli, prev)
        self.assertEqual(self.lc.get_participant_count(), 1)

    def test_unknown_command(self):
        self.a.cli_exec(b'/XYZ\r')
        self.assertEqual(self.sent_b, [])
        self.assertIn("Unknown command '/xyz'", text(self.sent_a))

    def test_double_login_goes_back(self):
        c, conn_c, sent_c = make_conv_cli(self.lc, 3, 'MD1AAA-9')
        self.assertIn('none login possible', text(sent_c))
        self.assertEqual(self.lc.get_participant_count(), 2)
        # enter_converse_cli() set the converse CLI anyway: the next input goes back
        prev = c._prev_cli
        c.cli_exec(b'MH\r')
        prev.cli_exec.assert_called_once_with(b'MH\r')
        self.assertIs(conn_c.cli, prev)

    def test_refused_login_leaves_no_language_behind(self):
        """ Review R21c: a refused login keeps no entry in _langs (nor _bridges) """
        c, conn_c, sent_c = make_conv_cli(self.lc, 3, 'MD1AAA-9')
        self.assertIn('none login possible', text(sent_c))
        self.assertNotIn(conn_c, self.lc._langs)
        self.assertFalse(self.lc.bridge_login('h9', 'MD1AAA', lambda _d: None))
        self.assertNotIn('h9', self.lc._langs)
        self.assertNotIn('h9', self.lc._bridges)

    def test_bridge_refuses_a_blocked_station(self):
        """ L12 for bridges (KOORDINATION, security fix): blocked -> refused, fail-closed on errors """
        got = []
        with patch('UserDB.rights_manager.is_blocked', side_effect=lambda c: c.upper().startswith('MD7')):
            with self.assertLogs(level='WARNING') as log:
                self.assertFalse(self.lc.bridge_login('b1', 'MD7BAD-2', got.append, bridge='web'))
            self.assertIn('MD7BAD-2', '\n'.join(log.output))
            self.assertTrue(self.lc.bridge_login('b2', 'MD5OK', got.append, bridge='web'))
        self.assertNotIn('b1', self.lc._bridges)
        self.assertNotIn('md7bad', [r['call'].lower() for r in self.lc.user_rows()])
        with patch('UserDB.rights_manager.is_blocked', side_effect=RuntimeError('db gone')):
            with self.assertLogs(level='ERROR'):
                self.assertFalse(self.lc.bridge_login('b3', 'MD5NEW', got.append, bridge='web'))
        self.assertNotIn('b3', self.lc._bridges)

    def test_web_bridge_users(self):
        """ PRIO 42: bridge 'web' -> '(web)' in /who; host network only with web_hostnet (default off) """
        from cfg.converse_cfg import getNew_converse_cfg, normalize_converse_cfg
        self.assertFalse(getNew_converse_cfg()['web_hostnet'])
        self.assertFalse(normalize_converse_cfg({'web_hostnet': 'yes'})['web_hostnet'])
        got = []
        self.assertTrue(self.lc.bridge_login('w1', 'MD1WEB', got.append, bridge='web'))
        self.assertTrue(self.lc.bridge_login('m1', 'MD1MSH', got.append, bridge='mesh'))
        users = {u.name: u for u in self.lc.engine.channel_members(0).values()}
        self.assertEqual((users['md1web'].tag, users['md1web'].local_only), ('web', True))
        self.assertEqual((users['md1msh'].tag, users['md1msh'].local_only), ('', False))
        self.assertIn('md1web(web)', self.lc.online_text().decode())
        self.assertNotIn('md1msh(', self.lc.online_text().decode())
        cfg = dict(getNew_converse_cfg(), web_hostnet=True)
        with patch('cfg.popt_config.POPT_CFG.get_converse_cfg', return_value=cfg):
            self.lc.reload_cfg()
        self.assertTrue(self.lc.bridge_login('w2', 'MD2WEB', got.append, bridge='web'))
        users = {u.name: u for u in self.lc.engine.channel_members(0).values()}
        self.assertEqual((users['md2web'].tag, users['md2web'].local_only), ('web', False))
        rows = self.lc.channel_rows()
        self.assertEqual([(r['channel'], r['users']) for r in rows], [(0, 5)])   # 2 AX.25, 2 web, 1 mesh

    def test_refused_login_keeps_previous_cli(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        conn, sent = make_conn(3, 'MD1AAA-9')
        handler = conn.own_port.popt_handler
        handler.get_loConverse.return_value = self.lc
        handler.get_routing_engine.return_value = None
        prev = conn.cli
        with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''), \
                patch('cli.cli_main.BaycomLoginServer.BaycomLoginServer.is_auth',
                      new_callable=PropertyMock, return_value=False):
            AX25Conn.enter_converse_cli(conn)
        self.assertIs(conn.cli, prev)
        self.assertIn('none login possible', text(sent))

    def test_host_partner_gets_link_cli(self):
        """V2b: a configured conversd partner typing 'convers' becomes a host link, not a user"""
        from cli.cli_frontends.cliConvLink import ConverseLinkCLI
        lc = LocalConverse(None, hostname='md1nod')
        lc._host_enabled = True
        lc._permlinks.configure([{'name': 'md2nod', 'call': 'MD2NOD', 'mode': 'accept', 'port_id': 0}])
        conn, sent = make_conn(3, 'MD2NOD-1')
        handler = conn.own_port.popt_handler
        handler.get_loConverse.return_value = lc
        with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''), \
                patch('cli.cli_main.BaycomLoginServer.BaycomLoginServer.is_auth',
                      new_callable=PropertyMock, return_value=False):
            cli = ConverseCLI(conn)
        self.assertTrue(cli.has_left())
        self.assertIsInstance(conn.cli, ConverseLinkCLI)
        self.assertEqual(sent, [])                      # no C-text, no greeting
        self.assertEqual(lc.get_participant_count(), 0)
        self.assertEqual([l['state'] for l in lc.engine.link_items()], ['unknown'])
        conn.cli.cli_exec(b'/\xff\x80HOST md2nod PP-3.14t Admpun\r')
        self.assertEqual([l['state'] for l in lc.engine.link_items()], ['host'])
        self.assertTrue(b''.join(sent).startswith(b'/\xff\x80HOST md1nod '))
        conn.cli.cli_conn_cleanup()
        self.assertEqual(lc.engine.link_items(), [])

    def test_user_rows(self):
        self.a.cli_exec(b'/join 5\r')
        rows = {r['call']: r for r in self.lc.user_rows()}
        self.assertEqual(rows['MD1AAA']['channel'], 5)
        self.assertIs(rows['MD2BBB']['conn'], self.conn_b)
        self.assertEqual(rows['MD2BBB']['via'], 'local')
        self.assertIsInstance(rows['MD2BBB']['since'], float)

    def test_conv_with_channel(self):
        """V2c: CONV <channel> at the node prompt joins that channel (DEV-CLI)"""
        c, _, _ = make_conv_cli(self.lc, 7, 'MD3CCC', channel=42)
        rows = {r['call']: r['channel'] for r in self.lc.user_rows()}
        self.assertEqual(rows['MD3CCC'], 42)
        for bad in ('x', -1, 32768, True, None):
            self.assertEqual(ConverseCLI._channel_arg(bad), 0)
        self.assertEqual(ConverseCLI._channel_arg('32767'), 32767)

    def test_sysop_from_sys_login(self):
        """ DEV-Rechte L29: is_sysop_auth was called as a function (TypeError -> never sysop).
        Converse operator rights come from the SYS login only. """
        from cli.cli_main.cliMain import DefaultCLI
        c, _, _ = make_conv_cli(self.lc, 7, 'MD3CCC', sys_login=True)
        d, _, _ = make_conv_cli(self.lc, 8, 'MD4DDD')
        sysops = {u['call'].lower(): u['sysop'] for u in self.lc.engine.snapshot()['users']}
        self.assertIs(sysops['md3ccc'], True)
        self.assertIs(sysops['md4ddd'], False)
        with patch.object(DefaultCLI, 'is_sysop_auth', new_callable=PropertyMock, return_value=True):
            self.assertFalse(d._sysop_login())     # the routing right alone is no converse operator

    def test_admin_only_for_a_proven_call(self):
        """ SECURITY>CONVERSE-12 MUSS 1: the admin list applies to an AX.25/NET/ROM login with a proven call;
        never to a bridge or web user, a telnet guest, a call taken from an alias or reconnect line, nor when
        the check itself fails """
        from cli.cli_main.cliMain import DefaultCLI
        self.lc.engine.set_roles(admins=['md3ccc', 'md4ddd', 'md5eee', 'md6fff', 'md7ggg', 'md8hhh'])
        with patch.object(type(self.lc), '_ax25_for_sure', return_value=True):
            make_conv_cli(self.lc, 7, 'MD3CCC')                 # AX.25, proven
        guest, _ = make_conn(8, 'MD4DDD')
        guest.fixed_rights_level = 'guest'                     # telnet guest: call only claimed
        handler = guest.own_port.popt_handler
        handler.get_loConverse.return_value = self.lc
        handler.get_routing_engine.return_value = None
        handler.userDB.get_entry.return_value = None
        with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''):
            g = ConverseCLI(guest)
        g._encoding = ('UTF-8', 'ignore')
        self.assertFalse(g._call_proven())
        self.lc.add_participant(guest, may_admin=g._call_proven())
        alias, _ = make_conn(9, 'MD5EEE')
        alias.call_unproven = True                             # call from an alias / reconnect line
        alias.own_port.popt_handler.get_loConverse.return_value = self.lc
        alias.own_port.popt_handler.get_routing_engine.return_value = None
        with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''):
            a = ConverseCLI(alias)
        a._encoding = ('UTF-8', 'ignore')
        self.assertFalse(a._call_proven())
        with patch.object(DefaultCLI, 'is_unproven_guest', side_effect=RuntimeError('x')):
            self.assertFalse(a._call_proven())                 # fail closed
        alias.call_unproven = False
        alias.call_by_line = True                              # call from a 'connected to' line
        self.assertFalse(a._call_proven())
        alias.call_by_line = False
        self.assertTrue(a._call_proven())
        alias.call_unproven = True
        with patch.object(type(self.lc), '_ax25_for_sure', return_value=False):    # Telnet user, account, no SYS
            make_conv_cli(self.lc, 10, 'MD8HHH')
        self.assertTrue(self.lc.bridge_login('w1', 'MD6FFF', lambda _d: None, bridge='web'))
        self.assertTrue(self.lc.bridge_login('m1', 'MD7GGG', lambda _d: None, bridge='mesh'))
        sysops = {u['call'].lower().split('-')[0]: u['sysop'] for u in self.lc.engine.snapshot()['users']}
        self.assertEqual({k: sysops.get(k) for k in ('md3ccc', 'md4ddd', 'md5eee', 'md6fff', 'md7ggg', 'md8hhh')},
                         {'md3ccc': True, 'md4ddd': False, 'md5eee': False, 'md6fff': False, 'md7ggg': False,
                          'md8hhh': False})
        self.lc.engine.set_roles(admins=['md4ddd', 'md6fff', 'md7ggg', 'md3ccc', 'md8hhh'])  # a change lifts none
        sysops = {u['call'].lower().split('-')[0]: u['sysop'] for u in self.lc.engine.snapshot()['users']}
        self.assertEqual([k for k, v in sysops.items() if v], ['md3ccc'])

    def test_blocked_station_never_logged_in(self):
        """ CLI>CONVERSE-10 (2): _s0 removed a blocked station before the login, which came after it """
        conn, sent = make_conn(5, 'MD9BAD')
        conn.is_incoming_conn = True
        handler = conn.own_port.popt_handler
        handler.get_loConverse.return_value = self.lc
        handler.get_routing_engine.return_value = None
        handler.userDB.get_entry.return_value = None
        before = len(self.lc.user_rows())
        with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''), \
                patch('UserDB.rights_manager.PRPRightsManager.is_blocked', return_value=True), \
                patch.object(self.lc, 'accept_host_link', side_effect=AssertionError('no host link')):
            cli = ConverseCLI(conn)
        self.assertEqual(len(self.lc.user_rows()), before)
        self.assertNotIn('MD9BAD', [r['call'].upper() for r in self.lc.user_rows()])
        self.assertEqual(cli._crone_state_index, 100)                   # disconnect
        self.assertNotIn('joined', text(self.sent_a))

    def test_text_bridge(self):
        """ Bridge API for DEV-Meshtastic: a user without AX.25 connection """
        got = []
        handle = object()
        self.assertFalse(self.lc.bridge_input(handle, b'hi'))            # not logged in
        self.assertTrue(self.lc.bridge_login(handle, 'MD5EEE', got.append, channel=0, bridge='mesh'))
        self.assertFalse(self.lc.bridge_login(object(), 'MD5EEE', got.append))   # double login
        self.assertFalse(self.lc.bridge_login(object(), 'MD6FFF', None))         # no sink
        row = [r for r in self.lc.user_rows() if r['call'].upper() == 'MD5EEE'][0]
        self.assertEqual((row['via'], row['conn'], row['channel']), ('mesh', None, 0))
        self.assertTrue(self.lc.bridge_input(handle, b'hello from the mesh'))
        self.assertIn('hello from the mesh', text(self.sent_a))
        self.a.cli_exec(b'hello mesh\r')
        self.assertIn(b'hello mesh', b''.join(got))
        self.assertFalse(self.lc.bridge_input(handle, b'/quit'))           # left
        self.assertNotIn('MD5EEE', [r['call'].upper() for r in self.lc.user_rows()])
        self.lc.bridge_logout(handle)                                       # twice is fine
        self.assertEqual(LocalConverse._bridge_channel(True), 0)
        self.assertEqual(LocalConverse._bridge_channel(40000), 0)
        self.assertEqual(LocalConverse._bridge_channel(7), 7)

    def test_online_text_without_login(self):
        """V2c: CONV O shows who is in which channel; hidden channels only for a sysop"""
        self.a.cli_exec(b'/join 5\r/mode 5 +s\r')
        before = len(self.lc.user_rows())
        out = self.lc.online_text().decode()
        self.assertTrue(out.startswith('Channel Flags  Topic\r'))
        self.assertIn('md2bbb', out)
        self.assertIn('-------', out)                       # +s: number hidden for others
        self.assertIn('      5', self.lc.online_text(sysop=True).decode())
        self.assertEqual(len(self.lc.user_rows()), before)  # nobody logged in

    def test_hostname_from_node_call(self):
        handler = MagicMock()
        handler.get_routing_engine.return_value = SimpleNamespace(node_call='MD7NOD-1')
        lc = LocalConverse(handler)
        a, _, sent_a = make_conv_cli(lc, 1, 'MD1AAA')
        self.assertIn('conversd @ md7nod ', text(sent_a))

    def test_facade_channels(self):
        self.a.cli_exec(b'/join 5\r')
        self.assertEqual(sorted(self.lc.get_channels()), [0, 5])
        self.assertEqual(self.lc.get_channel_name(0), 'Default')
        self.assertEqual(self.lc.get_channel(5).get_participant_count(), 1)
        self.assertIn(self.conn_b, self.lc.get_channel(0).get_channel_members())


class TestKickAtTheNode(_Base):
    def test_kicked_user_goes_back_to_the_node_prompt(self):
        """ Converse hunt R42 round 2: a kick ends the converse at the next cron tick, not only at
        the user's next line; a kick of a bridge user (no CLI) just works """
        prev = self.a._prev_cli
        self.assertEqual(self.lc.kick_user('MD1AAA', 'x', who='MD9OPR'), (True, 'kicked'))
        self.assertIs(self.conn_a.cli, self.a)
        self.a.cli_cron()
        self.assertIs(self.conn_a.cli, prev)
        self.assertIn('Converse session terminated', text(self.sent_a))
        self.assertFalse(self.lc.is_participant(self.conn_a))
        self.a.cli_cron()                                   # once only
        self.assertEqual(text(self.sent_a).count('Converse session terminated'), 1)
        self.assertTrue(self.lc.is_participant(self.conn_b))
        with patch.object(self.b, 'converse_kicked', side_effect=RuntimeError('x')):
            self.assertEqual(self.lc.kick_user('MD2BBB', '', who='MD9OPR'), (True, 'kicked'))


class TestFixes(_Base):
    """V0 fixes F1-F4, F7 and F8 (report berichte/BERICHT_CONVERSE_ANALYSE.md, section 2.5)."""

    def test_f1_leave_only_once(self):
        # conn_cleanup() -> cli_conn_cleanup() runs on every cron tick in L3 state 0
        for _ in range(3):
            self.a.cli_conn_cleanup()
        out = text(self.sent_b)
        self.assertEqual(out.count('left channel 0'), 1)
        self.assertEqual(self.lc.get_participant_count(), 1)

    def test_f1_cleanup_after_quit_is_silent(self):
        self.a.cli_exec(b'/Q\r')
        self.sent_b.clear()
        self.a.cli_conn_cleanup()
        self.assertEqual(self.sent_b, [])

    def test_f3_channel_message_while_member_joins(self):
        def side_effect(d, use_prp=False):
            self.sent_b.append(bytes(d))
            if len(self.sent_b) == 1:
                new_conn, _ = make_conn(99, 'MD9NEW')
                self.lc.add_participant(new_conn)
        self.conn_b.send_data.side_effect = side_effect
        self.a.cli_exec(b'Hello\r')
        self.assertIn('<md1aaa>: Hello\r', text(self.sent_b))
        self.assertEqual(self.lc.get_participant_count(), 3)

    def test_f2_line_split_over_frames(self):
        self.a.cli_exec(b'Hello Wor')
        self.assertEqual(self.sent_b, [])               # waits for the end of the line
        self.a.cli_exec(b'ld\r')
        self.assertEqual(text(self.sent_b), '<md1aaa>: Hello World\r')

    def test_f2_line_endings(self):
        self.a.cli_exec(b'one\r\n')
        self.a.cli_exec(b'two\n')
        self.a.cli_exec(b'three\r')
        self.a.cli_exec(b'\n')                          # rest of a CRLF split over two frames
        self.assertEqual(text(self.sent_b), '<md1aaa>: one\r<md1aaa>: two\r<md1aaa>: three\r')

    def test_f2_command_split_over_frames(self):
        self.a.cli_exec(b'/')
        self.a.cli_exec(b'lis\r')
        self.assertIn('Channel Flags  Topic', text(self.sent_a))
        self.assertEqual(self.sent_b, [])

    def test_f2_overlong_line_is_passed_on(self):
        from cli.cli_frontends.cliConv import CONV_MAX_LINE
        self.a.cli_exec(b'x' * (CONV_MAX_LINE + 10))
        self.assertEqual(len(self.sent_b), 1)
        self.a.cli_exec(b'\r')
        self.assertEqual(len(self.sent_b), 2)

    def test_f4_text_and_command_in_one_frame(self):
        self.a.cli_exec(b'Hello\r/who\r')               # text was lost before
        self.assertEqual(text(self.sent_b), '<md1aaa>: Hello\r')
        self.assertIn(' md2bbb', text(self.sent_a))

    def test_f4_rest_after_quit_goes_to_previous_cli(self):
        prev = self.a._prev_cli
        self.a.cli_exec(b'/Q\rMH\r')
        prev.cli_exec.assert_called_once_with(b'MH\r')
        self.assertNotIn('MH', text(self.sent_b))

    def test_f5_conv_not_available_is_answered(self):
        from cli_fake import make_cli
        node, sent = make_cli('NODE')
        node.change_cli_state(1)                                    # C-Text already sent
        node._connection.enter_converse_cli.return_value = False     # like L4Session
        node.cli_exec(b'CONV\r')
        out = text(sent)
        self.assertIn('Converse is not available', out)
        self.assertIn('MD1NODE (', out)                             # prompt follows

    def test_f5_conv_available_unchanged(self):
        from cli_fake import make_cli
        node, sent = make_cli('NODE')
        node.change_cli_state(1)                                    # C-Text already sent
        node._connection.enter_converse_cli.return_value = None      # like AX25Conn
        node.cli_exec(b'CONV\r')
        node._connection.enter_converse_cli.assert_called_once_with()
        self.assertEqual(text(sent), '')

    def test_f7_no_user_text_in_log(self):
        with self.assertLogs('PoPT', level='DEBUG') as cm:
            self.a.cli_exec(b'secret words\r')
        self.assertFalse(any('secret' in line for line in cm.output))
        self.assertTrue(any('len=' in line for line in cm.output))

    def test_f7_text_from_non_participant(self):
        self.lc.remove_participant(self.conn_a)
        self.sent_b.clear()
        self.lc.broadcast_to_channel(b'x\r', self.conn_a)                # was: AttributeError on None
        self.assertEqual(self.sent_b, [])

    def test_f8_same_ch_index_on_two_connections(self):
        # an L4 session or Telnet may carry the ch_index of an AX.25 connection
        c, _, sent_c = make_conv_cli(self.lc, 1, 'MD3CCC')
        self.assertEqual(self.lc.get_participant_count(), 3)
        self.a.cli_exec(b'Hello\r')
        self.assertIn('<md1aaa>: Hello', text(sent_c))
        self.assertIn('<md1aaa>: Hello', text(self.sent_b))


if __name__ == '__main__':
    unittest.main()
