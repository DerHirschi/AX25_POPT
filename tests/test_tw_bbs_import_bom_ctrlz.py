"""
Testwache R73 (KOORDINATION with DEV-BBS, import F8/F9): BLIND tests of the mail import. A UTF-8 BOM at the start
of the file is skipped and the file imports normally; a DOS ^Z (0x1A) after the last /EX is the end of the file
(also with line ends or more ^Z after it); a ^Z outside a mail elsewhere is a format error with a .bad kept byte for
byte; in a mail text it is text (spec 2., BBS>TESTWACHE-23). Harness of test_proto_bbs_mail_import_tw.
"""
import cli  # noqa: F401
import unittest

from tests.test_proto_bbs_mail_import_tw import Base, mail

BOM = b'\xef\xbb\xbf'
SUB = b'\x1a'


class BomCtrlZ(Base):
    def ok(self, data, n):
        self.write(data)
        taken = self.take()
        self.assertFalse(taken.bad_file, taken.error)
        self.assertEqual(len(taken.mails), n, taken.error)
        return taken

    def test_bom_skipped(self):
        taken = self.ok(BOM + mail(subject='A') + mail(subject='B'), 2)
        self.assertEqual([m['subject'] for m in taken.mails], ['A', 'B'])
        self.assertEqual(taken.mails[0]['receiver'], 'MD6USR', 'the BOM is not part of the first head')

    def test_bom_between_mails_is_bad(self):
        """ a BOM outside a mail and not at the very start is a line outside a mail """
        self.bad(mail(subject='A') + BOM + mail(subject='B'))

    def test_ctrlz_after_last_ex(self):
        for tail in (SUB, SUB + b'\r', SUB + b'\n', SUB + b'\r\n', b'\r\n' + SUB, SUB * 2, b'  ' + SUB + b' \r\n'):
            with self.subTest(tail=tail):
                for old in self.files():
                    import os
                    os.remove(os.path.join(self.dir, old))
                self.stored.clear()
                self.ok(mail(subject='A') + mail(subject='B') + tail, 2)

    def test_bom_and_ctrlz(self):
        self.ok(BOM + mail(subject='A') + SUB, 1)

    def test_ctrlz_between_mails_is_bad(self):
        self.bad(mail(subject='A') + SUB + b'\r\n' + mail(subject='B'), line=5)

    def test_ctrlz_in_a_mail_is_text(self):
        """ spec 2. (BBS>TESTWACHE-23): a ^Z in the text of a mail is text """
        taken = self.ok(mail(subject='A', text=('Zeile\x1amehr',)) + mail(subject='B'), 2)
        self.assertIn(b'Zeile\x1amehr', taken.mails[0]['msg'])

    def test_ctrlz_line_before_ex_is_text(self):
        """ BBS>TESTWACHE-24: a ^Z as its own text line before /EX stays text """
        taken = self.ok(mail(subject='A', text=('Ende', '\x1a')), 1)
        self.assertIn(b'\x1a', taken.mails[0]['msg'])

    def test_ctrlz_glued_to_last_ex(self):
        self.ok(mail(subject='A')[:-1] + SUB, 1)          # '/EX^Z' without a line end

    def test_bom_inside_text_stays(self):
        taken = self.ok(mail(subject='A', text=('x\ufeffy',)), 1)
        self.assertIn(BOM, taken.mails[0]['msg'])

    def test_only_bom_and_ctrlz(self):
        self.write(BOM + SUB)
        taken = self.take()
        self.assertEqual(taken.mails, [])
        self.assertIn('no mail', taken.error)

    def test_data_after_ctrlz_is_bad(self):
        self.bad(mail(subject='A') + SUB + b'SP MD6USR < MD5USR\r')


del Base

if __name__ == '__main__':
    unittest.main()
