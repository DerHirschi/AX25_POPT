import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Bug hunt against TNN (TEST02/03, client capture 22.12., DEV-CLI/mitschnitte): line input of the node CLI on every
way of the node connection matrix (L2, second port, digipeater, AXIP, L4, local, Telnet), through the real input
path. TNN: blanks before a command count for nothing, a line runs with its end of line only (pieces wait),
BS/DEL edit it, an over-long line is refused, 'B' logs out, an unknown word gives 'Invalid command'.
"""
import unittest
from unittest import mock

from tests import test_node_conn_matrix as M


def feed(c, chunks) -> str:
    conn = c._connection
    conn.sent.clear()
    with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', M._load):
        for ch in chunks:
            c.cli_exec(ch)
    return conn.text()


def node(way):
    c = M.make_node_cli(way, 'unknown')
    M.start(c)
    return c


class TestNodeLineWays(unittest.TestCase):
    def test_time_runs_once(self):
        long_line = b'TI ' + b'x' * 600 + b'\r'
        cases = {'blank': [b' TI\r'], 'tab': [b'\tTI\r'], 'pieces': [b'T', b'I', b'\r'], 'bs': [b'TIx\x08\r'],
                 'crlf': [b'TI\r\n'], 'lf': [b'TI\n'],
                 'long over frames': [long_line[i:i + 256] for i in range(0, len(long_line), 256)]}
        for way in M.WAYS:
            for label, chunks in cases.items():
                with self.subTest(way=way, case=label):
                    out = feed(node(way), chunks)
                    self.assertEqual(out.count('UTC'), 1, out)
                    self.assertNotIn('nvalid', out)

    def test_refusals_and_bye(self):
        for way in M.WAYS:
            with self.subTest(way=way):
                c = node(way)
                self.assertIn(c._getTabStr_CLI('cli_line_too_long'), feed(c, [b'TI ' + b'x' * 2000 + b'\r']))
                c = node(way)
                self.assertIn(c._unknown_cmd_text().strip(' #\r'), feed(c, [b'\xc3\xa4\r']))
                c = node(way)
                feed(c, [b'B\r'])
                self.assertEqual(c._crone_state_index, 100)


if __name__ == '__main__':
    unittest.main()
