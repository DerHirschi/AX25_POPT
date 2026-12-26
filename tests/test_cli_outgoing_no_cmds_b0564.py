"""
B-0564 (KOORDINATION>CORE-127): on a link we called, a CLI without prefix takes the other side's lines as text
(no command, no answer); on an incoming link it works as before. A node ID gets no bare 'N <name>' (PoPTNode reads
it as NODES). Built on the helpers of the Testwache test. Calls made up.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from cli import cli_winstop
from cli.cliStationIdent import get_station_id_obj
from tests.test_node_conn_matrix import _load, make_node_cli
from tests.test_proto_b0564_cli_pingpong_tw import outgoing_cli


def feed(c, data: bytes) -> str:
    c._connection.sent.clear()
    with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', _load):
        c.cli_exec(data)
    return c._connection.text()


class TestOutgoing(unittest.TestCase):
    def test_outgoing_node_cli_answers_no_line(self):
        a = outgoing_cli('NODE')
        for line in (b'N\r', b'?\r', b'MD2BBB} Invalid command\r', b'INFO\r', b'#REQUESTNAME:\r'):
            with self.subTest(line=line):
                self.assertEqual(feed(a, line), '')

    def test_incoming_node_cli_still_runs_commands(self):
        b = make_node_cli('L2', 'unknown')
        b.change_cli_state(1)
        self.assertNotEqual(feed(b, b'?\r'), '')

    def test_station_id_still_taken_on_outgoing(self):
        a = outgoing_cli('NODE')
        feed(a, b'{PoPT-2.127.66-4}\r')
        self.assertEqual(getattr(a.stat_identifier, 'typ', ''), 'SYSOP')


class TestNameMessage(unittest.TestCase):
    def test_node_id_gets_no_bare_name(self):
        for sid in ('{PoPTNode-2.127.66-4?}', '{WinSTOPNode-1.05-0?}'):
            with self.subTest(sid=sid):
                ident = get_station_id_obj(sid)
                self.assertEqual(cli_winstop.name_lines(ident, 'Otto', '', '', dict(cli_winstop.DEFAULTS)), '')

    def test_sysop_id_keeps_prefixed_name(self):
        ident = get_station_id_obj('{PoPT-2.127.66-4?}')
        self.assertTrue(cli_winstop.name_lines(ident, 'Otto', '', '', dict(cli_winstop.DEFAULTS)).startswith('\r//N Otto'))


if __name__ == '__main__':
    unittest.main()
