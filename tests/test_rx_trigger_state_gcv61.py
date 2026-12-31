""" GCV-61 (KOORDINATION>PRP-159/160, rule of the user): a file transfer header (#BIN#/AutoBIN, #DIDADIT#,
YAPP SI/RI) or a COMP request (//COMP 1, #HUF:ON#) of the peer starts something only where one is expected:
in the command state of the CLI or while an own command waits for the file (FS PUT / UPLOAD grant). Never in a mail
text (state 8), Converse, a chat, a game or the lobby - there it stays text. The SID of the first line (forward
COMP offer, comp.md 7) and switching off an active compression are not touched.
End to end: tests/test_cli_states_ft_trigger_tw.py (TESTWACHE-212). Here the gate itself. """
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_comp.conn_comp import ConnComp
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from cli import NoneCLI


def _conn(cli_obj):
    conn = AX25Conn.__new__(AX25Conn)
    conn.uid = 'MD2BBB:MD1AAA'
    conn.cli = cli_obj
    return conn


def _cli(name='BOX', state=1):
    return SimpleNamespace(cli_name=name, state_index=state)


class _Broken:
    cli_name = 'NODE'
    state_index = None          # a state machine whose state cannot be read


def _allowed(cli_obj, grant=None):
    with mock.patch.object(ax25Connection, 'pending_grant', return_value=grant):
        return AX25Conn._rx_triggers_allowed(_conn(cli_obj))


class TestGate(unittest.TestCase):
    def test_command_state_takes_triggers(self):
        for name in ('BOX', 'NODE', 'USER'):
            self.assertTrue(_allowed(_cli(name, 1)), name)

    def test_text_states_take_none(self):
        for state, where in ((8, 'mail text'), (20, 'game table'), (21, 'game lobby'), (10, 'APRS chat'),
                             (30, 'file area'), (50, 'SYS query'), (7, 'side stop'), (0, 'C-text')):
            self.assertFalse(_allowed(_cli('BOX', state)), where)

    def test_converse_and_chat_take_none(self):
        for name in ('CONV', 'MCAST', 'Task: CONV'):
            self.assertFalse(_allowed(_cli(name, 1)), name)

    def test_own_upload_command_waits(self):
        """ FS PUT / UPLOAD: the grant of the own command lets the file start, also outside state 1 """
        self.assertTrue(_allowed(_cli('NODE', 30), grant=object()))
        self.assertTrue(_allowed(_cli('BOX', 8), grant=object()))

    def test_operator_terminal_as_before(self):
        """ no CLI serves the peer (the operator talks to it): headers start a transfer as before """
        none = NoneCLI.__new__(NoneCLI)
        self.assertTrue(_allowed(none))
        self.assertTrue(_allowed(None))
        self.assertTrue(_allowed(SimpleNamespace(cli_conn_cleanup=lambda: None)))   # no state machine at all

    def test_unreadable_state_fail_closed(self):
        self.assertFalse(_allowed(_Broken()))


def _comp():
    return ConnComp(notice=lambda text: None, busy=lambda: False)


class TestCompRequests(unittest.TestCase):
    def test_request_read_in_command_state(self):
        comp = _comp()
        comp.rx(b'//COMP 1\r', requests=True)
        self.assertIsNotNone(comp.active())

    def test_request_line_in_text_state_stays_text(self):
        for line in (b'//COMP 1\r', b'#HUF:ON#\r'):
            comp = _comp()
            self.assertEqual(comp.rx(line, requests=False), line)
            self.assertIsNone(comp.active(), line)

    def test_sid_offer_of_the_first_line_stays(self):
        """ comp.md 7: the SID at the start offers COMP also when the CLI is not in state 1 yet """
        comp = _comp()
        comp.rx(b'[PoPT-1.0-C$]\r', requests=False)
        self.assertEqual(comp.start(), '')
        self.assertIsNotNone(comp.active())

    def test_switching_off_still_acts(self):
        comp = _comp()
        comp.rx(b'//COMP 1\r', requests=True)
        act = comp.active()
        self.assertIsNotNone(act)
        comp.rx(b'//COMP 0\r', requests=False)
        self.assertIsNone(comp.active())



class TestConnPassesTheFlag(unittest.TestCase):
    def test_comp_rx_of_the_connection(self):
        conn = _conn(None)
        seen = []
        conn.comp = SimpleNamespace(rx=lambda data, **kw: seen.append(kw) or bytes(data))
        AX25Conn._comp_rx(conn, b'x')
        AX25Conn._comp_rx(conn, b'x', requests=False)
        self.assertEqual(seen, [{}, {'requests': False}])

if __name__ == '__main__':
    unittest.main()
