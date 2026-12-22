"""L28 (Lücken-Audit R42 T2): the mail import file was emptied before it was parsed; a format error lost it.
Now it is renamed to '.work', parsed and only removed when every mail was complete, else kept as '.bad-<time>'.
Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import glob
import logging
import os
import tempfile
import unittest
from unittest import mock

from bbs import bbs_mail_import as imp

GOOD = b'SP MD6USR @ MD2BBS < MD5USR\rBetreff\rZeile 1\rZeile 2\r/EX\r'
OPEN = GOOD + b'SB ALL @ WW < MD5USR\rNoch offen\rText ohne Ende\r'


class Keep(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = os.path.join(tmp.name, 'import.poxt')

    def write(self, data):
        with open(self.file, 'wb') as f:
            f.write(data)

    def test_good_file_imported_and_removed(self):
        self.write(GOOD)
        mails, bad = imp.take_mail_import(self.file)
        self.assertEqual(([m['receiver'] for m in mails], bad), (['MD6USR'], ''))
        self.assertEqual(os.listdir(os.path.dirname(self.file)), [])

    def test_open_mail_keeps_the_whole_file(self):
        self.write(OPEN)
        mails, bad = imp.take_mail_import(self.file)
        self.assertEqual(mails, [])
        self.assertTrue(bad.startswith(self.file + '.bad-'))
        with open(bad, 'rb') as f:
            self.assertEqual(f.read(), OPEN)                            # nothing lost
        self.assertFalse(os.path.exists(self.file))

    def test_short_file_kept(self):
        self.write(b'SP MD6USR < MD5USR\r')
        mails, bad = imp.take_mail_import(self.file)
        self.assertEqual(mails, [])
        self.assertEqual(len(glob.glob(self.file + '.bad-*')), 1)

    def test_empty_or_missing_file(self):
        self.assertEqual(imp.take_mail_import(self.file), ([], ''))
        self.write(b'')
        self.assertEqual(imp.take_mail_import(self.file), ([], ''))
        self.assertTrue(os.path.exists(self.file))

    def test_work_file_from_a_crash_is_taken_first(self):
        with open(self.file + '.work', 'wb') as f:
            f.write(GOOD)
        self.write(GOOD.replace(b'MD6USR', b'MD7USR'))
        mails, _bad = imp.take_mail_import(self.file)
        self.assertEqual([m['receiver'] for m in mails], ['MD6USR'])
        mails, _bad = imp.take_mail_import(self.file)
        self.assertEqual([m['receiver'] for m in mails], ['MD7USR'])

    def test_sysop_told_about_a_bad_file(self):
        from bbs import bbs_main
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box.send_sysop_msg = mock.Mock()
        with mock.patch.object(bbs_main, 'take_mail_import', return_value=([], '/x/import.poxt.bad-1')):
            box._mail_import_task()
        self.assertEqual(box.send_sysop_msg.call_args[0][0], 'IMPORT ERROR')
        self.assertIn('import.poxt.bad-1', box.send_sysop_msg.call_args[0][1])



class NoRepeat(Keep):
    """ Cleanup NIT on dd816743: a '.work' that can be neither removed nor renamed must not be imported (or
        reported) again every round """

    def setUp(self):
        super().setUp()
        imp._STUCK.clear()
        self.addCleanup(imp._STUCK.clear)

    def test_remove_fails_renamed_to_done(self):
        self.write(GOOD)
        real_replace = os.replace
        with mock.patch.object(imp.os, 'remove', side_effect=PermissionError('ro')):
            mails, bad = imp.take_mail_import(self.file)
        self.assertEqual((len(mails), bad), (1, ''))
        self.assertFalse(os.path.exists(self.file + '.work'))
        self.assertEqual(len(glob.glob(self.file + '.done-*')), 1)
        self.assertIs(os.replace, real_replace)

    def test_remove_and_rename_fail_imported_once(self):
        self.write(GOOD)
        real_replace = os.replace

        def replace(src, dst):
            if '.done-' in dst:
                raise PermissionError('ro')
            return real_replace(src, dst)
        with mock.patch.object(imp.os, 'remove', side_effect=PermissionError('ro')), \
                mock.patch.object(imp.os, 'replace', side_effect=replace):
            first = imp.take_mail_import(self.file)
            second = imp.take_mail_import(self.file)
            third = imp.take_mail_import(self.file)
        self.assertEqual(len(first[0]), 1)
        self.assertEqual((second, third), (([], ''), ([], '')))
        self.assertTrue(os.path.exists(self.file + '.work'))

    def test_bad_not_renamable_reported_once(self):
        self.write(OPEN)
        real_replace = os.replace

        def replace(src, dst):
            if '.bad-' in dst:
                raise PermissionError('ro')
            return real_replace(src, dst)
        with mock.patch.object(imp.os, 'replace', side_effect=replace):
            first = imp.take_mail_import(self.file)
            second = imp.take_mail_import(self.file)
        self.assertEqual(first, ([], self.file + '.work'))
        self.assertEqual(second, ([], ''))

    def test_changed_work_file_taken_again(self):
        self.write(OPEN)
        real_replace = os.replace

        def replace(src, dst):
            if '.bad-' in dst:
                raise PermissionError('ro')
            return real_replace(src, dst)
        with mock.patch.object(imp.os, 'replace', side_effect=replace):
            imp.take_mail_import(self.file)
        with open(self.file + '.work', 'wb') as f:          # the sysop fixed it in place
            f.write(GOOD)
        mails, bad = imp.take_mail_import(self.file)
        self.assertEqual((len(mails), bad), (1, ''))

if __name__ == '__main__':
    unittest.main()
