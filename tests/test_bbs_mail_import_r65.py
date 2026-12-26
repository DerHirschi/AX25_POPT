"""BBS hunt R65, mail import (doc/protokolle/bbs_mail_import.md): 1) the file goes only when every mail is stored,
the refused ones are kept as '.failed-<time>' (only they), a mid 0 is never queued, the sysop gets a PN; 2) text
outside a mail, a bad SP/SB line and an empty text are format errors ('.bad', PN), SP/SB in any case; 3) the
address parts are trimmed and upper case, an invalid call or BBS address is a format error. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import glob
import logging
import os
import tempfile
import unittest
from unittest import mock

from bbs import bbs_mail_import as imp

ONE = b'SP MD6USR @ MD2BBS < MD5USR\rErste\rText 1\r/EX\r'
TWO = b'SB ALL @ WW < MD5USR\rZweite\rText 2\r/EX\r'
THREE = b'SP MD7USR < MD5USR\rDritte\rText 3\r/EX\r'


class Base(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        imp._STUCK.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.file = os.path.join(tmp.name, 'import.poxt')

    def write(self, data, name=''):
        with open(name or self.file, 'wb') as f:
            f.write(data)

    def take(self, store=lambda mail: 1):
        return imp.take_mail_import(store, self.file)

    def files(self):
        return sorted(os.listdir(self.dir))


class TestStoreFirst(Base):
    """ Fund 1: the file was removed after parsing, before the mails were stored """

    def test_refused_store_keeps_only_that_mail(self):
        self.write(ONE + TWO + THREE)
        mids = iter((41, 0, 43))
        taken = self.take(lambda mail: next(mids))
        self.assertEqual([(m['subject'], m['mid']) for m in taken.mails], [('Erste', 41), ('Dritte', 43)])
        self.assertEqual((taken.bad_file, taken.failed), ('', 1))
        self.assertTrue(taken.failed_file.startswith(self.file + '.failed-'))
        self.assertEqual(self.files(), [os.path.basename(taken.failed_file)])     # import and .work gone
        with open(taken.failed_file, 'rb') as f:
            self.assertEqual(f.read(), TWO)                                     # only the refused one
        os.replace(taken.failed_file, self.file)                                # the sysop puts it back
        again = self.take(lambda mail: 44)
        self.assertEqual(([m['subject'] for m in again.mails], again.failed_file), (['Zweite'], ''))
        self.assertEqual(self.files(), [])

    def test_store_raising_is_refused_too(self):
        self.write(ONE + TWO)

        def store(mail):
            if mail['subject'] == 'Erste':
                raise OSError('db gone')
            return 7
        taken = self.take(store)
        self.assertEqual(([m['subject'] for m in taken.mails], taken.failed), (['Zweite'], 1))
        with open(taken.failed_file, 'rb') as f:
            self.assertEqual(f.read(), ONE)

    def test_failed_file_not_writable_keeps_the_whole_file(self):
        self.write(ONE + TWO)
        real_open = open

        def no_x(path, mode='r', *args, **kw):
            if 'x' in mode:
                raise PermissionError('ro')
            return real_open(path, mode, *args, **kw)
        with mock.patch('builtins.open', side_effect=no_x):
            taken = self.take(lambda mail: 0)
        with open(taken.failed_file, 'rb') as f:
            self.assertEqual(f.read(), ONE + TWO)
        self.assertFalse(os.path.exists(self.file + '.work'))

    def test_task_never_queues_mid_0_and_tells_the_sysop(self):
        from bbs import bbs_main
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._pms_cfg = {'user': 'MD1BBS', 'regio': '#TEST.DEU.EU'}
        box.send_sysop_msg = mock.Mock()
        box.add_local_msg_to_fwd_by_id = mock.Mock(side_effect=lambda mid, bid='': mid != 43)
        mids = iter((41, 0, 43))
        box.new_own_msg = mock.Mock(side_effect=lambda mail, kind: next(mids))
        self.write(ONE + TWO + THREE)
        with mock.patch.object(bbs_main, 'take_mail_import', lambda store: imp.take_mail_import(store, self.file)):
            box._mail_import_task()
        self.assertEqual(box.add_local_msg_to_fwd_by_id.call_args_list, [mock.call(mid=41, bid=''), mock.call(mid=43, bid='')])
        self.assertEqual(box.new_own_msg.call_args_list[0][0][0]['sender_bbs'], 'MD1BBS.#TEST.DEU.EU')
        [(topic, text)] = [c[0] for c in box.send_sysop_msg.call_args_list]
        self.assertEqual(topic, 'IMPORT ERROR')
        self.assertIn('1 mail(s) not stored', text)
        self.assertIn('.failed-', text)
        self.assertIn('MID 43', text)

    def test_task_quiet_when_all_went_out(self):
        from bbs import bbs_main
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._pms_cfg = {'user': 'MD1BBS', 'regio': '#TEST.DEU.EU'}
        box.send_sysop_msg = mock.Mock()
        box.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        box.new_own_msg = mock.Mock(return_value=50)
        self.write(ONE)
        with mock.patch.object(bbs_main, 'take_mail_import', lambda store: imp.take_mail_import(store, self.file)):
            box._mail_import_task()
        box.send_sysop_msg.assert_not_called()
        self.assertEqual(self.files(), [])


class TestFormat(Base):
    """ Fund 2: a bad head, text outside a mail and an empty text were skipped without a word; the file was
        removed as complete """

    def bad(self, data):
        self.write(data)
        stored = []
        taken = self.take(lambda mail: stored.append(mail) or 1)
        self.assertEqual((taken.mails, stored), ([], []), data)
        self.assertTrue(taken.bad_file.startswith(self.file + '.bad-'), data)
        with open(taken.bad_file, 'rb') as f:
            self.assertEqual(f.read(), data)
        os.remove(taken.bad_file)
        return taken.error

    def test_errors_keep_the_file(self):
        cases = (
            (ONE + b'Hallo\r' + TWO, 'line 5: text outside a mail'),
            (ONE + b'SP MD7USR MD5USR\rS\rT\r/EX\r', "line 5: no ' < '"),
            (ONE + b'SB ALL < MD5USR\rS\rT\r/EX\r', "line 5: SB without ' @ '"),
            (ONE + b'SP MD7USR < MD5USR\rLeer\r/EX\r', 'line 5: mail without text'),
            (ONE + b'SP MD7USR < MD5USR\rS\rT ohne Ende\r', "line 5: mail without '/EX'"),
            (b'SX MD7USR < MD5USR\rS\rT\r/EX\r', 'line 1: text outside a mail'),
        )
        for data, error in cases:
            with self.subTest(error):
                got = self.bad(data)
                self.assertTrue(got.startswith(error), got)

    def test_any_case_and_blank_lines(self):
        self.write(b'\r' + ONE.replace(b'SP ', b'sp ') + b'  \r' + TWO.replace(b'SB ', b'Sb ') + b'\r')
        taken = self.take()
        self.assertEqual([(m['message_type'], m['receiver']) for m in taken.mails], [('P', 'MD6USR'), ('B', 'ALL')])
        self.assertEqual((taken.bad_file, self.files()), ('', []))

    def test_end_mark_any_case_and_spaces(self):
        self.write(ONE.replace(b'/EX', b' /ex ') + TWO)
        self.assertEqual([m['msg'] for m in self.take().mails], [b'Text 1\r', b'Text 2\r'])


class TestAddress(Base):
    """ Fund 3: blanks around the parts stayed in the calls ('MD1ABC '), nothing was checked """

    def test_trimmed_and_upper(self):
        self.write(b'SP  md6usr  @  md2bbs.#hh.deu.eu  <  md5usr $ABC123MD5 \rS\rT\r/EX\r')
        [mail] = self.take().mails
        self.assertEqual((mail['receiver'], mail['recipient_bbs'], mail['sender'], mail['bid']),
                         ('MD6USR', 'MD2BBS.#HH.DEU.EU', 'MD5USR', 'ABC123MD5'))

    def test_invalid_calls_are_format_errors(self):
        for head, what in ((b'SP MD6USR!! < MD5USR', 'invalid recipient'),
                           (b'SP MD6USR @ MD2BBS.#H H < MD5USR', 'invalid recipient BBS'),
                           (b'SP MD6USR < MD5USRXYZ', 'invalid sender'),
                           (b'SP MD6USR < MD5USR@B?D', 'invalid sender BBS'),
                           (b'SP MD6USR < @MD2BBS', 'invalid sender')):
            with self.subTest(head):
                self.write(head + b'\rS\rT\r/EX\r')
                taken = self.take()
                self.assertEqual(taken.mails, [])
                self.assertEqual(taken.error, 'line 1: ' + what)
                for name in glob.glob(self.file + '.bad-*'):
                    os.remove(name)


if __name__ == '__main__':
    unittest.main()
