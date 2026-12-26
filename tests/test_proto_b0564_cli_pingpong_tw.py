"""
B-0564 (find of DEV-UserDB, nachgestellt by DEV-Testwache): two PoPT with the NODE CLI, A calls B. Both consoles
answer the other side's prompt with 'Invalid command' without end (~110 KB per direction in 2 min), the link
is full. With A as USER CLI it stays quiet.

Cause (R67): the outgoing connection gets the station CLI too (AX25Conn.__init__: _init_cli, state 1 = command
handler, when not rx). The NODE CLI has no prefix (prefix b''), so every line B sends (identity line, C-text,
prompt, 'Invalid command') is a command on A, and A's answer is a command on B. The USER CLI has prefix '//':
B's lines are chat for it, it answers nothing.
Expected (not yet checked against the TNN handbook / an FBB capture): the side that called interprets nothing
the called station sends; only the caller's own operator types commands.
Second point (seen here): on a PoPT ident A's software identifier sends its name ('N <name>'); a NODE CLI on B
reads 'N' as NODES ('No entry for: ...'). Not asserted here.

The test wires two real CLIs back to back on the strict fake connections of tests/conn_matrix_fake (B incoming,
started with its C-text as after the SABM; A outgoing, state 1 as _init_cli sets it) and pumps what each
sends into the other, 40 rounds. Required: after B's greeting A answers no line of B as a command, the
exchange is over. Counter-check: A as USER CLI -> quiet (green today). On R67 the NODE case is red.
Invented calls only (MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from tests import conn_matrix_fake as cmf
from tests.test_node_conn_matrix import _load, make_node_cli

ROUNDS = 40


def outgoing_cli(kind):
    """ A: the connection A built (is_incoming_conn False), its station CLI in state 1 as _init_cli leaves it """
    if kind == 'NODE':
        a = make_node_cli('L2', 'unknown')
    else:
        from cli.cli_frontends.cliSYSOP import UserCLI
        conn = cmf.FakeConn('L2', 'unknown', cli_typ='USER')
        conn.is_tx_buff_empty = lambda: True
        with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', _load):
            a = UserCLI(conn)
        a._encoding = ('UTF-8', 'ignore')
    conn = a._connection
    conn.is_incoming_conn = conn._incoming_conn = False
    a.change_cli_state(1)
    return a


def pump(a, b, rounds=ROUNDS):
    """ B greets (state 0 like after the SABM); then what one side sends is the other side's input """
    sent_a, sent_b = 0, 0
    b._connection.sent.clear()
    with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', _load):
        b._s0()
        to_a = b._connection.text()
        sent_b += len(to_a)
        for _ in range(rounds):
            a._connection.sent.clear()
            if to_a:
                a.cli_exec(to_a.encode())
            to_b = a._connection.text()
            sent_a += len(to_b)
            b._connection.sent.clear()
            if to_b:
                b.cli_exec(to_b.encode())
            to_a = b._connection.text()
            sent_b += len(to_a)
            if not to_a and not to_b:
                break
    return sent_a, sent_b


class PingPong(unittest.TestCase):
    def test_user_cli_outgoing_stays_quiet(self):
        """ counter-check (UserDB: quiet with A as USER CLI) """
        sent_a, sent_b = pump(outgoing_cli('USER'), make_node_cli('L2', 'unknown'))
        self.assertLessEqual(sent_a, len('\rN Opa\r'), 'the USER CLI sends at most its name once (PoPT ident)')
        self.assertLess(sent_b, 1000, 'and the exchange ends')

    def test_node_cli_outgoing_does_not_answer_the_called_station(self):
        a, b = outgoing_cli('NODE'), make_node_cli('L2', 'unknown')
        sent_a, sent_b = pump(a, b)
        self.assertLessEqual(sent_a, len('\rN Opa\r'), f'A answered B: {sent_a} bytes from A, {sent_b} from B in {ROUNDS} rounds')

    def test_node_cli_outgoing_exchange_ends(self):
        """ the weaker form: whatever A does, the exchange must not go on (no link full of 'Invalid command') """
        sent_a, sent_b = pump(outgoing_cli('NODE'), make_node_cli('L2', 'unknown'))
        _, sent_b1 = pump(outgoing_cli('NODE'), make_node_cli('L2', 'unknown'), rounds=1)
        self.assertLess(sent_b, sent_b1 + 200, f'B kept sending: {sent_b} bytes after {ROUNDS} rounds')


if __name__ == '__main__':
    unittest.main()
