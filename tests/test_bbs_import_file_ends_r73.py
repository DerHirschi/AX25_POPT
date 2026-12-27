"""R73 (DEV-BBS), KOORDINATION F8/F9: what Windows and DOS put around an import file.

A UTF-8 BOM at the start (Notepad) and a ^Z after the last line (DOS end of file: old FBB / BayCom exports, DOS
editors) made the whole file '.bad' ('line 1/5: text outside a mail'). Now both are dropped with one INFO line
(spec bbs_mail_import.md 2.). A ^Z anywhere else is read as before. Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest

from bbs import bbs_mail_import as imp
from cfg.logger_config import BBS_LOG
from log_assert import assert_no_logs

CRLF = b'\r\n'


def mail(subject=b'Betreff', text=b'Text', eol=CRLF):
    return eol.join((b'SP MD6USR @ MD2BBS.#HH.DEU.EU < MD5USR', subject, text, b'/EX')) + eol


class TestFileEnds(unittest.TestCase):
    def parse(self, data, logs=True):
        if not logs:
            with assert_no_logs(self, BBS_LOG, logging.INFO):
                return imp._parse(data)
        with self.assertLogs(BBS_LOG, logging.INFO) as got:
            result = imp._parse(data)
        self.got = ''.join(got.output)
        return result

    def test_bom_at_the_start(self):
        mails, error = self.parse(imp.BOM + mail())
        self.assertEqual((len(mails), error), (1, ''))
        self.assertEqual(mails[0]['receiver'], 'MD6USR')
        self.assertIn('BOM of the file dropped', self.got)

    def test_dos_eof_after_the_last_line(self):
        for tail in (b'\x1a', b'\x1a' + CRLF, CRLF + b'\x1a', b'\x1a\x1a\x1a', b'  \x1a \r\n'):
            for eol in (CRLF, b'\r', b'\n'):
                with self.subTest(tail=tail, eol=eol):
                    mails, error = self.parse(mail(eol=eol) + tail)
                    self.assertEqual((len(mails), error), (1, ''))
                    self.assertEqual(mails[0]['msg'], b'Text' + eol)
                    self.assertIn('^Z at the end of the file dropped', self.got)

    def test_ex_line_ended_by_the_dos_eof(self):
        mails, error = self.parse(mail()[:-2] + b'\x1a')                 # '/EX^Z', no line end
        self.assertEqual((len(mails), error), (1, ''))

    def test_both_and_two_mails(self):
        mails, error = self.parse(imp.BOM + mail(subject=b'A') + mail(subject=b'B') + b'\x1a')
        self.assertEqual(([m['subject'] for m in mails], error), (['A', 'B'], ''))
        self.assertIn('BOM and ^Z at the end of the file dropped', self.got)

    def test_dos_eof_inside_the_file_still_an_error(self):
        mails, error = self.parse(mail() + b'\x1a' + CRLF + mail(), logs=False)
        self.assertEqual(mails, [])
        self.assertTrue(error.startswith('line 5:'), error)

    def test_dos_eof_in_a_mail_text_is_text(self):
        mails, error = self.parse(mail(text=b'Text \x1a mitten'), logs=False)
        self.assertEqual(error, '')
        self.assertIn(b'\x1a', mails[0]['msg'])

    def test_bom_not_at_the_start_untouched(self):
        mails, error = self.parse(mail(text=imp.BOM + b'Text'), logs=False)
        self.assertTrue(mails[0]['msg'].startswith(imp.BOM))

    def test_only_bom_and_eof_is_no_mail(self):
        self.assertEqual(self.parse(imp.BOM + b'\x1a' + CRLF), ([], 'no mail in the file'))

    def test_plain_file_no_log(self):
        self.assertEqual(len(self.parse(mail(), logs=False)[0]), 1)

    def test_raw_lines_unchanged_by_the_cut(self):
        """ the raw lines of a mail (for '.failed' and the stored-of-whole check) are the same with and without ^Z """
        with_eof = self.parse(mail() + b'\x1a')[0][0]['_raw']
        self.assertEqual(with_eof, self.parse(mail(), logs=False)[0][0]['_raw'])


if __name__ == '__main__':
    unittest.main()
