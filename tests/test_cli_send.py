import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
SECURITY>CLI-21 / AX25-36: CLI output goes out with from_cli=True only where the connection class
takes it (marker SEND_FROM_CLI); L4, Telnet and local links keep their own signature.
"""
import unittest
from unittest.mock import MagicMock

from cli.cli_send import send_cli
from cli_fake import make_cli


class Ax25Like:
    SEND_FROM_CLI = True

    def __init__(self):
        self.sent = []

    def send_data(self, data, use_prp=False, from_cli=False):
        self.sent.append((data, use_prp, from_cli))
        return True


class L4Like:
    def __init__(self):
        self.sent = []

    def send_data(self, data, use_prp=False):       # no from_cli: a TypeError if it were passed
        self.sent.append((data, use_prp))
        return True


class TestSendCli(unittest.TestCase):
    def test_marker_class_gets_from_cli(self):
        conn = Ax25Like()
        send_cli(conn, b'x', use_prp=True)
        self.assertEqual(conn.sent, [(b'x', True, True)])

    def test_other_signatures_unchanged(self):
        conn = L4Like()
        send_cli(conn, b'x', use_prp=True)
        self.assertEqual(conn.sent, [(b'x', True)])

    def test_marker_only_on_the_class_and_only_true(self):
        mock = MagicMock()                              # a mock answers every attribute: never a marker
        send_cli(mock, b'x')
        mock.send_data.assert_called_once_with(b'x')
        conn = L4Like()
        conn.SEND_FROM_CLI = True                       # instance attribute is not the class marker
        send_cli(conn, b'y')
        self.assertEqual(conn.sent, [(b'y', False)])

    def test_cli_answer_goes_out_with_from_cli(self):
        """ the real CLI path: an answer of the node CLI on an AX.25 link carries from_cli=True """
        c, conn = make_cli('NODE')
        ax = Ax25Like()
        c._connection = ax
        c.send_output('ECHO C BOX\r')
        self.assertTrue(ax.sent)
        self.assertTrue(all(s[2] is True for s in ax.sent), ax.sent)


    def test_box_sends_go_through_send_cli(self):
        """ cliBOX (agreed with DEV-BBS, CLI-33): no direct send_data left in the CLI front ends """
        import os
        import re
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cli')
        for name in ('cli_frontends/cliBOX.py', 'cli_main/cliMain.py', 'LocalConverse.py'):
            with open(os.path.join(root, name), encoding='utf-8') as f:
                self.assertEqual(re.findall(r'\.send_data\(', f.read()), [], name)


if __name__ == '__main__':
    unittest.main()
