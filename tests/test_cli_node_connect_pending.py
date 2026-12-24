import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Input while the onward connect of the node is set up, like TNN (TEST03 22.12., client captures
DEV-CLI/mitschnitte/tnn03_connect_pending*.jsonl; handbook 1.79mh05: any input cancels, an empty line is enough):
a line cancels the setup without a word and then runs as a command line (TI, MH, a new C, B logs out), an unknown
word gives only the prompt, several lines of a frame all run, a piece without end of line waits for it.
On every way of the node connection matrix.
"""
import re
import unittest
from unittest import mock

from tests import test_node_conn_matrix as M


class TestInputWhileConnecting(unittest.TestCase):
    def setUp(self):
        self.matrix = M.TestConnectMatrix('test_input_while_setting_up_aborts')
        self.matrix.setUp()
        self.addCleanup(getattr(self.matrix, 'doCleanups'))

    def setup_link(self, way='L2'):
        c = self.matrix._cli(way)
        M.run(c, 'C MD7TGT')
        self.assertEqual(c.state_index, 4)
        return c

    @staticmethod
    def feed(c, *chunks) -> str:
        conn = c._connection
        conn.sent.clear()
        with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', M._load):
            for chunk in chunks:
                c.cli_exec(chunk)
        return conn.text()

    def test_a_command_line_cancels_and_runs(self):
        for way in M.WAYS:
            with self.subTest(way=way):
                c = self.setup_link(way)
                out = self.feed(c, b'TI\r')
                c._connection.link_disco.assert_called()
                self.assertEqual(c.state_index, 1)
                self.assertEqual(out.count('UTC'), 1, out)
                self.assertRegex(out, M.PROMPT_RE)

    def test_unknown_word_and_empty_line_only_prompt(self):
        for chunk in (b'xyz\r', b'\r', b' \r', b'\r\n'):
            with self.subTest(chunk=chunk):
                c = self.setup_link()
                out = self.feed(c, chunk)
                c._connection.link_disco.assert_called()
                self.assertNotIn(c._unknown_cmd_text().strip(' #\r'), out)
                self.assertEqual(len(re.findall(M.PROMPT_RE, out)), 1, out)

    def test_piece_waits_for_its_end_of_line(self):
        c = self.setup_link()
        self.assertEqual(self.feed(c, b'T'), '')
        c._connection.link_disco.assert_not_called()
        self.assertEqual(c.state_index, 4)
        out = self.feed(c, b'I\r')
        c._connection.link_disco.assert_called()
        self.assertEqual(out.count('UTC'), 1, out)

    def test_every_line_of_the_frame_runs(self):
        c = self.setup_link()
        out = self.feed(c, b'TI\rTI\r')
        self.assertEqual(out.count('UTC'), 2, out)

    def test_line_after_the_connect_in_the_same_frame_cancels_it(self):
        c = self.matrix._cli('L2')
        out = self.feed(c, b'C MD7TGT\rTI\r')
        c._connection.link_disco.assert_called()
        self.assertEqual(c.state_index, 1)
        self.assertEqual(out.count('UTC'), 1, out)

    def test_b_logs_out(self):
        c = self.setup_link()
        self.feed(c, b'B\r')
        c._connection.link_disco.assert_called()
        self.assertEqual(c._crone_state_index, 100)


if __name__ == '__main__':
    unittest.main()
