import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
User-DB sync (DEV-UserDB A3 S0): what a station sets about itself (NAME, QTH, LOC, ZIP, PRMAIL, WEB
and the WinSTOP forms CITY, LOCATOR) is marked with the source 'U' via USER_DB.note_local_edit.
Without that method (branch without DEV-UserDB's commit) nothing changes. Invented calls only.
"""
import unittest
from types import SimpleNamespace

from cli_fake import make_cli


def run(c, sent, line: bytes) -> str:
    sent.clear()
    c.cli_exec(line + b'\r')
    return b''.join(sent).decode('utf-8', 'ignore')


class TestSelfEditSource(unittest.TestCase):
    def setUp(self):
        self.c, self.sent = make_cli('SYSOP', call='MD2USR')
        self.c.change_cli_state(1)
        ent = self.c._user_db_ent
        ent.call_str, ent.Distance, ent.last_edit = 'MD2USR', 0, ''
        for f in ('QTH', 'LOC', 'ZIP', 'PRmail', 'Email', 'HTTP'):
            setattr(ent, f, '')
        self.db = self.c._user_db_cmds._user_db

    def test_self_set_fields_get_source_u(self):
        for line in (b'//NAME Erna', b'//QTH Testort', b'//LOC JO11BB', b'//ZIP 12345',
                     b'//PRMAIL MD2USR@MD2BBS', b'//WEB example.invalid', b'//CITY Neustadt',
                     b'//LOCATOR JO22CC'):
            self.db.note_local_edit.reset_mock()
            run(self.c, self.sent, line)
            self.db.note_local_edit.assert_called_once_with('MD2USR', 'U')

    def test_query_and_email_not_marked(self):
        run(self.c, self.sent, b'//NAME')                   # only shows the value
        run(self.c, self.sent, b'//EMAIL md2usr@example.invalid')
        self.db.note_local_edit.assert_not_called()

    def test_without_the_method_nothing_breaks(self):
        self.c._user_db_cmds._user_db = SimpleNamespace(set_distance=lambda call: None)
        self.assertIn('Erna', run(self.c, self.sent, b'//NAME Erna'))
        self.assertEqual(self.c._user_db_ent.Name, 'Erna')


if __name__ == '__main__':
    unittest.main()
