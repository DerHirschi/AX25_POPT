import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
TNN B points decided by the coordination: CON = CONNECT (C7), BYE from 3 letters (C12),
'Invalid command. Try HELP.' for an unknown command in the node CLI (C10).
"""
import unittest
from unittest import mock

from cli_fake import make_cli, resolve


class TestTnnB(unittest.TestCase):
    def test_con_is_connect(self):
        c, _ = make_cli('NODE')
        self.assertEqual(resolve(c, 'CON'), 'CONNECT')
        self.assertEqual(resolve(c, 'CONV'), 'CONV')
        self.assertEqual(resolve(c, 'CONVE'), 'CONVERS')

    def test_bye_from_three_letters(self):
        c, _ = make_cli('NODE')
        self.assertNotEqual(resolve(c, 'B'), 'BYE')          # a lone B: the list, no disconnect
        self.assertIn('BYE', resolve(c, 'B'))
        self.assertEqual(resolve(c, 'BY'), 'BYE')
        self.assertEqual(resolve(c, 'BYE'), 'BYE')
        self.assertEqual(resolve(c, 'Q'), 'QUIT')

    def test_unknown_text_like_tnn_in_the_node(self):
        with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''):
            c, _ = make_cli('NODE')
            self.assertEqual(c._unknown_cmd_text(), '\r # Invalid command. Try HELP.\r')
            box, _ = make_cli('BOX')
            self.assertIn('does not know this command', box._unknown_cmd_text())

    def test_station_utx_still_wins(self):
        with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value='Kenn ich nicht.'):
            c, _ = make_cli('NODE')
            self.assertIn('Kenn ich nicht.', c._unknown_cmd_text())


if __name__ == '__main__':
    unittest.main()
