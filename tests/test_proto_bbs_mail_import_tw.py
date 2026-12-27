"""
BBS mail import file (doc/protokolle/bbs_mail_import.md, R65 716881a36): independent tests of DEV-Testwache,
written from the spec only. Sections 1-4 and 6; section 5 (BID) is R66 and only checked as "read and dropped".
Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)
import logging
import os
import re
import tempfile
import unittest
from unittest import mock

from bbs import bbs_mail_import as imp


def mail(head='SP MD6USR @ MD2BBS.#HH.DEU.EU < MD5USR', subject='Betreff', text=('Text',), eol=b'\r', end='/EX'):
    lines = [head, subject] + list(text) + [end]
    return b''.join((ln.encode() if isinstance(ln, str) else ln) + eol for ln in lines)


class Base(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        imp._STUCK.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.file = os.path.join(tmp.name, 'import.poxt')
        self.stored = []

    def write(self, data, name=None):
        with open(name or self.file, 'wb') as f:
            f.write(data)

    def store_ok(self, m):
        self.stored.append(dict(m))
        return len(self.stored) + 100

    def take(self, store=None):
        return imp.take_mail_import(store or self.store_ok, self.file)

    def files(self):
        return sorted(os.listdir(self.dir))

    def bad(self, data, line=None, reason=''):
        for old in self.files():                     # subtests share the dir; a .bad of the second before stays
            os.remove(os.path.join(self.dir, old))
        self.write(data)
        taken = self.take()
        self.assertEqual(taken.mails, [])
        self.assertEqual(self.stored, [], 'a format error stores nothing, also not the mails before it')
        self.assertTrue(taken.bad_file, f'no .bad for {data!r}')
        self.assertRegex(os.path.basename(taken.bad_file), r'^import\.poxt\.bad-\d{8}-\d{6}$')
        self.assertEqual(self.files(), [os.path.basename(taken.bad_file)])
        with open(taken.bad_file, 'rb') as f:
            self.assertEqual(f.read(), data, 'kept byte for byte')
        if line is not None:
            self.assertTrue(taken.error.startswith(f'line {line}: '), taken.error)
        if reason:
            self.assertIn(reason, taken.error)
        return taken


# ------------------------------------------------------------------------------ 1. file and run
class FileRunTest(Base):
    def test_missing_and_empty_file_nothing(self):
        self.assertEqual(self.take(), imp.NOTHING)
        self.write(b'')
        self.assertEqual(self.take(), imp.NOTHING)
        self.assertEqual(self.files(), ['import.poxt'])

    def test_all_stored_file_gone_no_failed(self):
        self.write(mail() + mail('SB ALL @ WW < MD5USR', 'Rund'))
        taken = self.take()
        self.assertEqual((len(taken.mails), taken.bad_file, taken.failed_file, taken.failed), (2, '', '', 0))
        self.assertEqual(self.files(), [])
        self.assertEqual([m['mid'] for m in taken.mails], [101, 102])

    def test_leftover_work_taken_before_new_file(self):
        self.write(mail(subject='alt'), self.file + '.work')
        self.write(mail(subject='neu'))
        self.assertEqual([m['subject'] for m in self.take().mails], ['alt'])
        self.assertEqual(self.files(), ['import.poxt'])
        self.assertEqual([m['subject'] for m in self.take().mails], ['neu'])
        self.assertEqual(self.files(), [])

    def test_work_not_removable_not_taken_twice(self):
        self.write(mail(), self.file + '.work')               # as after the rename
        with mock.patch('os.remove', side_effect=PermissionError('ro')), \
                mock.patch('os.replace', side_effect=PermissionError('ro')):
            first = self.take()
        self.assertEqual(len(first.mails), 1)
        second = self.take()
        self.assertEqual(second, imp.NOTHING, 'stuck .work must not be imported again')
        self.assertEqual(len(self.stored), 1)
        with open(self.file + '.work', 'ab') as f:            # changed: handled again
            f.write(b'\r')
        self.assertEqual(len(self.take().mails), 1)

    def test_writer_appending_after_rename_goes_to_next_round(self):
        self.write(mail(subject='eins'))

        def store(m):
            with open(self.file, 'ab') as f:                   # the writer starts a new file meanwhile
                f.write(mail(subject='zwei'))
            return self.store_ok(m)
        self.assertEqual([m['subject'] for m in self.take(store).mails], ['eins'])
        self.assertEqual([m['subject'] for m in self.take().mails], ['zwei'])


# ------------------------------------------------------------------------------ 4. store and queue
class StoreTest(Base):
    def test_failed_holds_only_the_refused_in_order_with_file_eol(self):
        mails = [mail(subject=f'M{i}', eol=b'\r\n') for i in range(5)]
        self.write(b''.join(mails))
        mids = iter((1, 0, 3, 0, 5))
        taken = self.take(lambda m: next(mids))
        self.assertEqual([m['subject'] for m in taken.mails], ['M0', 'M2', 'M4'])
        self.assertEqual(taken.failed, 2)
        self.assertRegex(os.path.basename(taken.failed_file), r'^import\.poxt\.failed-\d{8}-\d{6}$')
        with open(taken.failed_file, 'rb') as f:
            self.assertEqual(f.read(), mails[1] + mails[3])
        self.assertEqual(self.files(), [os.path.basename(taken.failed_file)])

    def test_put_back_imports_only_the_rest(self):
        self.write(mail(subject='A') + mail(subject='B'))
        taken = self.take(lambda m: 0 if m['subject'] == 'B' else 7)
        os.replace(taken.failed_file, self.file)
        again = self.take()
        self.assertEqual([m['subject'] for m in again.mails], ['B'])
        self.assertEqual(self.files(), [])

    def test_every_store_refused_all_in_failed(self):
        data = mail(subject='A') + b'\r  \r' + mail(subject='B')
        self.write(data)
        taken = self.take(lambda m: 0)
        self.assertEqual((taken.mails, taken.failed), ([], 2))
        with open(taken.failed_file, 'rb') as f:
            self.assertEqual(f.read(), mail(subject='A') + mail(subject='B'))

    def test_store_exception_does_not_stop_the_others(self):
        self.write(mail(subject='A') + mail(subject='B') + mail(subject='C'))

        def store(m):
            if m['subject'] == 'B':
                raise RuntimeError('db')
            return self.store_ok(m)
        taken = self.take(store)
        self.assertEqual([m['subject'] for m in taken.mails], ['A', 'C'])
        self.assertEqual(taken.failed, 1)

    def test_mail_dict_has_no_raw_lines(self):
        self.write(mail())
        self.take()
        self.assertNotIn('_raw', self.stored[0])

    def test_task_pn_and_no_queue_for_refused(self):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._logTag = ''
        bbs._pms_cfg = {'user': 'MD1BBS', 'regio': '#HH.DEU.EU'}
        bbs.send_sysop_msg = mock.Mock()
        bbs.add_local_msg_to_fwd_by_id = mock.Mock(side_effect=lambda mid, **kw: mid != 12)
        from bbs import bbs_main
        bbs.is_bid_in_db = mock.Mock(return_value=bbs_main.FWD_RESP_OK)      # the BID is unknown here
        bbs.note_rx_bid = mock.Mock()
        mids = iter((11, 0, 12))
        bbs.new_own_msg = mock.Mock(side_effect=lambda m, kind: next(mids))
        self.write(mail(head='SP MD6USR @ MD2BBS.#HH.DEU.EU < MD5USR $11TWMD5USR', subject='A')
                   + mail(subject='B') + mail(subject='C'))
        with mock.patch('bbs.bbs_main.take_mail_import', lambda store: imp.take_mail_import(store, self.file)):
            bbs._mail_import_task()
        self.assertEqual([c.kwargs.get('mid', c.args[0] if c.args else None)
                          for c in bbs.add_local_msg_to_fwd_by_id.call_args_list], [11, 12])
        # spec §5 (BBS f36ab5daf, Fund 4a): a valid unknown BID goes out with the mail, a mail without one gets ''
        self.assertEqual([c.kwargs.get('bid') for c in bbs.add_local_msg_to_fwd_by_id.call_args_list],
                         ['11TWMD5USR', ''])
        bbs.note_rx_bid.assert_called_once_with('11TWMD5USR', 11)
        self.assertEqual(bbs.new_own_msg.call_args_list[0].args[1], 'user')
        self.assertEqual(bbs.new_own_msg.call_args_list[0].args[0]['sender_bbs'], 'MD1BBS.#HH.DEU.EU')
        (call,) = bbs.send_sysop_msg.call_args_list
        topic, text = call.args
        self.assertEqual(topic, 'IMPORT ERROR')
        self.assertIn('1 mail(s) not stored', text)
        self.assertIn('.failed-', text)
        self.assertIn('2 other mail(s) stored', text)
        self.assertIn('MID 12', text)

    def test_task_quiet_when_all_went_out(self):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._logTag = ''
        bbs._pms_cfg = {'user': 'MD1BBS', 'regio': 'X'}
        bbs.send_sysop_msg = mock.Mock()
        bbs.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        bbs.new_own_msg = mock.Mock(return_value=5)
        self.write(mail())
        with mock.patch('bbs.bbs_main.take_mail_import', lambda store: imp.take_mail_import(store, self.file)):
            bbs._mail_import_task()
        bbs.send_sysop_msg.assert_not_called()

    def test_task_format_error_pn_names_line_and_file(self):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._logTag = ''
        bbs._pms_cfg = {}
        bbs.send_sysop_msg = mock.Mock()
        bbs.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        bbs.new_own_msg = mock.Mock(return_value=5)
        self.write(mail() + b'Hallo\r' + mail())
        with mock.patch('bbs.bbs_main.take_mail_import', lambda store: imp.take_mail_import(store, self.file)):
            bbs._mail_import_task()
        bbs.new_own_msg.assert_not_called()
        bbs.add_local_msg_to_fwd_by_id.assert_not_called()
        (call,) = bbs.send_sysop_msg.call_args_list
        self.assertEqual(call.args[0], 'IMPORT ERROR')
        self.assertIn('Error: line 5: text outside a mail', call.args[1])
        self.assertIn('.bad-', call.args[1])


# ------------------------------------------------------------------------------ 3. format errors
class FormatErrorTest(Base):
    def test_only_blanks(self):
        self.write(b'   \r\r  \r')
        taken = self.take()
        self.assertEqual(taken.error, 'no mail in the file')
        self.assertTrue(taken.bad_file)

    def test_fewer_than_4_lines(self):
        t = self.bad(b'SP MD6USR < MD5USR\rS\r/EX')
        self.assertIn('line(s), a mail needs 4', t.error)

    def test_text_outside_a_mail_with_line_number(self):
        for data, line in ((b'Hallo\r' + mail(), 1), (mail() + b'\r\rnoch was\r', 7),
                           (mail() + b'XP MD6USR < MD5USR\rS\rT\r/EX\r', 5), (mail() + b'SPX\rS\rT\r/EX\r', 5),
                           (mail() + b'/EX\r', 5)):
            with self.subTest(data=data):
                self.bad(data, line, 'text outside a mail')

    def test_good_mails_before_error_not_stored(self):
        self.bad(mail() + mail() + b'SP MD6USR MD5USR\rS\rT\r/EX\r', 9, "no ' < '")

    def test_head_without_blank_lt_blank(self):
        for head in ('SP MD6USR <MD5USR', 'SP MD6USR< MD5USR', 'SP MD6USR MD5USR', 'SP MD6USR\t<\tMD5USR'):
            with self.subTest(head=head):
                self.bad(mail(head=head), 1, "no ' < ' (sender)")

    def test_sb_without_distribution(self):
        for head in ('SB ALL < MD5USR', 'sb wx < MD5USR', 'SB ALL @ < MD5USR', 'SB ALL @    < MD5USR'):
            with self.subTest(head=head):
                self.bad(mail(head=head), 1, "SB without ' @ ' (distribution)")

    def test_invalid_parts(self):
        cases = (('SP M < MD5USR', 'invalid recipient'), ('SP MD6USRXX < MD5USR', 'invalid recipient'),
                 ('SP MD6USR-16 < MD5USR', 'invalid recipient'), ('SP MD6ÜSR < MD5USR', 'invalid recipient'),
                 ('SP MD6USR @ MD2BBS! < MD5USR', 'invalid recipient BBS'),
                 ('SP MD6USR @ .#HH < MD5USR', 'invalid recipient BBS'),
                 ('SP MD6USR @ ' + 'A' * 41 + ' < MD5USR', 'invalid recipient BBS'),
                 ('SP MD6USR < M', 'invalid sender'), ('SP MD6USR < MD5USR-99', 'invalid sender'),
                 ('SP MD6USR < ', None),          # stripped: no ' < ' or invalid sender, both are errors
                 ('SP MD6USR < MD5USR@MD2BBS/X', 'invalid sender BBS'),
                 ('SP MD6USR < MD5USR@#HH.DEU', 'invalid sender BBS'),
                 ('SB A < MD5USR', None))
        for head, reason in cases:
            with self.subTest(head=head):
                if reason is None:          # more than one rule fits, any format error is fine
                    self.bad(mail(head=head), 1)
                else:
                    self.bad(mail(head=head), 1, reason)

    def test_mail_without_text_names_its_head(self):
        self.bad(mail() + b'\r' + b'SP MD6USR < MD5USR\rS\r/EX\r', 6, 'mail without text')
        self.bad(b'SP MD6USR < MD5USR\rS\r  /ex  \r\r', 1, 'mail without text')

    def test_file_ends_inside_a_mail(self):
        self.bad(mail() + b'SP MD6USR < MD5USR\rS\rText\rnoch\r', 5, "mail without '/EX'")
        self.bad(b'SP MD6USR < MD5USR\rS\rText\r/EXX\r', 1, "mail without '/EX'")

    def test_error_text_has_no_mail_content(self):
        t = self.bad(b'GEHEIM-12345\r' + mail(), 1)
        self.assertNotIn('GEHEIM', t.error)


# ------------------------------------------------------------------------------ 2. format, case, strip
class FormatTest(Base):
    def one(self, data):
        self.write(data)
        taken = self.take()
        self.assertFalse(taken.bad_file, taken.error)
        self.assertEqual(len(taken.mails), 1)
        return taken.mails[0]

    def test_fields_upper_and_trimmed(self):
        m = self.one(mail(head='sp  md6usr-3   @   md2bbs.#hh.deu.eu   <   md5usr  '))
        self.assertEqual((m['receiver'], m['recipient_bbs'], m['sender'], m['message_type']),
                         ('MD6USR-3', 'MD2BBS.#HH.DEU.EU', 'MD5USR', 'P'))

    def test_sb_is_bulletin_topic_rule(self):
        m = self.one(mail(head='Sb wx @ ww < MD5USR'))
        self.assertEqual((m['receiver'], m['recipient_bbs'], m['message_type']), ('WX', 'WW', 'B'))

    def test_sp_without_bbs(self):
        m = self.one(mail(head='SP MD6USR < MD5USR'))
        self.assertEqual((m['receiver'], m['recipient_bbs']), ('MD6USR', ''))

    def test_ssid_edges(self):
        for ssid, ok in (('0', True), ('15', True), ('16', False), ('-1', False)):
            with self.subTest(ssid=ssid):
                self.write(mail(head=f'SP MD6USR-{ssid} < MD5USR'))
                taken = self.take()
                self.assertEqual(not taken.bad_file, ok, taken.error)
                for f in os.listdir(self.dir):
                    os.remove(os.path.join(self.dir, f))

    def test_from_bbs_checked_but_not_used(self):
        m = self.one(mail(head='SP MD6USR < MD5USR@MD3BBS.#B.DEU.EU'))
        self.assertEqual(m['sender'], 'MD5USR')

    def test_end_mark_any_case_blanks(self):
        for end in ('/EX', '/ex', '  /Ex  ', '\t/EX\t'):
            with self.subTest(end=end):
                self.one(mail(end=end))
                self.stored.clear()

    def test_line_ends(self):
        for eol in (b'\r', b'\n', b'\r\n'):
            with self.subTest(eol=eol):
                m = self.one(mail(text=('eins', 'zwei'), eol=eol))
                self.assertEqual(m['subject'], 'Betreff')
                self.assertIn(b'eins', m['msg'])
                self.assertIn(b'zwei', m['msg'])
                self.assertNotIn(b'/EX', m['msg'].upper())
                self.stored.clear()

    def test_empty_subject_one_blank_and_empty_text_line_counts(self):
        m = self.one(mail(subject='', text=('',)))
        self.assertEqual(m['subject'], ' ')
        self.assertTrue(m['msg'])

    def test_subject_is_whatever_next_line(self):
        m = self.one(mail(subject='SP MD7USR < MD5USR'))
        self.assertEqual(m['subject'], 'SP MD7USR < MD5USR')

    def test_text_kept_as_bytes(self):
        raw = b'\xff\xfe gr\xfc\xdfe \x00'
        m = self.one(mail(text=(raw, 'SB ALL @ WW < MD5USR')))
        self.assertIn(raw, m['msg'])
        self.assertIn(b'SB ALL @ WW < MD5USR', m['msg'])

    def test_bad_bytes_in_head_dropped(self):
        """ the head with the calls still drops broken bytes """
        m = self.one(mail(head=b'SP MD6\xffUSR < MD5USR', subject=b'Betreff'))
        self.assertEqual((m['receiver'], m['subject']), ('MD6USR', 'Betreff'))

    def test_subject_latin1_and_cp437_lossless(self):
        """ F4 (KOORDINATION / DEV-BBS): the subject is taken like on forward reception (subject_from_bytes): every
            byte stays, encoding it again gives the bytes the sender wrote """
        from bbs.bbs_charset import subject_from_bytes, subject_to_bytes
        for raw in (b'Gr\xfc\xdfe aus K\xf6ln', b'Gr\x81\xe1e aus K\x94ln', b'Be\xfftreff'):
            with self.subTest(raw=raw):
                m = self.one(mail(head=b'SP MD6USR < MD5USR', subject=raw))
                self.assertEqual(m['subject'], subject_from_bytes(raw))
                self.assertEqual(subject_to_bytes(m['subject']), raw)

    def test_subject_valid_utf8_read_as_utf8(self):
        """ spec 2. (BBS>TESTWACHE-21): a valid UTF-8 subject is read as UTF-8 """
        m = self.one(mail(head=b'SP MD6USR < MD5USR', subject='Grüße'.encode('utf-8')))
        self.assertEqual(m['subject'], 'Grüße')

    def test_subject_cp437_shown(self):
        from bbs.bbs_charset import display_text
        m = self.one(mail(head=b'SP MD6USR < MD5USR', subject=b'Gr\x81\xe1e aus K\x94ln'))
        self.assertEqual(display_text(m['subject']), 'Grüße aus Köln')

    def test_subject_umlauts_shown(self):
        m = self.one(mail(head=b'SP MD6USR < MD5USR', subject=b'Gr\xfc\xdfe'))
        self.assertEqual(m['subject'], 'Grüße')

    def test_blank_lines_between_mails(self):
        self.write(b'\r  \r' + mail(subject='A') + b'\r\t \r\r' + mail(subject='B') + b'  \r')
        taken = self.take()
        self.assertFalse(taken.bad_file, taken.error)
        self.assertEqual([m['subject'] for m in taken.mails], ['A', 'B'])

    def test_bid_read_and_dropped_r65(self):
        """ §5: R66; today read, every mail gets a new own BID (not built here) """
        m = self.one(mail(head='SB ALL @ WW < MD5USR $MD5ABC123'))
        self.assertEqual(m['sender'], 'MD5USR')


if __name__ == '__main__':
    unittest.main()
