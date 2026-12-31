"""
GCV-62 (TESTWACHE 207-M1 TW207-M1-F1, 31.12.): the talk mode ends by itself when the partner goes - help talk.txt:
"Ende mit /Q oder Strg-Z; nach 10 Minuten ohne Eingabe oder wenn die Station geht, endet es von selbst."
Before the fix it ended only at the next own line (cli_cmd_tnn.talk_state). Now the CLI cron (1 s) checks it.
Stand-in CLI of tests/test_cli_tnn_cmds.py.
"""
import unittest

from cli.cli_commands import cli_cmd_tnn as T
from cli_fake import make_cli
from test_cli_tnn_cmds import conn


class TalkPartnerGoes(unittest.TestCase):
    def setUp(self):
        self.c, self.sent = make_cli('NODE')
        self.c.change_cli_state(0)
        self.c.cli_exec(b'')
        self.others = {1: conn('MD2ABC'), 2: conn('MD2XYZ')}
        self.others[0] = self.c._connection
        self.c._port_handler.get_all_connections.return_value = self.others
        self.c.cli_exec(b'TALK MD2ABC\r')
        self.assertEqual(self.c.state_index, T.TALK_STATE)
        self.sent.clear()

    def text(self):
        return b''.join(self.sent).decode('utf-8', 'ignore')

    def test_cron_ends_without_own_line(self):
        del self.others[1]
        self.c.cli_cron()
        self.assertIn('partner is gone', self.text())
        self.assertNotIn('no input', self.text())
        self.assertEqual(self.c.state_index, 1)

    def test_partner_there_talk_goes_on(self):
        for _ in range(3):
            self.c.cli_cron()
        self.assertEqual(self.text(), '')
        self.assertEqual(self.c.state_index, T.TALK_STATE)

    def test_ended_once(self):
        del self.others[1]
        self.c.cli_cron()
        self.c.cli_cron()
        self.assertEqual(self.text().count('ended'), 1)

    def test_idle_still_ends(self):
        self.c._tnn_cmds._talk_last -= T.TALK_IDLE + 1
        self.c.cli_cron()
        self.assertIn('no input', self.text())
        self.assertEqual(self.c.state_index, 1)


if __name__ == '__main__':
    unittest.main()
