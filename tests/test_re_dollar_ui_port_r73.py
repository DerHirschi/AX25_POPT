"""
R73 RE-DOLLAR, core/ui_port: leaks FILE_NAME / DIR_PART, net/api CALL_RE, net/client PIN_RE end in \\Z.
leaks: the file name classes took '\\n' too, so a value under a file name key with a host name after a newline
was not looked at for host names.
"""
import unittest

from re_dollar_helper import check_patterns

CASES = (
    ('core.ui_port.leaks', 'FILE_NAME', 'logbook.adi'),
    ('core.ui_port.leaks', 'DIR_PART', 'logbook_zip'),
    ('core.ui_port.net.api', 'CALL_RE', 'MD1ABC-1'),
    ('core.ui_port.net.client', 'PIN_RE', 'a' * 64),
)


class Patterns(unittest.TestCase):
    def test_trailing_newline(self):
        check_patterns(self, CASES)


class LeaksFileName(unittest.TestCase):
    def test_a_host_after_a_newline_is_found(self):
        from core.ui_port import leaks
        self.assertEqual(leaks.find_secrets({'file': 'logbook.adi'}), [])
        self.assertEqual(leaks.find_secrets({'file': 'logbook_zip/a.adi'}), [])
        self.assertIn(('file', 'host name'), leaks.find_secrets({'file': 'logbook.adi\nmail.example.org'}))
        self.assertIn(('file', 'host name'), leaks.find_secrets({'file': 'x\n/mail.example.org'}))

    def test_free_names_stay_free(self):
        from core.ui_port import leaks
        for name in ('DATEI.7PL', 'Mein Log 2026.adi', 'logbook_zip/a b.adi'):
            with self.subTest(name=name):
                self.assertTrue(leaks._is_file_name(name))


if __name__ == '__main__':
    unittest.main()
