import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R35 / TESTBBS>KOORDINATION-54 finding 4: a TNN guest (no SID, no PRP) connects to a PoPT CLI.
After its own ident line the CLI must answer commands at once and never wait for an answer of the
peer. The user CLI (ident '{PoPT-...}', type USER) is a terminal: commands need the prefix '//',
text without it is QSO text for the sysop (no answer by design). The node CLI ('{PoPTNode-...}')
answers 'V', 'I' like TNN. Invented calls only.
"""
import unittest

from cli_fake import make_cli


def session(typ):
    """ A real CLI session: connect (state 0 sends ident + C text), then the guest's lines """
    c, sent = make_cli(typ, call='MD1ABC')
    c.change_cli_state(0)
    c.cli_exec(b'')
    ident = b''.join(sent)
    sent.clear()
    return c, sent, ident


class TestGuestWithoutSid(unittest.TestCase):
    def test_node_answers_without_peer_sid(self):
        c, sent, ident = session('NODE')
        self.assertTrue(ident.startswith(b'{PoPTNode-'), ident[:30])
        self.assertEqual(c.state_index, 1)                      # command state, nothing awaited
        for line in (b'V\r', b'I\r', b'V\r'):
            c.cli_exec(line)
            self.assertTrue(b''.join(sent).strip(), line)       # an answer for every command
            sent.clear()
            self.assertEqual(c.state_index, 1)

    def test_user_cli_answers_with_prefix(self):
        c, sent, ident = session('SYSOP')
        self.assertTrue(ident.startswith(b'{PoPT-'), ident[:30])
        self.assertEqual(c.state_index, 1)
        c.cli_exec(b'V\r')                                       # QSO text: no answer, by design
        self.assertEqual(b''.join(sent), b'')
        c.cli_exec(b'//V\r')                                     # the command answers at once
        self.assertIn(b'Version', b''.join(sent))
        self.assertEqual(c.state_index, 1)

    def test_peer_text_before_first_command(self):
        # a TNN guest that sends its own C text / prompt line first: no wait for a SID either
        c, sent, _ = session('NODE')
        c.cli_exec(b'MD2GW:MD2NOD> \r')
        sent.clear()
        c.cli_exec(b'V\r')
        self.assertIn(b'Version', b''.join(sent))


if __name__ == '__main__':
    unittest.main()
