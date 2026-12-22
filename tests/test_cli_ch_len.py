import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
CH <nr> <text>: one line at most TALK_MAX (200) characters like TALK (help talk, DOKU>CLI-7).
"""
import unittest
from unittest.mock import MagicMock

from cli.cli_commands.cli_cmd_tnn import TALK_MAX
from cli_fake import make_cli


class TestChLength(unittest.TestCase):
    def run_ch(self, text: bytes):
        c, _ = make_cli('NODE')
        c._port_handler = MagicMock()
        c._port_handler.get_all_connections.return_value = {}
        c.set_parameter([b'3'] + text.split(b' '))
        return c._cmd_ch(), c

    def test_too_long_refused_before_any_lookup(self):
        out, c = self.run_ch(b'x' * (TALK_MAX + 1))
        self.assertIn('Too long (max. 200 characters)', out)
        c._port_handler.get_all_connections.assert_not_called()

    def test_200_still_goes_on(self):
        out, c = self.run_ch(b'x' * TALK_MAX)
        self.assertNotIn('Too long', out)
        c._port_handler.get_all_connections.assert_called_once()


if __name__ == '__main__':
    unittest.main()
