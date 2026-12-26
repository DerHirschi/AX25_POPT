"""R66 gaps spec against code (LUECKEN_SPEC_CODE_R65), mail import (doc/protokolle/bbs_mail_import.md):
- B12 (4.3/4.5): the '.failed' cannot be written, the whole file is kept: the PN says so and lists the mails stored
  already; put back, those are left out (not stored twice) and the PN says how many
- B13 (2): '@' of the head without blanks is taken (tolerant, as the code always did)
Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import logging
import os
import tempfile
import unittest
from unittest import mock

from bbs import bbs_mail_import as imp

ONE = b'SP MD6USR @ MD2BBS < MD5USR\rErste\rText 1\r/EX\r'
TWO = b'SB ALL @ WW < MD5USR\rZweite\rText 2\r/EX\r'


class Base(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        imp._STUCK.clear()
        imp._STORED_OF_WHOLE.clear()
        self.addCleanup(imp._STORED_OF_WHOLE.clear)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.file = os.path.join(tmp.name, 'import.poxt')

    def write(self, data):
        with open(self.file, 'wb') as f:
            f.write(data)

    def take(self, store, no_failed_file=False):
        if not no_failed_file:
            return imp.take_mail_import(store, self.file)
        real_open = open

        def no_x(path, mode='r', *args, **kw):
            if 'x' in mode:
                raise PermissionError('ro')
            return real_open(path, mode, *args, **kw)
        def no_new(path, exclusive=True):
            raise PermissionError('ro')
        # R67 hunt: '.failed' is created 0o600 through open_new (os.open), no more open(..., 'xb')
        with mock.patch('builtins.open', side_effect=no_x), mock.patch.object(imp, 'open_new', no_new):
            return imp.take_mail_import(store, self.file)

    def box(self, mids):
        from bbs import bbs_main
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._pms_cfg = {'user': 'MD1BBS', 'regio': '#TEST.DEU.EU'}
        box.send_sysop_msg = mock.Mock()
        box.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        box.new_own_msg = mock.Mock(side_effect=lambda mail, kind: next(mids))
        return box

    def run_task(self, box, no_failed_file=False):
        from bbs import bbs_main
        with mock.patch.object(bbs_main, 'take_mail_import',
                               lambda store: self.take(store, no_failed_file)):
            box._mail_import_task()
        return [c[0] for c in box.send_sysop_msg.call_args_list]


class TestWholeFileKept(Base):
    def test_put_back_leaves_the_stored_ones_out(self):
        self.write(ONE + TWO)
        mids = iter((41, 0))
        taken = self.take(lambda mail: next(mids), no_failed_file=True)
        self.assertEqual((taken.whole, taken.failed, [m['mid'] for m in taken.mails]), (True, 1, [41]))
        with open(taken.failed_file, 'rb') as f:
            self.assertEqual(f.read(), ONE + TWO)                   # the stored one is in it too
        os.replace(taken.failed_file, self.file)                    # the sysop puts it back
        stored = []
        again = self.take(lambda mail: stored.append(mail['subject']) or 42)
        self.assertEqual((stored, again.skipped, again.whole, again.failed_file), (['Zweite'], 1, False, ''))
        self.assertEqual(os.listdir(self.dir), [])

    def test_failed_file_written_is_not_whole_and_remembers_nothing(self):
        self.write(ONE + TWO)
        mids = iter((41, 0))
        taken = self.take(lambda mail: next(mids))
        self.assertEqual((taken.whole, taken.skipped), (False, 0))
        self.assertEqual(len(imp._STORED_OF_WHOLE), 0)
        self.write(ONE)                                             # the same mail written again by hand: stored
        self.assertEqual(len(self.take(lambda mail: 43).mails), 1)

    def test_memory_has_a_limit(self):
        with mock.patch.object(imp, 'STORED_OF_WHOLE_MAX', 2):
            imp._note_stored_of_whole([b'a', b'b', b'c'])
        self.assertEqual(list(imp._STORED_OF_WHOLE), [imp._raw_key(b'b'), imp._raw_key(b'c')])

    def test_pn_names_the_whole_file_and_the_stored_mails(self):
        self.write(ONE + TWO)
        [(topic, text)] = self.run_task(self.box(iter((41, 0))), no_failed_file=True)
        self.assertEqual(topic, 'IMPORT ERROR')
        self.assertIn('WHOLE file is kept', text)
        self.assertIn('1 mail(s) of it are stored already', text)
        # BBS-149 (spec M1): put back while PoPT runs they are left out; by hand only after a restart
        self.assertIn('Put back while PoPT runs, they are left out by themselves', text)
        self.assertIn('after a restart of PoPT remove them by hand', text)
        self.assertNotIn('remove them before you put it back', text)
        self.assertIn("Stored: MID 41 MD6USR 'Erste'", text)
        self.assertNotIn('put the file back to import the rest', text)
        kept = [n for n in os.listdir(self.dir) if '.failed-' in n]
        os.replace(os.path.join(self.dir, kept[0]), self.file)
        box = self.box(iter((42,)))
        [(topic, text)] = self.run_task(box)
        self.assertEqual(box.new_own_msg.call_count, 1)             # only 'Zweite'
        self.assertIn('1 mail(s) left out: stored already', text)

    def test_pn_of_the_normal_failed_file_unchanged(self):
        self.write(ONE + TWO)
        [(_topic, text)] = self.run_task(self.box(iter((41, 0))))
        self.assertIn('put the file back to import the rest', text)
        self.assertNotIn('WHOLE', text)


class TestAtWithoutBlanks(Base):
    def test_head_at_without_blanks(self):
        self.write(b'SB ALL@WW < MD5USR\rRund\rText\r/EX\rSP MD6USR@MD2BBS.#HH.DEU.EU < MD5USR@MD3BBS\rS\rT\r/EX\r')
        taken = self.take(lambda mail: 1)
        self.assertEqual([(m['receiver'], m['recipient_bbs']) for m in taken.mails],
                         [('ALL', 'WW'), ('MD6USR', 'MD2BBS.#HH.DEU.EU')])
        self.assertEqual(taken.bad_file, '')

    def test_sb_without_distribution_still_refused(self):
        self.write(b'SB ALL < MD5USR\rRund\rText\r/EX\r')
        taken = self.take(lambda mail: 1)
        self.assertTrue(taken.bad_file)
        self.assertIn("SB without", taken.error)


if __name__ == '__main__':
    unittest.main()
