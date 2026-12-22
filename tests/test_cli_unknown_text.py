"""
Text for an unknown command (U1 decision 3, like TNN: a text, never a program). The station's file
<Call>.utx replaces the line 'unknown command'; empty or missing = the PoPT line. Ambiguous input
still lists the hits. Real NodeCLI on a fake connection; invented calls only.
"""
import unittest
from unittest.mock import patch

from cli_fake import make_cli


def run(c, sent, line: bytes) -> str:
    sent.clear()
    c.cli_exec(line + b'\r')
    return b''.join(sent).decode('utf-8', 'ignore')


class TestUnknownText(unittest.TestCase):
    def setUp(self):
        self.c, self.sent = make_cli('NODE')
        self.c.change_cli_state(1)
        self.files = {}
        p = patch.object(type(self.c), 'load_fm_file', lambda _self, name: self.files.get(name, ''))
        p.start()
        self.addCleanup(p.stop)
        self.default = self.c._getTabStr_CLI('cli_invalid_cmd')     # NODE: like TNN (TNN B C10)

    def test_without_file_the_popt_line(self):
        self.assertIn(self.default, run(self.c, self.sent, b'XYZZY'))
        self.files['MD1NODE.utx'] = ' \n'
        self.assertIn(self.default, run(self.c, self.sent, b'XYZZY'))

    def test_station_text_replaces_the_line(self):
        self.files['MD1NODE.utx'] = 'Kenne ich nicht.\nH oder ? zeigt die Befehle.\n'
        out = run(self.c, self.sent, b'XYZZY')
        self.assertIn('\rKenne ich nicht.\rH oder ? zeigt die Befehle.\r', out)
        self.assertNotIn(self.default, out)
        self.assertNotIn('XYZZY', out)                  # the typed word is never echoed

    def test_ambiguous_still_lists_the_hits(self):
        self.files['MD1NODE.utx'] = 'Kenne ich nicht.'
        out = run(self.c, self.sent, b'M')
        self.assertIn('MH', out)
        self.assertIn(self.c._getTabStr_CLI('cmd_not_known'), out)   # the list keeps its PoPT head

    def test_variables_of_the_c_text(self):
        self.files['MD1NODE.utx'] = 'Unbekannt, $destCall.'
        with patch('cli.cli_main.cliMain.replace_StringVARS', side_effect=lambda t, **kw: t.replace('$destCall', 'MD1USR')) as rv:
            out = run(self.c, self.sent, b'XYZZY')
        self.assertIn('Unbekannt, MD1USR.', out)
        rv.assert_called_once()


if __name__ == '__main__':
    unittest.main()
