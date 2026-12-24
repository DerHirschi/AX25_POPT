"""
Spec WEITER_CONNECT (spec/weiter-connect 19c79da9) section 8, PLAN-PROTOKOLL>AX25-47:
8.1 MUSS: after a call change by a node's line the CLI starts in state 1, never the SYS auto login (state 6), see
    test_ax25_fwd_connect_security_r43 (call_by_line, _reinit_cli); here once more on the switch itself.
8.2 SOLL: the TNN 1.79 prefix 'ALIAS:CALL>' ('XX:MD6NOD> Connected to YY:MD4XXX') for answers and end answers;
    a monitor line 'X>Y' stays none.
8.3 SOLL: end answers of the TNN manual; 'LOOP DETECTED' is a warning only. Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import command_target, fwd_state, is_end_answer, is_monitor_line, parse_answer
from test_ax25_fwd_connect_r42 import _Base


class TestPrefixGt(_Base):
    def test_connected_with_gt(self):
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'NOD:MD6NOD> Connected to XX:MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD4XXX', 'XX'))

    def test_reconnected_with_gt(self):
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'NOD:MD6NOD> Connected to MD4XXX\r'))
        self.send(b'QUIT\r')
        self.assertTrue(self.rx(b'NOD:MD6NOD> Reconnected to NOD:MD6NOD\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))   # the stored hop had no alias (PP AX25-50)

    def test_parse(self):
        self.assertEqual(parse_answer(b'XX:MD6NOD> Connected to YY:MD4XXX'), (False, 'MD4XXX', 'YY'))
        self.assertIsNone(parse_answer(b'MD6NOD> Connected to MD4XXX'))       # '>' only in the colon form
        self.assertIsNone(parse_answer(b'XX:MD6NOD>Connected to MD4XXX'))     # a space after '>'
        self.assertTrue(is_monitor_line(b'MD3OTH>MD4OTH: *** connected to MD1SYS'))
        self.assertIsNone(parse_answer(b'MD3OTH>MD4OTH: *** connected to MD1SYS'))


class TestEndAnswers(_Base):
    def test_end_answers_of_the_manual(self):
        for line in (b'*** Node not available', b'*** Node not avilabile', b'XX:MD6NOD> Node busy',
                     b'Link table full', b'*** Circuit table full', b'NOD:MD6NOD} Port not in use',
                     b'XX:MD6NOD> Busy from MD4XXX', b'*** failure with MD4XXX'):
            self.assertTrue(is_end_answer(line), line)

    def test_end_answer_ends_the_wait(self):
        self.send(b'C MD4XXX\r')
        self.assertFalse(self.rx(b'XX:MD6NOD> Node busy\r'))
        self.assertIsNone(fwd_state(self.conn).expect)
        self.assertFalse(self.rx(b'*** connected to MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_end_answers_end_at_a_word_end(self):        # PP AX25-50 NIT
        for line in (b'*** Node busyness', b'*** No routes here', b'XX:MD6NOD> port not in user list'):
            self.assertFalse(is_end_answer(line), line)
        self.assertTrue(is_end_answer(b'*** no route'))

    def test_loop_detected_is_a_warning(self):
        self.assertFalse(is_end_answer(b'*** LOOP DETECTED'))
        self.send(b'C MD4XXX\r')
        self.assertFalse(self.rx(b'*** LOOP DETECTED\r'))
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))


class TestPortAfterTheCall(_Base):
    """ live test TEST02/03 (22.12., KOORDINATION live hunt): TNN 1.79 wants 'C <call> <port>' ('Node / User
        unknown! Please specify port ... CONNECT MD4XXX axip'), the PoPT node 'C <call> [via ..] <port>'; such a
        command set no expectation, the link stayed on the node's call """

    def test_commands(self):
        for line, target in ((b'C MD4XXX 0', 'MD4XXX'), (b'C MD4XXX axip', 'MD4XXX'), (b'connect MD4XXX TestBBS', 'MD4XXX'),
                             (b'C MD4XXX via MD5DIG 3', 'MD4XXX'), (b'C MD4XXX via MD5DIG axip', 'MD4XXX'),
                             (b'C BOX 2', 'BOX'), (b'C 2 MD4XXX', 'MD4XXX'), (b'C MD4XXX via BOX', 'MD4XXX')):
            self.assertEqual(command_target(line), target, line)
        for line in (b'C MD4XXX ok', b'C MD4XXX 123', b'c box yes', b'C MD4XXX MD5DIG', b'C BOX axip', b'c ok', b'C MD4XXX via', b'C MD4XXX v'):
            self.assertIsNone(command_target(line), line)

    def test_at_most_one_port_word(self):
        """ R52-FWD-1 (WEITER_CONNECT 2.3): one port word after the call and its digis, nothing after it """
        for line in (b'C MD4XXX 2 3', b'C MD4XXX 2 axip', b'C MD4XXX V MD5DIG 2 3', b'c md4xxx 73 88',
                     b'C MD4XXX via MD5DIG 2 axip'):
            self.assertIsNone(command_target(line), line)
        for line in (b'C MD4XXX 2', b'C MD4XXX V MD5DIG axip', b'C 2 MD4XXX 3'):
            self.assertEqual(command_target(line), 'MD4XXX', line)

    def test_switch_with_port(self):
        self.send(b'C MD4XXX 2\r')
        self.assertFalse(self.rx(b'XX:MD6NOD> Downlink setup (axip) ...\r'))
        self.assertTrue(self.rx(b'*** Connected to MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD4XXX', ''))


class TestNoAutoLoginAfterASwitch(_Base):
    def test_switch_sets_call_by_line_and_the_cli_starts_in_state_1(self):
        self.conn.call_by_alias = self.conn.call_by_reconnect = self.conn.call_by_line = False
        cli_obj = mock.Mock()

        def reinit():
            stand_in = SimpleNamespace(cli_type=None, pipe=None, _init_cli=mock.Mock(), cli=cli_obj,
                                       user_db_ent=SimpleNamespace(sys_pw_autologin=True), call_unproven=False,
                                       call_by_line=self.conn.call_by_line)
            AX25Conn._reinit_cli(stand_in)
        self.conn._reinit_cli.side_effect = reinit
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        cli_obj.change_cli_state.assert_called_once_with(state=1)


if __name__ == '__main__':
    unittest.main()
