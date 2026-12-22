"""
cli.offer_notice(): safe delivery of one line from another user into a CLI connection (PRIO 79 C1,
used by TALK, CH and the game lobby). Real NodeCLI/BoxCLI on a fake connection; invented calls only.
"""
import unittest
from types import SimpleNamespace

from cli.cli_main import cliMain
from cli_fake import make_cli


def user_cli(typ='NODE'):
    c, sent = make_cli(typ)
    c._connection.cli = c                       # the CLI is active on its connection
    c._connection.LINK_Connection = None
    c._connection.is_incoming_conn = True
    c.change_cli_state(1)                       # command state (C-text skipped)
    return c, sent


def text(sent) -> str:
    return b''.join(sent).decode('utf-8', 'ignore')


class TestOfferNotice(unittest.TestCase):
    def test_clean_notice(self):
        self.assertEqual(cliMain.clean_notice(b'a\r\nb\tc\x07d'), 'a b cd')
        self.assertEqual(cliMain.clean_notice('  '), '')
        self.assertEqual(len(cliMain.clean_notice('x' * 999)), cliMain.NOTICE_MAX_LEN)

    def test_command_state_sends_at_once_with_prompt(self):
        c, sent = user_cli()
        self.assertTrue(c.offer_notice('TALK MD2ABC: hallo $ver'))
        out = text(sent)
        self.assertIn('\rTALK MD2ABC: hallo $ver\r', out)        # no variable expansion
        self.assertTrue(out.rstrip().endswith(')>'))              # prompt after the line

    def test_busy_input_keeps_lines_until_the_command_state(self):
        c, sent = user_cli()
        c.change_cli_state(3)                     # e.g. a login dialog: never in the middle
        for n in range(7):
            self.assertTrue(c.offer_notice(f'line {n}'))
        c.cli_cron()
        self.assertNotIn('line', text(sent))
        c.change_cli_state(1)
        c.cli_cron()
        out = text(sent)
        self.assertNotIn('line 0', out)           # only the newest NOTICE_QUEUE_MAX lines
        self.assertNotIn('line 1', out)
        for n in range(2, 7):
            self.assertIn(f'line {n}', out)
        sent.clear()
        c.cli_cron()
        self.assertEqual(text(sent), '')          # sent once

    def test_box_writing_a_mail_waits(self):
        c, sent = user_cli('BOX')
        c.change_cli_state(8)                     # BOX: writing a message
        self.assertTrue(c.offer_notice('GAME: invitation'))
        c.cli_cron()
        self.assertNotIn('invitation', text(sent))
        c.change_cli_state(1)
        c.cli_cron()
        self.assertIn('GAME: invitation', text(sent))

    def test_not_deliverable(self):
        c, sent = user_cli()
        self.assertFalse(c.offer_notice('\r\n'))
        c._connection.is_incoming_conn = False    # outgoing: the other side is no user of ours
        self.assertFalse(c.offer_notice('x'))
        c._connection.is_incoming_conn = True
        c._connection.cli = SimpleNamespace()     # another CLI took over (e.g. CONV)
        self.assertFalse(c.offer_notice('x'))
        self.assertEqual(text(sent), '')

    def test_linked_through_waits(self):
        c, sent = user_cli()
        c._connection.LINK_Connection = object()  # connected on to another station
        self.assertTrue(c.offer_notice('later'))
        c.cli_cron()
        self.assertNotIn('later', text(sent))

    def test_ch_uses_offer_notice(self):
        c, sent = user_cli()
        c._connection.ch_index = 1
        other, other_sent = user_cli()
        other.change_cli_state(3)
        c._port_handler.get_all_connections.return_value = {1: c._connection, 2: other._connection}
        c.cli_exec(b'CH 2 hallo\r')
        self.assertEqual(text(other_sent), '')                    # busy: nothing in the input
        other.change_cli_state(1)
        other.cli_cron()
        self.assertIn('CH 1 (MD1USR): hallo', text(other_sent))


if __name__ == '__main__':
    unittest.main()
