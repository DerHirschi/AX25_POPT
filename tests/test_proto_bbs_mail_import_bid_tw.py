"""
BBS mail import §5 (doc/protokolle/bbs_mail_import.md, R66 feature/bbs-r66-import-bid 8a17813a9): independent tests
of DEV-Testwache, from the spec only. The BID check runs through the real BBS.is_bid_in_db / note_rx_bid and the
real BID table (bbs_bid.OwnBids) on the agreed DB interface (FakeBidDB of tests/test_bbs_bid.py); stored mails are
kept in a small DB stand-in so that bbs_check_mid_exists sees them too. Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)
import logging
import os
import tempfile
import unittest
from unittest import mock

from bbs import bbs_main
from bbs import bbs_mail_import as imp
from tests.test_bbs_bid import FakeBidDB


def mail(head, subject='Betreff', text=(b'Text',)):
    head = head.encode() if isinstance(head, str) else head
    subject = subject.encode() if isinstance(subject, str) else subject
    return b''.join(ln + b'\r' for ln in [head, subject] + [t.encode() if isinstance(t, str) else t for t in text]
                    + [b'/EX'])


class DB(FakeBidDB):
    """ the BID table plus the stored mails (bbs_check_mid_exists: a mail with that BID) """
    def __init__(self, known=()):
        super().__init__(known=known)
        self.mail_bids = set()

    def bbs_check_mid_exists(self, bid):
        return str(bid).upper() in self.mail_bids


class Base(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        imp._STUCK.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.file = os.path.join(tmp.name, 'import.poxt')
        self.db = DB(known=('OLD1MD2BBS',))
        self.db.mail_bids.add('INDB1MD3BBS')
        box = self.box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._db = self.db
        box._pms_cfg = {'user': 'MD1BBS', 'regio': '#TEST.DEU.EU'}
        box.send_sysop_msg = mock.Mock()
        box.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        self.stored = []

        def new_own_msg(m, kind):
            self.stored.append((dict(m), kind))
            return 100 + len(self.stored)
        box.new_own_msg = mock.Mock(side_effect=new_own_msg)

    def run_task(self, data):
        with open(self.file, 'wb') as f:
            f.write(data)
        with mock.patch.object(bbs_main, 'take_mail_import', lambda store: imp.take_mail_import(store, self.file)):
            self.box._mail_import_task()

    def queued(self):
        return [(c.kwargs['mid'], c.kwargs.get('bid', '')) for c in self.box.add_local_msg_to_fwd_by_id.call_args_list]

    def pn(self):
        calls = self.box.send_sysop_msg.call_args_list
        return [c.args for c in calls]

    def failed_text(self):
        names = [n for n in os.listdir(self.dir) if '.failed-' in n]
        self.assertEqual(len(names), 1, os.listdir(self.dir))
        with open(os.path.join(self.dir, names[0]), 'rb') as f:
            return f.read()


# ------------------------------------------------------------------------------------------------ BID
class BidTest(Base):
    def test_valid_unknown_goes_out_upper_trimmed_and_is_noted(self):
        self.run_task(mail('SB ALL @ WW < MD5USR   $  ab12md5bbs  '))
        self.assertEqual(self.queued(), [(101, 'AB12MD5BBS')])
        self.assertTrue(self.db.bbs_bid_exists('AB12MD5BBS'), 'noted in the BID table')
        self.assertEqual(self.pn(), [])
        self.assertEqual(os.listdir(self.dir), [])

    def test_without_bid_new_own(self):
        self.run_task(mail('SP MD6USR < MD5USR'))
        self.assertEqual(self.queued(), [(101, '')])

    def test_length_edges(self):
        for bid, ok in (('A', True), ('A' * 12, True), ('A' * 13, False)):
            with self.subTest(bid=bid):
                self.setUp()
                self.run_task(mail(f'SB ALL @ WW < MD5USR ${bid}'))
                self.assertEqual(bool(self.queued()), ok)
                if not ok:
                    self.assertIn('invalid BID', ''.join(t for _, t in self.pn()))

    def test_invalid_chars_refused(self):
        for bid in ('AB\x01CD', 'AB\x7fCD', 'ÄBC', 'AB\xa0CD'):
            with self.subTest(bid=bid):
                self.setUp()
                self.run_task(mail(b'SB ALL @ WW < MD5USR $' + bid.encode('utf-8')))
                self.assertEqual(self.queued(), [])
                self.assertEqual(self.stored, [])
                (topic, text), = self.pn()
                self.assertEqual(topic, 'IMPORT ERROR')
                self.assertIn('invalid BID', text)

    def test_known_in_bid_table_or_db_refused(self):
        for bid in ('OLD1MD2BBS', 'old1md2bbs', 'INDB1MD3BBS'):
            with self.subTest(bid=bid):
                self.setUp()
                data = mail(f'SB ALL @ WW < MD5USR ${bid}', 'Alt') + mail('SP MD6USR < MD5USR', 'Gut')
                self.run_task(data)
                self.assertEqual([m['subject'] for m, _ in self.stored], ['Gut'], 'the others are imported')
                self.assertEqual(self.failed_text(), mail(f'SB ALL @ WW < MD5USR ${bid}', 'Alt'))
                (topic, text), = self.pn()
                self.assertIn(f"Refused: ALL 'Alt': BID {bid.upper()} known", text)
                self.assertIn('1 mail(s) not stored', text)

    def test_twice_in_the_same_file_second_refused(self):
        a = mail('SB ALL @ WW < MD5USR $NEW1MD5BBS', 'Eins')
        b = mail('SB WX @ WW < MD5USR $new1md5bbs', 'Zwei')
        self.run_task(a + b)
        self.assertEqual(self.queued(), [(101, 'NEW1MD5BBS')])
        self.assertEqual(self.failed_text(), b)
        self.assertIn("BID NEW1MD5BBS known", self.pn()[0][1])

    def test_later_import_refused(self):
        self.run_task(mail('SB ALL @ WW < MD5USR $NEW2MD5BBS'))
        self.box.send_sysop_msg.reset_mock()
        self.run_task(mail('SB ALL @ WW < MD5USR $NEW2MD5BBS', 'Spaeter'))
        self.assertEqual(len(self.stored), 1)
        self.assertIn('BID NEW2MD5BBS known', self.pn()[0][1])

    def test_partner_sees_it_known_after_import(self):
        """ 'a second copy ... from a partner is refused': the forward check asks is_bid_in_db """
        from bbs.bbs_constant import FWD_RESP_OK
        self.assertEqual(self.box.is_bid_in_db('NEW3MD5BBS'), FWD_RESP_OK)
        self.run_task(mail('SB ALL @ WW < MD5USR $NEW3MD5BBS'))
        self.assertNotEqual(self.box.is_bid_in_db('NEW3MD5BBS'), FWD_RESP_OK)

    def test_refused_store_does_not_note_the_bid(self):
        self.box.new_own_msg = mock.Mock(return_value=0)
        self.run_task(mail('SB ALL @ WW < MD5USR $NEW4MD5BBS'))
        self.assertFalse(self.db.bbs_bid_exists('NEW4MD5BBS'), 'not stored: put back it must go through')

    def test_not_queued_keeps_bid_noted(self):
        self.box.add_local_msg_to_fwd_by_id = mock.Mock(return_value=False)
        self.run_task(mail('SB ALL @ WW < MD5USR $NEW5MD5BBS'))
        self.assertTrue(self.db.bbs_bid_exists('NEW5MD5BBS'))
        self.assertIn('MID 101', self.pn()[0][1])

    def test_refused_reason_has_no_control_bytes(self):
        self.run_task(mail(b'SB ALL @ WW < MD5USR $AB\x1b[2JCD'))
        text = self.pn()[0][1]
        self.assertNotIn('\x1b', text)

    def test_put_back_failed_after_fix(self):
        self.run_task(mail('SB ALL @ WW < MD5USR $OLD1MD2BBS', 'Alt'))
        name = [n for n in os.listdir(self.dir) if '.failed-' in n][0]
        with open(os.path.join(self.dir, name), 'rb') as f:
            data = f.read().replace(b'$OLD1MD2BBS', b'$NEW6MD5BBS')
        os.remove(os.path.join(self.dir, name))
        self.box.send_sysop_msg.reset_mock()
        self.run_task(data)
        self.assertEqual(self.queued()[-1][1], 'NEW6MD5BBS')
        self.assertEqual(self.pn(), [])


# ------------------------------------------------------------------------------------------------ R: lines
class OriginTest(Base):
    OWN = 'MD1BBS.#TEST.DEU.EU'

    def sender_bbs(self, text):
        self.stored.clear()
        self.run_task(mail('SP MD6USR < MD5USR', text=text))
        (m, kind), = self.stored
        self.assertEqual(kind, 'user')
        return m

    def test_lowest_r_line_is_sender_bbs_lines_moved(self):
        text = (b'R:261226/0100Z @:MD3BBS.#B.DEU.EU #:2 [B] $:X',
                b'R:261225/2300Z @:MD2BBS.#HH.DEU.EU #:1 [A]', b'Hallo')
        m = self.sender_bbs(text)
        self.assertEqual(m['sender_bbs'], 'MD2BBS.#HH.DEU.EU')
        # BBS-151 (KOORDINATION>BBS-152, bbs_forward.md 3.15): the R: lines go into the header, the rest stays
        self.assertEqual(m['msg'], b'Hallo\r', 'R: lines moved out of the text')
        self.assertIn(text[0] + b'\r\n' + text[1], bytes(m['header']))

    def test_no_r_line_own_box(self):
        self.assertEqual(self.sender_bbs((b'Hallo',))['sender_bbs'], self.OWN)

    def test_blank_line_before_r_line_own_box(self):
        self.assertEqual(self.sender_bbs((b'', b'R:261225/2300Z @:MD2BBS.#HH.DEU.EU'))['sender_bbs'], self.OWN)

    def test_r_line_not_first_own_box(self):
        self.assertEqual(self.sender_bbs((b'Hallo', b'R:261225/2300Z @:MD2BBS.#HH.DEU.EU'))['sender_bbs'],
                         self.OWN)

    def test_r_lines_after_other_text_do_not_count(self):
        text = (b'R:261226/0100Z @:MD3BBS.#B.DEU.EU', b'Text', b'R:261225/2300Z @:MD2BBS.#HH.DEU.EU')
        self.assertEqual(self.sender_bbs(text)['sender_bbs'], 'MD3BBS.#B.DEU.EU')

    def test_bad_address_own_box(self):
        for line in (b'R:261225/2300Z @:MD2BBS.#H!H.DEU.EU', b'R:261225/2300Z @:' + b'A' * 41,
                     b'R:261225/2300Z @:#HH.DEU.EU', b'R:261225/2300Z kein at'):
            with self.subTest(line=line):
                self.assertEqual(self.sender_bbs((line, b'Hallo'))['sender_bbs'], self.OWN)

    def test_lowercase_address_upper(self):
        self.assertEqual(self.sender_bbs((b'R:261225/2300Z @:md2bbs.#hh.deu.eu', b'x'))['sender_bbs'],
                         'MD2BBS.#HH.DEU.EU')

    def test_crlf_file(self):
        data = mail('SP MD6USR < MD5USR', text=(b'R:261225/2300Z @:MD2BBS.#HH.DEU.EU', b'x')).replace(b'\r', b'\r\n')
        self.run_task(data)
        self.assertEqual(self.stored[0][0]['sender_bbs'], 'MD2BBS.#HH.DEU.EU')

    def test_head_from_bbs_still_not_used(self):
        self.assertEqual(self.sender_bbs((b'Hallo',))['sender_bbs'], self.OWN)
        self.stored.clear()
        self.run_task(mail('SP MD6USR < MD5USR@MD7BBS.#X.DEU.EU'))
        self.assertEqual(self.stored[0][0]['sender_bbs'], self.OWN)


if __name__ == '__main__':
    unittest.main()
