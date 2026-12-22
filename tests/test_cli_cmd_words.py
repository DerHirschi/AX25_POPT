import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
TNN A C6: several blanks or a tab between the words of a command are one separator ('C  MD3XYZ',
'C<TAB>MD3XYZ'); free text still comes unchanged from raw_input.
"""
import unittest

from cli.cli_main.cliMain import _cmd_words
from cli_fake import make_cli


class TestCmdWords(unittest.TestCase):
    def test_words(self):
        self.assertEqual(_cmd_words(b'C  MD3XYZ'), [b'C', b'MD3XYZ'])
        self.assertEqual(_cmd_words(b'C\tMD3XYZ \t 2'), [b'C', b'MD3XYZ', b'2'])
        self.assertEqual(_cmd_words(b'  MH'), [b'MH'])
        self.assertEqual(_cmd_words(b''), [])

    def parse(self, line: bytes):
        c, _ = make_cli('NODE')
        c._input = line
        c._is_prefix()
        return c

    def test_node_cli_parses_like_tnn(self):
        for line in (b'C  MD3XYZ\r', b'C\tMD3XYZ\r', b' C MD3XYZ \r', b'c MD3XYZ\r'):
            c = self.parse(line)
            self.assertEqual((c._cmd, c._parameter), (b'C', [b'MD3XYZ']), line)

    def test_empty_line_is_no_command(self):
        for line in (b'\r', b'', b'  \r', b'\t\r'):
            c = self.parse(line)
            self.assertEqual((c._cmd, c._parameter), (b'', []), line)

    def test_connect_with_two_blanks_reaches_the_call(self):
        """ before: 'Invalid call' (the empty word was the call) """
        c, _ = make_cli('NODE')
        c.cli_exec(b'\r')
        out = c.cli_exec(b'C  MD3XYZ\r') or ''
        self.assertNotIn('nvalid', str(out))


if __name__ == '__main__':
    unittest.main()
