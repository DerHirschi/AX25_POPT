"""
Testwache R73 (KOORDINATION with DEV-BBS, import F8/F9): BLIND tests of the mail import. A UTF-8 BOM at the start
of the file is skipped and the file imports normally; a DOS ^Z (0x1A) after the last /EX is the end of the file
(also with line ends or more ^Z after it); a ^Z inside the stock (between mails or in a mail) stays a format
error with a .bad kept byte for byte. Harness of test_proto_bbs_mail_import_tw.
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

    def test_bom_only_at_start(self):
        """ a BOM in the middle is not skipped as a BOM (it is content or an error, never a silent mail start) """
        self.write(mail(subject='A') + BOM + mail(subject='B'))
        taken = self.take()
        if not taken.bad_file:
            self.assertNotEqual([m['subject'] for m in taken.mails], ['A', 'B'], 'BOM inside treated as start')

    def test_ctrlz_after_last_ex(self):
        for tail in (SUB, SUB + b'\r', b'\r' + SUB, SUB * 3, SUB + b'\r\n'):
            with self.subTest(tail=tail):
                for old in self.files():
                    import os
                    os.remove(os.path.join(self.dir, old))
                self.stored.clear()
                self.ok(mail(subject='A') + mail(subject='B') + tail, 2)

    def test_bom_and_ctrlz(self):
        self.ok(BOM + mail(subject='A') + SUB, 1)

    def test_ctrlz_between_mails_is_bad(self):
        self.bad(mail(subject='A') + SUB + mail(subject='B'))

    def test_ctrlz_in_a_mail_is_bad(self):
        self.bad(mail(subject='A', text=('Zeile' + '\x1a' + 'mehr',)) + mail(subject='B'))

    def test_ctrlz_in_last_mail_before_ex_is_bad(self):
        self.bad(mail(subject='A', text=('Ende\x1a',)))

    def test_data_after_ctrlz_is_bad(self):
        self.bad(mail(subject='A') + SUB + b'SP MD6USR < MD5USR\r')


del Base

if __name__ == '__main__':
    unittest.main()
