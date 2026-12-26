"""R66 Fund 4 (a), mail import BID (doc/protokolle/bbs_mail_import.md 5.): a valid '$BID' this box does not know
goes out with the mail and is known from then on; a known or invalid one refuses that mail (into '.failed', the
reason in the sysop PN); without '$BID' a new own BID as before. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import logging
import os
import tempfile
import unittest
from unittest import mock

from bbs import bbs_main
from bbs import bbs_mail_import as imp
from bbs.bbs_constant import FWD_RESP_OK, FWD_RESP_TAB


def mail(head, subject):
    return head + b'\r' + subject + b'\rText\r/EX\r'


class TestImportBid(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        imp._STUCK.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = os.path.join(tmp.name, 'import.poxt')
        self.known = {'OLD123MD2BBS'}
        box = self.box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._pms_cfg = {'user': 'MD1BBS', 'regio': '#TEST.DEU.EU'}
        box.send_sysop_msg = mock.Mock()
        box.is_bid_in_db = lambda bid: FWD_RESP_TAB[bid in self.known]
        box.note_rx_bid = mock.Mock(side_effect=lambda bid, mid: self.known.add(bid))
        box.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        mids = iter(range(41, 60))
        box.new_own_msg = mock.Mock(side_effect=lambda m, kind: next(mids))

    def run_task(self, data):
        with open(self.file, 'wb') as f:
            f.write(data)
        with mock.patch.object(bbs_main, 'take_mail_import', lambda store: imp.take_mail_import(store, self.file)):
            self.box._mail_import_task()

    def queued(self):
        return [(c.kwargs['mid'], c.kwargs['bid']) for c in self.box.add_local_msg_to_fwd_by_id.call_args_list]

    def test_unknown_bid_kept_and_noted(self):
        self.assertEqual(self.box.is_bid_in_db('A0001KMD5BBS'), FWD_RESP_OK)
        self.run_task(mail(b'SB ALL @ WW < MD5USR $a0001kmd5bbs', b'Eins') + mail(b'SP MD6USR < MD5USR', b'Zwei'))
        self.assertEqual(self.queued(), [(41, 'A0001KMD5BBS'), (42, '')])       # without $: a new own BID
        self.box.note_rx_bid.assert_called_once_with('A0001KMD5BBS', 41)
        self.box.send_sysop_msg.assert_not_called()
        self.assertEqual(os.listdir(os.path.dirname(self.file)), [])

    def test_known_invalid_and_twice_in_the_file_refused(self):
        self.run_task(mail(b'SB ALL @ WW < MD5USR $OLD123MD2BBS', b'Bekannt')
                      + mail(b'SB ALL @ WW < MD5USR $TOOLONGBID12345', b'Lang')
                      + mail(b'SB ALL @ WW < MD5USR $NEW1MD5BBS', b'Neu')
                      + mail(b'SB ALL @ WW < MD5USR $NEW1MD5BBS', b'Nochmal'))
        self.assertEqual(self.queued(), [(41, 'NEW1MD5BBS')])
        [(topic, text)] = [c[0] for c in self.box.send_sysop_msg.call_args_list]
        self.assertEqual(topic, 'IMPORT ERROR')
        self.assertIn('3 mail(s) not stored', text)
        self.assertIn("ALL 'Bekannt': BID OLD123MD2BBS known", text)
        self.assertIn("ALL 'Lang': invalid BID", text)
        self.assertIn("ALL 'Nochmal': BID NEW1MD5BBS known", text)
        [failed] = [n for n in os.listdir(os.path.dirname(self.file)) if '.failed-' in n]
        with open(os.path.join(os.path.dirname(self.file), failed), 'rb') as f:
            body = f.read()
        self.assertIn(b'Bekannt', body)
        self.assertNotIn(b'\rNeu\r', body)


class TestOriginBbs(unittest.TestCase):
    """ Fund 4 (A): R: lines at the start of the text give the sender BBS (the lowest one); they stay in the text """

    def test_lowest_r_line_at_the_start(self):
        text = (b'R:261220/1010Z @:MD3BBS.#NI.DEU.EU #:12 $:A01MD3BBS\r'
                b'R:261220/1000Z @:MD2BBS.#HH.DEU.EU #:7 $:A01MD2BBS\rHallo\r')
        self.assertEqual(imp.origin_bbs(text), 'MD2BBS.#HH.DEU.EU')
        for other in (b'\r' + text, b'Hallo\r' + text, b'R:261220/1000Z ohne Adresse\rx\r',
                      b'R:261220/1000Z @:MD2BBS.#H?H #:7\rx\r', b''):
            self.assertEqual(imp.origin_bbs(other), '', other)                # not at the start or bad: own box

    def test_task_sets_it_and_moves_the_line(self):
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._pms_cfg = {'user': 'MD1BBS', 'regio': '#TEST.DEU.EU'}
        box.send_sysop_msg = mock.Mock()
        box.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        box.new_own_msg = mock.Mock(return_value=41)
        r_line = b'R:261220/1000Z @:MD2BBS.#HH.DEU.EU #:7 $:A01MD2BBS'
        with tempfile.TemporaryDirectory() as tmp:
            name = os.path.join(tmp, 'import.poxt')
            with open(name, 'wb') as f:
                f.write(mail(b'SP MD6USR < MD5USR', b'Weiter').replace(b'Text', r_line + b'\rText')
                        + mail(b'SP MD7USR < MD5USR', b'Eigen'))
            with mock.patch.object(bbs_main, 'take_mail_import', lambda store: imp.take_mail_import(store, name)):
                box._mail_import_task()
        first, second = [c[0][0] for c in box.new_own_msg.call_args_list]
        self.assertEqual(first['sender_bbs'], 'MD2BBS.#HH.DEU.EU')
        # BBS-151 (bbs_forward.md 3.15): the R: line went into the header, the text starts after it
        self.assertTrue(first['msg'].startswith(b'Text'))
        self.assertIn(r_line, first['header'])
        self.assertEqual(second['sender_bbs'], 'MD1BBS.#TEST.DEU.EU')

if __name__ == '__main__':
    unittest.main()
