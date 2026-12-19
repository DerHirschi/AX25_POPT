"""Characterization tests of the local converse (cli/LocalConverse.py, cli/cli_frontends/cliConv.py).

Run without a running PoPT: connections, port handler and rights manager are mocks,
LocalConverse is the real class. Callsigns are invented (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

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
    conn.user_db_ent = SimpleNamespace(Encoding='UTF-8', software_str='', CText='', Language=1,
                                       cli_sidestop=0, sys_pw='', sys_pw_parm=[], TYP='', Name='x',
                                       bbs_newUser=False)
    sent = []
    conn.send_data.side_effect = lambda d, use_prp=False: sent.append(bytes(d))
    return conn, sent


def make_conv_cli(lc, ch_index, call, user_name='Max'):
    """ConverseCLI on a real LocalConverse. Returns (cli, conn, sent)."""
    conn, sent = make_conn(ch_index, call)
    handler = conn.own_port.popt_handler
    handler.get_loConverse.return_value = lc
    handler.get_routing_engine.return_value = None
    handler.userDB.get_entry.return_value = SimpleNamespace(Name=user_name) if user_name else None
    with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''):
        cli = ConverseCLI(conn)
    cli._encoding = ('UTF-8', 'ignore')
    cli.rights_manager = MagicMock()
    cli.rights_manager.get_allowed_cli_commands.return_value = list(CLI_DEF_CMD_CONV)
    conn.cli = cli
    return cli, conn, sent


def text(sent):
    return b''.join(sent).decode('UTF-8', 'replace')


class _Base(unittest.TestCase):
    def setUp(self):
        self.lc = LocalConverse(None)
        self.a, self.conn_a, self.sent_a = make_conv_cli(self.lc, 1, 'MD1AAA')
        self.b, self.conn_b, self.sent_b = make_conv_cli(self.lc, 2, 'MD2BBB')
        self.sent_a.clear()
        self.sent_b.clear()


class TestCharacterization(_Base):
    """Behaviour that V0 keeps unchanged."""

    def test_enter_sends_header_and_announces_join(self):
        lc = LocalConverse(None)
        a, _, sent_a = make_conv_cli(lc, 1, 'MD1AAA')
        self.assertIn('*** Looking up Converse-Mode', text(sent_a))
        _, _, _ = make_conv_cli(lc, 2, 'MD2BBB')
        out = text(sent_a)
        self.assertRegex(out, r'\*\*\* \(\d\d:\d\d:\d\d\) - 0:MD2BBB has joined the Converse\r')
        self.assertEqual(lc.get_participant_count(), 2)

    def test_channel_message_format(self):
        self.a.cli_exec(b'Hello\r')
        self.assertEqual(text(self.sent_b), '0:MD1AAA> Hello\r')
        self.assertEqual(self.sent_a, [])           # no echo to the sender

    def test_cmd_list_channels(self):
        self.a.cli_exec(b'/L\r')
        self.assertIn('Channel 0 (Default): 2 Member(s)', text(self.sent_a))

    def test_cmd_users(self):
        self.a.cli_exec(b'/U\r')
        out = text(self.sent_a)
        self.assertIn(' MD1AAA (Max)\r', out)
        self.assertIn(' MD2BBB (Max)\r', out)

    def test_cmd_help(self):
        self.a.cli_exec(b'/H\r')
        out = text(self.sent_a)
        for cmd in ('/L:', '/U:', '/H:', '/Q:'):
            self.assertIn(cmd, out)

    def test_cmd_quit_leaves_and_returns_to_prev_cli(self):
        prev = self.a._prev_cli
        self.a.cli_exec(b'/Q\r')
        self.assertIn('*** Converse session terminated.', text(self.sent_a))
        self.assertRegex(text(self.sent_b), r'0:MD1AAA is leaving the Converse\r')
        self.assertIs(self.conn_a.cli, prev)
        self.assertEqual(self.lc.get_participant_count(), 1)

    def test_unknown_command(self):
        self.a.cli_exec(b'/XYZ\r')
        self.assertEqual(self.sent_b, [])
        self.assertTrue(self.sent_a)


class TestFixes(_Base):
    """V0 fixes F1-F7 (report berichte/BERICHT_CONVERSE_ANALYSE.md, section 2.5)."""

    def test_f1_leave_only_once(self):
        # conn_cleanup() -> cli_conn_cleanup() runs on every cron tick in L3 state 0
        for _ in range(3):
            self.a.cli_conn_cleanup()
        out = text(self.sent_b)
        self.assertEqual(out.count('is leaving the Converse'), 1)
        self.assertNotIn('None:', out)
        self.assertEqual(self.lc.get_participant_count(), 1)

    def test_f1_cleanup_after_quit_is_silent(self):
        self.a.cli_exec(b'/Q\r')
        self.sent_b.clear()
        self.a.cli_conn_cleanup()
        self.assertEqual(self.sent_b, [])

    def _join_during_send(self, conn, sent):
        """While conn receives data, another participant joins (like a second port thread)."""
        def side_effect(d, use_prp=False):
            sent.append(bytes(d))
            if len(sent) == 1:
                new_conn, _ = make_conn(99, 'MD9NEW')
                self.lc.add_participant(new_conn)
        conn.send_data.side_effect = side_effect

    def test_f3_channel_message_while_member_joins(self):
        self._join_during_send(self.conn_b, self.sent_b)
        self.a.cli_exec(b'Hello\r')         # was: RuntimeError dictionary changed size during iteration
        self.assertIn('0:MD1AAA> Hello\r', text(self.sent_b))
        self.assertEqual(self.lc.get_participant_count(), 3)

    def test_f3_system_message_while_member_joins(self):
        self._join_during_send(self.conn_b, self.sent_b)
        _, _, _ = make_conv_cli(self.lc, 3, 'MD3CCC')
        self.assertEqual(self.lc.get_participant_count(), 4)

    def test_f3_threads(self):
        import threading
        errors = []

        def joiner():
            for i in range(100, 1100):
                c, _ = make_conn(i, 'MD3C%d' % i)
                self.lc.add_participant(c)
                self.lc.remove_participant(c)

        def talker():
            try:
                for _ in range(1000):
                    self.lc.broadcast_to_channel(b'x\r', self.conn_a)
            except RuntimeError as ex:
                errors.append(ex)

        threads = [threading.Thread(target=joiner), threading.Thread(target=talker)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_f2_line_split_over_frames(self):
        self.a.cli_exec(b'Hello Wor')
        self.assertEqual(self.sent_b, [])               # waits for the end of the line
        self.a.cli_exec(b'ld\r')
        self.assertEqual(text(self.sent_b), '0:MD1AAA> Hello World\r')

    def test_f2_line_endings(self):
        self.a.cli_exec(b'one\r\n')
        self.a.cli_exec(b'two\n')
        self.a.cli_exec(b'three\r')
        self.a.cli_exec(b'\n')                          # rest of a CRLF split over two frames
        self.assertEqual(text(self.sent_b), '0:MD1AAA> one\r0:MD1AAA> two\r0:MD1AAA> three\r')

    def test_f2_command_split_over_frames(self):
        self.a.cli_exec(b'/')
        self.a.cli_exec(b'L\r')
        self.assertIn('Channel 0 (Default)', text(self.sent_a))
        self.assertEqual(self.sent_b, [])

    def test_f2_overlong_line_is_passed_on(self):
        from cli.cli_frontends.cliConv import CONV_MAX_LINE
        self.a.cli_exec(b'x' * (CONV_MAX_LINE + 10))
        self.assertEqual(len(self.sent_b), 1)
        self.a.cli_exec(b'\r')
        self.assertEqual(len(self.sent_b), 2)

    def test_f4_text_and_command_in_one_frame(self):
        self.a.cli_exec(b'Hello\r/U\r')                 # text was lost before
        self.assertEqual(text(self.sent_b), '0:MD1AAA> Hello\r')
        self.assertIn(' MD2BBB (Max)', text(self.sent_a))

    def test_f4_two_commands_in_one_frame(self):
        self.a.cli_exec(b'/L\r/U\r')                    # only /L ran before
        out = text(self.sent_a)
        self.assertIn('Channel 0 (Default)', out)
        self.assertIn(' MD2BBB (Max)', out)

    def test_f4_every_text_line_gets_the_prefix(self):
        self.a.cli_exec(b'one\rtwo\r')
        self.assertEqual(text(self.sent_b), '0:MD1AAA> one\r0:MD1AAA> two\r')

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

    def test_f6_users_without_user_db_entry(self):
        lc = LocalConverse(None)
        a, _, sent_a = make_conv_cli(lc, 1, 'MD1AAA', user_name=None)     # get_entry() -> None
        sent_a.clear()
        a.cli_exec(b'/U\r')                                              # was: AttributeError
        self.assertIn(' MD1AAA\r', text(sent_a))

    def test_f7_no_user_text_in_log(self):
        with self.assertLogs('PoPT', level='DEBUG') as cm:
            self.a.cli_exec(b'secret words\r')
        self.assertFalse(any('secret' in line for line in cm.output))
        self.assertTrue(any('len=' in line for line in cm.output))

    def test_f7_text_from_non_participant(self):
        self.lc.remove_participant(self.conn_a)
        with self.assertLogs('PoPT', level='DEBUG') as cm:
            self.lc.broadcast_to_channel(b'x\r', self.conn_a)            # was: AttributeError on None
        self.assertFalse(any(line.startswith('ERROR') for line in cm.output))


if __name__ == '__main__':
    unittest.main()
