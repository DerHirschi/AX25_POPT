"""R42 BBS hunt: FBB keywords (F> FF FQ FS **) count only as a whole line at its start.

Before, `b'FF' in rx_buff` matched anywhere: a proposal block that came in two frames, with 'FF' in a hierarchical
address (#FFM), a call or a BID in its first frame, was taken as the partner's FF. PoPT then sent its own proposals
or FQ and ended the session; the partner offered the same block again next time, so the forward with it was stuck.
Invented calls only (MD1BBS, MD2BBS, users MD3../MD4..).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs.bbs_constant import CNTRL_Z
from bbs.bbs_fwd_connection import BBSConnection
from test_bbs_fwd_w0rli_flow import SID_XR, Box, FlowEnv, link, take

GREETING = b'[FBB-7.0.10-AB1FHMRX$]\rMD2BBS BBS>\r'
FB1 = b'FB P MD4ABC MD2BBS MD3USR@MD1BBS.#FFM.DEU.EU 12_MD2BBS 120\r'
FB2 = b'FB P MD4AFF MD2BBS MD3USR 13_MD2BFF 140\r'


class KeywordLines(FlowEnv):

    def start(self):
        box = Box('MD2BBS')
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        self.assertTrue(take(conn).endswith(b'FF\r'))
        return box, fwd, conn

    def test_block_in_two_frames_with_ff_inside(self):
        box, fwd, conn = self.start()
        self.feed(fwd, FB1 + FB2)                                   # first frame: no F> yet, 'FF' inside
        self.assertEqual(take(conn), b'')                           # wait for the rest, no FQ
        self.assertFalse(fwd.is_closed())
        self.feed(fwd, b'F> 00\r')
        out = take(conn)
        self.assertTrue(out.startswith(b'FS '), out)
        self.assertEqual(len(out.strip().split()[1]), 2, out)      # one answer per proposal
        self.assertFalse(fwd.is_closed())
        self.assertEqual(box.errors(), 0)

    def test_keyword_needs_its_line_end(self):
        box, fwd, conn = self.start()
        self.feed(fwd, b'F')
        self.feed(fwd, b'F')                                        # 'FF' without CR: not yet
        self.assertEqual(take(conn), b'')
        self.assertFalse(fwd.is_closed())
        self.feed(fwd, b'\r')
        self.assertEqual(take(conn), b'FQ\r')
        self.assertTrue(fwd.is_closed())

    def test_crlf_peer(self):
        """ a peer that ends lines with CR LF: the proposals still count (leading LF dropped) """
        box, fwd, conn = self.start()
        self.feed(fwd, FB1.replace(b'\r', b'\r\n') + b'F> 00\r\n')
        out = take(conn)
        self.assertTrue(out.startswith(b'FS '), out)
        self.assertEqual(len(out.strip().split()[1]), 1, out)
        self.assertFalse(fwd.is_closed())

    def test_ff_inside_a_line_is_no_ff(self):
        box, fwd, conn = self.start()
        self.feed(fwd, b'Info: OFF line\r')                         # some text, not a keyword line
        self.assertEqual(take(conn), b'')
        self.assertFalse(fwd.is_closed())


class FsCount(FlowEnv):
    """ R42 BBS hunt: an FS answer with fewer or more answers than proposals must not end the session at the
        partner's next F>/FF; the mails it took are acked 'S+', the others stay for later """

    def offer_two(self, fs):
        box = Box('MD2BBS', mails=[('P', 'MD3USR', 'MD2BBS', 'MD4ABC', '21_MD1BBS'),
                                   ('P', 'MD3USR', 'MD2BBS', 'MD4ABC', '22_MD1BBS')])
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        self.assertIn(b'22_MD1BBS', take(conn))
        self.feed(fwd, fs)
        self.assertIn(b'Test 21_MD1BBS', take(conn))
        return box, fwd, conn

    def test_short_fs(self):
        box, fwd, conn = self.offer_two(b'FS +\r')                  # one answer for two proposals
        self.feed(fwd, FB1 + b'F> 00\r')                            # partner's own block
        self.assertFalse(fwd.is_closed())
        self.assertTrue(take(conn).startswith(b'FS '))
        self.assertEqual(box.acks, {'21_MD1BBS': 'S+', '22_MD1BBS': 'SW'})
        self.assertEqual(box.errors(), 0)

    def test_long_fs(self):
        box, fwd, conn = self.offer_two(b'FS +-+\r')                # three answers for two proposals
        self.feed(fwd, b'FF\r')
        self.assertEqual(box.acks, {'21_MD1BBS': 'S+', '22_MD1BBS': 'S-'})
        self.assertEqual(box.errors(), 0)

    def test_fs_bang_zero(self):
        box, fwd, conn = self.offer_two(b'FS !0-\r')                # '!0' = accepted from the start
        self.feed(fwd, b'FF\r')
        self.assertEqual(box.acks, {'21_MD1BBS': 'S+', '22_MD1BBS': 'S-'})

    def test_no_proposals_taken_after_a_failed_ack(self):
        """ if the ack still ends the session, the partner's block is not taken (no FS on a closed link) """
        box, fwd, conn = self.offer_two(b'FS ++\r')
        fwd._tx_fs_list = '+'                                        # forced mismatch
        self.feed(fwd, FB1 + b'F> 00\r')
        self.assertTrue(fwd.is_closed())
        self.assertNotIn(b'FS ', take(conn))
        box.bbs.insert_incoming_fwd_bid.assert_not_called()


class IncomingBidFreed(FlowEnv):
    """ R42 BBS hunt: a mail that could not be stored must not block its BID for later offers (any partner) """

    def slave(self, box):
        cb = link(box.partner)
        fb = BBSConnection(box.bbs, cb, tx=False)
        self.feed(fb, f'{SID_XR}\r'.encode())
        take(cb)
        return fb, cb

    def receive(self, store_ok):
        box = Box('MD2XR')
        if not store_ok:
            box.bbs.get_db.return_value.bbs_insert_msg_fm_fwd.side_effect = lambda m: False
        fb, cb = self.slave(box)
        self.feed(fb, b'SB ALL @ WW < MD4XYZ $BL77\r')
        self.assertEqual(take(cb), b'OK\r')
        self.feed(fb, b'Titel\r\rText\r' + CNTRL_Z + b'\r')
        return box

    def test_failed_store_frees_the_bid(self):
        box = self.receive(store_ok=False)
        box.bbs.insert_incoming_fwd_bid.assert_called_with('BL77')
        box.bbs.delete_incoming_fwd_bid.assert_called_with('BL77')

    def test_good_store_frees_the_bid(self):
        box = self.receive(store_ok=True)
        self.assertEqual([m['bid'] for m in box.stored], ['BL77'])
        box.bbs.delete_incoming_fwd_bid.assert_called_with('BL77')


class StoredMailNoFalseError(IncomingBidFreed):
    """ R42 hunt (review 4): an error after a good store (BID/path notes, mail alarm) or in the user DB update
        is no parser error: no mail_rx_error, no rx_error copy and sysop PN, and the mail is stored """
    test_failed_store_frees_the_bid = test_good_store_frees_the_bid = None

    def run_with(self, where):
        import logging
        from unittest import mock
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        box = Box('MD2XR')
        if where == 'notes':
            box.bbs.note_rx_path.side_effect = RuntimeError('graph gone')
        elif where == 'alarm':
            box.bbs.get_port_handler.return_value.api.set_pmsMailAlarm.side_effect = RuntimeError('gui gone')
        fb, cb = self.slave(box)
        if where == 'userdb':
            fb._userDB = mock.Mock()
            fb._userDB.set_PRmail_address.side_effect = RuntimeError('user db gone')
        with mock.patch.object(BBSConnection, '_keep_rx_error') as keep:
            self.feed(fb, b'SB ALL @ WW < MD4XYZ $BL78\r')
            self.assertEqual(take(cb), b'OK\r')
            self.feed(fb, b'Titel\r\rText\r' + CNTRL_Z + b'\r')
        keep.assert_not_called()
        self.assertEqual([m['bid'] for m in box.stored], ['BL78'])
        stats = [c[0][1] for c in box.bbs.set_bbs_statistic.call_args_list]
        self.assertNotIn('mail_rx_error', stats)
        self.assertIn('mail_bl_rx', stats)

    def test_notes_fail(self):
        self.run_with('notes')

    def test_alarm_fails(self):
        self.run_with('alarm')

    def test_user_db_fails(self):
        self.run_with('userdb')


class OptionalCounters(FsCount):
    """ KOORDINATION>BBS-52 counting patch (keys of DEV-Config CONFIG-39): FBB session, own '-' answers """
    test_short_fs = test_long_fs = test_fs_bang_zero = test_no_proposals_taken_after_a_failed_ack = None

    def counted(self, box, key):
        return sum(c[0][2] for c in box.bbs.count_opt_statistic.call_args_list if c[0][1] == key)

    def test_session_and_rx_no(self):
        box = Box('MD2BBS', mails=[('P', 'MD3USR', 'MD2BBS', 'MD4ABC', '21_MD1BBS')], have=('12_MD2BBS',))
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        take(conn)
        self.assertEqual(self.counted(box, 'sessions_fbb'), 1)
        self.assertEqual(self.counted(box, 'sessions_w0rli'), 0)
        self.feed(fwd, b'FS +\r')
        take(conn)
        self.feed(fwd, FB1 + b'F> 00\r')
        self.assertTrue(take(conn).startswith(b'FS -'))
        self.assertEqual(self.counted(box, 'mail_rx_no'), 1)

    def test_reject_is_no_rx_no(self):
        box = Box('MD2BBS', mails=[('P', 'MD3USR', 'MD2BBS', 'MD4ABC', '21_MD1BBS')])
        box.bbs.check_reject_tab.return_value = 'R'
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        take(conn)
        self.feed(fwd, b'FS +\r')
        take(conn)
        self.feed(fwd, FB1 + b'F> 00\r')
        self.assertTrue(take(conn).startswith(b'FS -'))             # R is sent as '-' without B1
        self.assertEqual(self.counted(box, 'mail_rx_no'), 0)


class OptionalCountersMain(unittest.TestCase):
    """ bbs_main: silent while the stored statistic lacks a key (config before DEV-Config 7ebed756) """

    def box(self, stat):
        from bbs import bbs_main
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._fwd_BBS_q = {'MD2BBS': {'bbs_fwd_statistic': dict(stat), 'bbs_fwd_byte_c': 0,
                                     'bbs_fwd_q': {'7_MD4BBS': {'flag': 'S-', 'typ': 'P'}}}}
        return box

    def test_silent_without_key(self):
        from log_assert import assert_no_logs
        box = self.box({'mail_pn_tx': 0})
        with assert_no_logs(self, level='ERROR'):
            box.count_opt_statistic('MD2BBS', 'mail_tx_no')
        self.assertNotIn('mail_tx_no', box._fwd_BBS_q['MD2BBS']['bbs_fwd_statistic'])

    def test_tx_no_counted_on_s_minus(self):
        box = self.box({'mail_tx_no': 0})
        self.assertTrue(box._set_bbs_byte_c('MD2BBS', '7_MD4BBS'))
        self.assertEqual(box._fwd_BBS_q['MD2BBS']['bbs_fwd_statistic']['mail_tx_no'], 1)


if __name__ == '__main__':
    unittest.main()
