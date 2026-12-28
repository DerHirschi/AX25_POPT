"""
'!<command>' in the converse runs a node command (TNN; R75 converse interop F3, KOORDINATION>TNC-35/36,
SECURITY>TNC-10): the rights of the node CLI of the user (read live), one command per line, an allowlist on the
resolved name, aliases closed, '!C' = clean logout first, then the connect; nothing to the channel or the links.
A real NodeCLI and a real LocalConverse on mocks, no PoPT. Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock, patch

from cli import cli_cmd_log as cmd_log
from cli.LocalConverse import LocalConverse
from cli.cli_frontends import cliConv
from cli.cli_frontends.cliConv import ConverseCLI, NODE_CMDS_OK
from test_converse_local import _CFG_PATCH, make_conv_cli, text
from cli_fake import make_cli

ALLOWED = ['QUIT', 'BYE', 'CONNECT', 'CONV', 'MH', 'HELP', 'ECHO', 'SYS', 'TIME']   # SHOUT: no NODE command


def setUpModule():
    _CFG_PATCH.start()


def tearDownModule():
    _CFG_PATCH.stop()


class _Base(unittest.TestCase):
    def setUp(self):
        self.lc = LocalConverse(None, hostname='md1nod')
        self.node, self.sent = make_cli('NODE', allowed=list(ALLOWED), call='MD1AAA')
        self.node.change_cli_state(1)           # the node prompt state, as when CONV was typed
        conn = self.node._connection
        conn.ch_index = 1
        conn.cli = self.node
        conn.cli_type = 'NODE'
        conn.call_unproven = False
        conn.call_by_line = False
        conn.own_port.popt_handler.get_loConverse.return_value = self.lc
        conn.own_port.popt_handler.userDB.get_entry.return_value = SimpleNamespace(Name='Max')
        with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''), \
                patch('cli.cli_main.BaycomLoginServer.BaycomLoginServer.is_auth',
                      new_callable=PropertyMock, return_value=False):
            self.conv = ConverseCLI(conn)
        self.conv._encoding = ('UTF-8', 'ignore')
        conn.cli = self.conv
        self.conn = conn
        self.b, self.conn_b, self.sent_b = make_conv_cli(self.lc, 2, 'MD2BBB')
        self.events = []
        cmd_log.add_listener(self.events.append)
        self.addCleanup(cmd_log.remove_listener, self.events.append)
        self.sent.clear()
        self.sent_b.clear()

    def logged(self, res=None):
        return [(e['cmd'], e['res'], e.get('via', '')) for e in self.events if res is None or e['res'] == res]


class Runs(_Base):
    def test_mh_only_to_the_user(self):
        with patch.object(self.node, '_cmd_mh', return_value='\r MH-LIST-OUT\r', create=True):
            self.node._command_set['MH'] = (self.node._command_set['MH'][0], self.node._cmd_mh,
                                            *self.node._command_set['MH'][2:])
            self.conv.cli_exec(b'!mh\r')
        self.assertIn('MH-LIST-OUT', text(self.sent))
        self.assertIn(('MH', cmd_log.RES_OK, 'converse'), self.logged())
        self.assertIs(self.conn.cli, self.conv)
        self.assertTrue(self.lc.is_participant(self.conn))
        self.assertEqual(text(self.sent_b), '')                  # nothing in the channel
        self.assertNotRegex(text(self.sent), r'\(\d\d:\d\d:\d\d\)>')   # no node prompt
        self.assertFalse(self.node.skip_prompt)

    def test_never_to_the_engine(self):
        with patch.object(self.lc, 'on_line') as on_line:
            self.conv.cli_exec(b'!time\r')
        on_line.assert_not_called()

    def test_engine_keeps_bang_as_text(self):
        """ a line from a link or the web goes to the engine only: there '!sys' is text, never a command """
        self.lc.on_line(self.conn_b, b'!sys')
        self.assertIn('!sys', text(self.sent))
        self.assertEqual(self.logged(), [])


class OneCommandPerLine(_Base):
    def test_cr_in_the_line_cut(self):
        self.conv._node_line(b'time\rquit')
        self.assertEqual([c for c, _r, _v in self.logged()], ['TIME'])
        self.assertIs(self.conn.cli, self.conv)

    def test_frame_with_second_line_is_text(self):
        self.conv.cli_exec(b'!time\rq\r')
        self.assertNotIn('QUIT', [c for c, _r, _v in self.logged()])
        self.assertIs(self.conn.cli, self.conv)
        self.assertIn('q', text(self.sent_b))                   # the 'q' was converse text

    def test_control_characters_refused(self):
        for line in (b'time\x1bq', b'time\x00', b'ti\x7fme'):
            with self.subTest(line=line):
                self.conv._node_line(line)
                self.assertIn('Control characters', text(self.sent))
                self.sent.clear()
        self.assertEqual(self.logged(), [])

    def test_tab_is_a_blank(self):
        self.conv._node_line(b'time\t')
        self.assertEqual([c for c, _r, _v in self.logged()], ['TIME'])


class Refused(_Base):
    def shortest(self, cmd):
        allowed = self.node.get_allowed_cmds()
        for n in range(1, len(cmd) + 1):
            if self.node.resolve(cmd[:n], allowed) == [cmd]:
                return cmd[:n]
        return cmd

    def test_state_changes_refused_by_their_shortest_form(self):
        for cmd in ('SYS', 'CONV', 'QUIT', 'BYE', 'ECHO'):
            with self.subTest(cmd=cmd):
                self.conv.cli_exec(b'!' + self.shortest(cmd).lower().encode() + b'\r')
                self.assertIn(f'{cmd} is not possible from the converse', text(self.sent))
                self.assertIs(self.conn.cli, self.conv)
                self.assertEqual(self.node.state_index, 1)
                self.sent.clear()
        self.assertEqual(self.logged(cmd_log.RES_OK), [])

    def test_not_allowed_is_unknown_like_the_node(self):
        self.node.rights_manager.get_allowed_cli_commands.return_value = ['QUIT', 'TIME']
        self.conv.cli_exec(b'!mh\r')
        self.assertIn(('MH', cmd_log.RES_DENIED, 'converse'), self.logged())
        self.assertEqual(self.logged(cmd_log.RES_OK), [])
        self.assertIn(self.node._unknown_cmd_text().strip(), text(self.sent))

    def test_rights_read_live(self):
        self.conv.cli_exec(b'!mh\r')
        self.node.rights_manager.get_allowed_cli_commands.return_value = ['QUIT']
        self.conv.cli_exec(b'!mh\r')
        self.assertEqual([r for c, r, _v in self.logged() if c == 'MH'], [cmd_log.RES_OK, cmd_log.RES_DENIED])

    def test_alias_refused(self):
        with patch.object(cliConv.cli_alias, 'expand', side_effect=lambda cfg, typ, w: 'MH' if w.upper() == 'XMH'
                          else ''):
            self.conv.cli_exec(b'!xmh\r')
        self.assertIn('alias works only outside the converse', text(self.sent))
        self.assertEqual(self.logged(), [])

    def test_own_station_alias_refused(self):
        with patch.object(self.node, '_local_stations', return_value=[{'call': 'MD4ST', 'alias': 'MYBBS'}]):
            self.conv.cli_exec(b'!mybbs\r')
            self.conv.cli_exec(b'!md4st\r')
        self.assertEqual(text(self.sent).count('alias works only outside the converse'), 2)

    def test_no_node(self):
        self.conv._prev_cli = None
        self.conv.cli_exec(b'!mh\r')
        self.assertIn('No node here', text(self.sent))

    def test_node_cli_not_in_its_command_state(self):
        self.node.change_cli_state(2)
        self.conv.cli_exec(b'!time\r')
        self.assertIn('No node here', text(self.sent))
        self.assertEqual(self.logged(), [])

    def test_flood(self):
        self.lc._engine.limits['rate_lines'] = 2
        for _n in range(4):
            self.conv.cli_exec(b'!time\r')
        self.assertEqual([c for c, _r, _v in self.logged()], ['TIME', 'TIME'])
        self.assertIn('Too many lines', text(self.sent))

    def test_flood_also_for_refused_lines(self):
        self.lc._engine.limits['rate_lines'] = 2
        for _n in range(5):
            self.conv.cli_exec(b'!sys\r')
            self.conv.cli_exec(b'!zzzz\r')
        self.assertEqual(len(self.logged()), 2)
        self.assertIn('Too many lines', text(self.sent))

    def test_allowlist_has_no_state_change(self):
        for cmd in ('QUIT', 'BYE', 'CONV', 'CONVERS', 'SYS', 'LOGOUT', 'ECHO', 'CONNECT', 'C!', 'ALIAS', 'GAME',
                    'POKER', 'MONITOR', 'TALK', 'FT', 'SHOUT', 'OP'):
            self.assertNotIn(cmd, NODE_CMDS_OK)


class Connect(_Base):
    def test_c_logs_out_first(self):
        seen = {}

        def fake_connect():
            seen['cli'] = self.conn.cli
            seen['in_conv'] = self.lc.is_participant(self.conn)
            return '\r CONNECT-STARTED\r'
        self.node._command_set['CONNECT'] = (self.node._command_set['CONNECT'][0], fake_connect,
                                             *self.node._command_set['CONNECT'][2:])
        self.conv.cli_exec(b'!c md2xyz\r')
        self.assertIs(seen['cli'], self.node)
        self.assertFalse(seen['in_conv'])
        self.assertRegex(text(self.sent_b), r'md1aaa@md1nod left channel 0')
        self.assertIn('Converse session terminated', text(self.sent))
        self.assertIn('CONNECT-STARTED', text(self.sent))
        self.assertIn(('CONNECT', cmd_log.RES_OK, 'converse'), self.logged())
        self.assertIs(self.conn.cli, self.node)


class Guard(_Base):
    def test_state_change_logs_out(self):
        def bad():
            self.node._crone_state_index = 100
            return ''
        self.node._command_set['TIME'] = (self.node._command_set['TIME'][0], bad,
                                          *self.node._command_set['TIME'][2:])
        with patch.object(cliConv.logger, 'error') as err:
            self.conv.cli_exec(b'!time\r')
        err.assert_called_once()
        self.assertFalse(self.lc.is_participant(self.conn))
        self.assertIs(self.conn.cli, self.node)

    def test_other_cli_took_over_sends_nothing(self):
        other = MagicMock()

        def take():
            self.conn.cli = other
            return ''
        self.node._command_set['TIME'] = (self.node._command_set['TIME'][0], take,
                                          *self.node._command_set['TIME'][2:])
        with patch.object(cliConv.logger, 'error'):
            self.conv.cli_exec(b'!time\r')
        self.assertIs(self.conn.cli, other)
        self.assertFalse(self.lc.is_participant(self.conn))
        self.assertNotIn('Converse session terminated', text(self.sent))


if __name__ == '__main__':
    unittest.main()
