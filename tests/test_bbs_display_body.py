"""
U5 (a), display only: mails stored before F1 have their text in the header column and an empty msg; R shows
the header without title, R: lines and From:/To: block. The DB is not changed. Calls invented (MD<n>xxx).
"""
import unittest

import cli  # noqa: F401  (import order)
from bbs.bbs_fnc import display_body
from test_bbs_guest_send import _box, _cmd

R1 = b'R:261201/1000Z @:MD2BBS.#AB.DEU.EU #:1234 [PoPTBOX]'
R2 = b'R:261201/0959Z @:MD3BBS.#CD.DEU.EU #:99 [FBB]'


class TestDisplayBody(unittest.TestCase):

    def test_mail_with_text_unchanged(self):
        self.assertEqual(display_body(b'Title\r\n' + R1, b'Hello\r\n'), b'Hello\r\n')
        self.assertEqual(display_body(b'whatever', 'Hi'), b'Hi')

    def test_old_short_pn_without_head_block(self):
        header = b'Port 1 down\r\n' + R1 + b'\r\n' + R2 + b'\r\nPort 1 is down since 10:00.\r\nSecond line'
        self.assertEqual(display_body(header, b'', 'Port 1 down'), b'Port 1 is down since 10:00.\rSecond line')
        self.assertEqual(display_body(header, None), b'Port 1 is down since 10:00.\rSecond line')

    def test_old_pn_with_head_block(self):
        header = (b'Hi\r' + R1 + b'\rFrom: MD5USR\rTo  : MD6USR\rText line 1\r\rText line 2\r')
        self.assertEqual(display_body(header, b'  \r\n', 'Hi'), b'Text line 1\r\rText line 2')

    def test_no_title_line_keeps_the_first_text_line(self):
        self.assertEqual(display_body(R1 + b'\nFirst\nSecond', b''), b'First\rSecond')
        self.assertEqual(display_body(b'First\nSecond', b'', subject='Other'), b'First\rSecond')

    def test_empty_stays_empty(self):
        self.assertEqual(display_body(b'', b''), b'')
        self.assertEqual(display_body(b'Title\r' + R1, b''), b'')


class TestBoxRead(unittest.TestCase):

    def test_r_shows_header_text_and_clean_addresses(self):
        c, bbs, _sent = _box(guest=False)
        header = b'Old\r\n' + R1 + b'\r\nOld text here'
        row = (7, '7_MD3\x1b]0;x\x07', 'MD3\x1b[2J', 'MD3BBS', 'MD4\x00X', 'EU', 10, 'Old', header, b'', '',
               '2026-12-22 10:00:00', '2026-12-22 10:00:01', 0, 'F', 'B')
        bbs.get_bl_msg_by_id.return_value = [row]
        out = _cmd(c, '_cmd_box_r', '7')
        self.assertIn('Old text here', out)
        self.assertNotIn('R:261201', out)
        self.assertFalse(any(ord(ch) < 32 and ch not in '\r\n' for ch in out), repr(out))
        self.assertIn('MD3?[2J', out)
        self.assertIn('7_MD3?]0;x?', out)


if __name__ == '__main__':
    unittest.main()
