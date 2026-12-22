"""
Onward connect, Security bug hunt on r42 (SECURITY>AX25-36): MUSS 1 'reconnected to' took the call of the answer
line and armed the SYS auto login again (only a stored hop, KOORDINATION>AX25-46 / PP AX25-50: any hop below, also
without our leave command; no SYS auto login after any call change by a line); SOLL 2 line start faked over frame borders; SOLL 3 monitor payload; SOLL 4
'-0'; SOLL 5 AutoConnTask's exact destination replaced by the alias of its command; NIT 6 chat as alias, NIT 7
LF line ends, NIT 8 non ASCII command and the cut TX tail. Calls and aliases are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import RX_LINE_MAX, command_target, fwd_state
from test_ax25_fwd_connect_r42 import _Base


class _Sec(_Base):
    def setUp(self):
        super().setUp()
        self.conn.call_by_alias = False
        self.conn.call_by_reconnect = False
        self.conn.call_by_line = False

    def onward(self):
        """ start MD6NOD -> C BOX (MD1BBS) -> C MD1DX """
        self.send(b'C BOX\r')
        self.assertTrue(self.rx(b'*** connected to BOX:MD1BBS\r'))
        self.send(b'C MD1DX\r')
        self.assertTrue(self.rx(b'*** connected to MD1DX\r'))


class TestMust1Reconnected(_Sec):
    def test_alias_hit_with_another_call_not_taken(self):
        self.onward()
        self.send(b'B\r')
        self.assertFalse(self.rx(b'*** reconnected to BOX:MD1SYS\r'))
        self.assertEqual(self.remote(), ('MD1DX', ''))
        self.assertTrue(self.rx(b'*** reconnected to BOX:MD1BBS\r'))
        self.assertEqual(self.remote(), ('MD1BBS', 'BOX'))
        self.assertTrue(self.conn.call_by_reconnect)
        self.assertTrue(self.conn.call_by_alias)            # the hop's own state (typed alias)

    def test_back_over_two_hops_takes_the_stored_start_call(self):
        self.onward()
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD-0\r'))     # the start call, two hops down
        self.assertEqual(self.remote(), ('MD6NOD', ''))                # SOLL 4: -0 dropped
        self.assertEqual(fwd_state(self.conn).hops, [])                # the hops above it are gone
        self.assertIs(self.conn.call_by_alias, False)
        self.assertTrue(self.conn.call_by_reconnect, 'back on the start call by a line: unproven')

    def test_alias_only_names_the_alias_of_the_hop(self):
        self.onward()
        self.assertFalse(self.rx(b'*** reconnected to XBOX\r'))
        self.assertTrue(self.rx(b'*** reconnected to BOX\r'))           # the node names the alias only
        self.assertEqual(self.remote(), ('MD1BBS', 'BOX'))
        self.send(b'BYE\r')
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_reconnected_without_hops(self):
        self.send(b'B\r')
        self.assertFalse(self.rx(b'*** reconnected to MD6NOD\r'))
        self.assertIs(self.conn.call_by_reconnect, False)

    def test_a_new_onward_connect_is_no_reconnect(self):
        self.onward()
        self.send(b'B\r')
        self.assertTrue(self.rx(b'*** reconnected to BOX:MD1BBS\r'))
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.assertIs(self.conn.call_by_reconnect, False)

    def test_no_sys_auto_login_on_an_unproven_call(self):
        for unproven, by_line, state in ((True, True, 1), (False, True, 1), (False, False, 6)):
            conn = SimpleNamespace(cli_type=None, pipe=None, _init_cli=mock.Mock(), cli=mock.Mock(),
                                   user_db_ent=SimpleNamespace(sys_pw_autologin=True), call_unproven=unproven,
                                   call_by_line=by_line)
            AX25Conn._reinit_cli(conn)
            conn.cli.change_cli_state.assert_called_once_with(state=state)

    def test_call_unproven(self):
        for alias, reconnect, unproven in ((False, False, False), (True, False, True), (False, True, True)):
            conn = SimpleNamespace(call_by_alias=alias, call_by_reconnect=reconnect)
            self.assertIs(AX25Conn.call_unproven.fget(conn), unproven)
        self.assertIs(AX25Conn.call_unproven.fget(SimpleNamespace()), False)


class TestReconnectAnyHop(_Sec):
    """ KOORDINATION>AX25-46, PLAN-PROTOKOLL>AX25-50, SECURITY>AX25-39: a reconnect to any hop below counts, also
        without our leave command (the remote side ends by itself); a call never on the stack never """

    def test_without_a_leave_command_taken(self):
        self.onward()
        self.assertTrue(self.rx(b'*** reconnected to BOX:MD1BBS\r'))
        self.assertEqual(self.remote(), ('MD1BBS', 'BOX'))
        self.assertTrue(AX25Conn.call_unproven.fget(self.conn))

    def test_remote_side_leaves_then_a_new_onward_connect(self):
        """ PP's case: MD4XXX leaves by itself; the call must not stay, nor land on the stack """
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))
        self.send(b'C MD5YYY\r')
        self.assertTrue(self.rx(b'*** connected to MD5YYY\r'))
        self.assertEqual([h[0] for h in fwd_state(self.conn).hops], ['MD6NOD'])
        self.send(b'B\r')
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_never_a_call_that_was_not_on_the_stack(self):
        self.onward()
        for line in (b'*** reconnected to MD9BAD\r', b'*** reconnected to MD1DX\r', b'*** reconnected to MD6NOD-1\r'):
            self.assertFalse(self.rx(line), line)
        self.assertEqual(self.remote(), ('MD1DX', ''))

    def test_foreign_line_back_to_the_start_call_unproven_no_state_6(self):
        """ Security AX25-39 condition 4: a foreign 'reconnected to <start call>' without a leave command """
        cli_obj = mock.Mock()

        def reinit():
            stand_in = SimpleNamespace(cli_type=None, pipe=None, _init_cli=mock.Mock(), cli=cli_obj,
                                       user_db_ent=SimpleNamespace(sys_pw_autologin=True),
                                       call_unproven=AX25Conn.call_unproven.fget(self.conn),
                                       call_by_line=self.conn.call_by_line)
            AX25Conn._reinit_cli(stand_in)
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.conn._reinit_cli.side_effect = reinit
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))
        self.assertTrue(AX25Conn.call_unproven.fget(self.conn))
        cli_obj.change_cli_state.assert_called_once_with(state=1)

    def test_call_by_line_stays_for_the_whole_connection(self):
        """ Security AX25-39 condition 1 """
        self.onward()
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD\r'))
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.assertIs(self.conn.call_by_line, True)

    def test_info_line_with_old_and_new_call(self):
        self.onward()
        from cfg import log_helpers
        with mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle()), \
                self.assertLogs('PoPT', 'INFO') as cm:
            self.assertTrue(self.rx(b'*** reconnected to BOX:MD1BBS\r'))
        self.assertTrue(any('MD1DX -> back to MD1BBS' in line for line in cm.output), cm.output)


class TestFromCli(unittest.TestCase):
    """ Security AX25-36 (open question), DEV-CLI CLI>AX25-8: on an outgoing link with cli_remote our CLI runs the
        remote side's lines (ECHO 'C BOX') and sends them over send_data: from_cli=True is no command of ours """

    def conn(self):
        return SimpleNamespace(_await_disco=False, ft_obj=None, _link_holder_reset=mock.Mock(), is_incoming_conn=False,
                               tx_buf_rawData=mock.Mock(), _send_gui_QSO_tx=mock.Mock())

    def test_cli_text_sets_nothing(self):
        conn = self.conn()
        self.assertTrue(AX25Conn.send_data(conn, b'C BOX\r', from_cli=True))
        self.assertIsNone(fwd_state(conn).expect)
        self.assertTrue(AX25Conn.SEND_FROM_CLI)

    def test_operator_line_split_by_cli_text_is_none(self):
        conn = self.conn()
        AX25Conn.send_data(conn, b'C MD4')
        AX25Conn.send_data(conn, b'ECHO text\r', from_cli=True)
        AX25Conn.send_data(conn, b'XXX\r')
        self.assertIsNone(fwd_state(conn).expect)
        AX25Conn.send_data(conn, b'C MD4XXX\r')                 # a whole line after the CLI text counts
        self.assertEqual(fwd_state(conn).expect['target'], 'MD4XXX')


class TestSoll2LineStart(_Sec):
    def test_line_start_over_frame_borders(self):
        self.send(b'C BOX\r')
        self.assertFalse(self.rx(b'hello world foreign '))
        self.assertFalse(self.rx(b'*** connected to MD1SYS\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))
        self.assertTrue(self.rx(b'*** connected to BOX:MD1BBS\r'))

    def test_after_an_emptied_last_frame(self):
        self.send(b'C BOX\r')
        self.assertFalse(self.rx(b'foreign text '))
        self.conn.rx_buf_last_data = bytearray()            # FT/PRP emptied it before R43
        self.assertFalse(self.rx(b'*** connected to MD1SYS\r'))

    def test_data_that_went_past(self):
        self.send(b'C BOX\r')
        fwd_state(self.conn).rx_gap()                        # file transfer, PRP, BBS forward
        self.assertFalse(self.rx(b'*** connected to MD1SYS\r'))
        self.assertTrue(self.rx(b'*** connected to BOX:MD1BBS\r'))

    def test_overlong_line(self):
        self.send(b'C BOX\r')
        self.assertFalse(self.rx(b'x' * (RX_LINE_MAX + 1)))
        self.assertFalse(self.rx(b'*** connected to MD1SYS\r'))

    def test_split_answer_still_taken(self):
        self.send(b'C MD4XXX\r')
        self.assertFalse(self.rx(b'*** connected '))
        self.assertTrue(self.rx(b'to MD4XXX\r'))
        self.assertEqual(self.log_book.info.call_count, 1)

    def test_lf_line_ends(self):
        """ NIT 7 """
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\n'))
        self.send(b'C MD5YYY\r')
        self.assertTrue(self.rx(b'*** connected to MD5YYY\r\n'))
        self.assertEqual(self.remote(), ('MD5YYY', ''))


class TestSoll3Monitor(_Sec):
    def test_payload_after_a_head(self):
        self.send(b'C BOX\r')
        self.assertFalse(self.rx(b'fm MD3OTH to MD4OTH ctl I00^ pid F0\r*** connected to MD1SYS\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_head_at_the_end_of_a_frame(self):
        self.send(b'C BOX\r')
        self.assertFalse(self.rx(b'fm MD3OTH to MD4OTH ctl I00^ pid F0\r'))
        self.assertFalse(self.rx(b'*** connected to MD1SYS\r'))
        self.assertTrue(self.rx(b'*** connected to BOX:MD1BBS\r'))


class TestSoll4Ssid0(_Sec):
    def test_connected_to_with_ssid_0(self):
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX-0\r'))
        self.assertEqual(self.remote(), ('MD4XXX', ''))


class TestSoll5ExplicitTarget(_Sec):
    def test_alias_command_keeps_the_exact_destination(self):
        AX25Conn.expect_onward_connect(self.conn, 'MD1BBS')
        self.send(b'C BOX\r')
        self.assertEqual(fwd_state(self.conn).expect['target'], 'MD1BBS')
        self.assertFalse(self.rx(b'*** connected to MD1SYS\r'))
        self.assertTrue(self.rx(b'*** connected to BOX:MD1BBS\r'))
        self.assertIs(self.conn.call_by_alias, False)

    def test_a_call_command_replaces_it(self):
        AX25Conn.expect_onward_connect(self.conn, 'MD1BBS')
        self.send(b'C MD4XXX\r')
        self.assertEqual(fwd_state(self.conn).expect['target'], 'MD4XXX')

    def test_typed_alias_then_alias(self):
        self.send(b'C BOX\r')
        self.send(b'C DIGI\r')
        self.assertEqual(fwd_state(self.conn).expect['target'], 'DIGI')


class TestNits(_Sec):
    def test_chat_is_no_alias(self):
        """ NIT 6 """
        for line in (b'c ok', b'co hi', b'C 123', b'c no', b'conn ja', b'C CUL'):
            self.assertIsNone(command_target(line), line)
        for line, target in ((b'C BOX', 'BOX'), (b'C DB0ABC', 'DB0ABC'), (b'C HAM2', 'HAM2'), (b'C 2 BOX', 'BOX')):
            self.assertEqual(command_target(line), target)

    def test_non_ascii_command(self):
        """ NIT 8 """
        self.assertIsNone(command_target(b'\xc3C MD1ABC'))
        self.assertIsNone(command_target('C MD1ÄBC'.encode('latin-1')))

    def test_cut_tx_tail_is_no_line_start(self):
        """ NIT 8 """
        self.send(b'x' * 300)
        self.send(b'C MD4XXX\r')
        self.assertIsNone(fwd_state(self.conn).expect)
        self.send(b'C MD4XXX\r')
        self.assertEqual(fwd_state(self.conn).expect['target'], 'MD4XXX')


if __name__ == '__main__':
    unittest.main()
