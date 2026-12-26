"""R42 BBS hunt: a partner answering '!offset' (resume) although B1 was not negotiated got the whole block back as
'later' in every session, with no limit - no mail to it went any more. After FWD_OFFSET_MAX such answers for one
mail that mail is given up ('EO', sysop PN); the others of the block wait as before. Invented calls only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import MagicMock, call

from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_main import BBS

BIDS = ['1_MD1BBS', '2_MD1BBS']


def conn(bbs, fs=b'FS !1234+'):
    c = object.__new__(BBSConnection)
    c._logTag = 'T '
    c._dest_bbs_call = 'MD7BOX'
    c._bbs = bbs
    c._db = MagicMock()
    c._rx_buff = fs + b'\r'
    c._tx_msg_BIDs = list(BIDS)
    c._tx_msg_header = b'x'
    c._send_next_time = []
    c._get_fwd_id = lambda bid: bid + '-MD7BOX'
    c._tx_out_msg_by_bid = MagicMock()
    c.end_conn = MagicMock()
    c._state = 5
    return c


class OffsetLimit(unittest.TestCase):
    def setUp(self):
        self.bbs = MagicMock()
        real = object.__new__(BBS)
        self.bbs.note_fwd_offset = real.note_fwd_offset

    def session(self):
        c = conn(self.bbs)
        c._wait_f_accept_msg()
        c._tx_out_msg_by_bid.assert_not_called()
        self.assertEqual(21, c._state)
        return c

    def test_given_up_after_the_limit(self):
        for _ in range(BBSConnection.FWD_OFFSET_MAX - 1):
            c = self.session()
            self.assertEqual(['1_MD1BBS-MD7BOX', '2_MD1BBS-MD7BOX'], c._send_next_time)
        self.bbs.ack_next_fwd_q.reset_mock()
        with self.assertLogs('BBS', 'WARNING') as cm:     # R67 log levels B4: the partner's doing, a WARNING
            c = self.session()
        self.assertTrue(any('resume at an offset' in r.getMessage() and r.levelname == 'WARNING' for r in cm.records))
        self.assertEqual(['2_MD1BBS-MD7BOX'], c._send_next_time)        # the other one waits as before
        self.assertEqual([call('1_MD1BBS-MD7BOX', 'EO'), call('2_MD1BBS-MD7BOX', 'SW')],
                         self.bbs.ack_next_fwd_q.call_args_list)
        self.bbs.send_sysop_msg.assert_called_once()
        self.assertNotIn('1_MD1BBS', [b for b in c._send_next_time])

    def test_count_starts_again_after_giving_up(self):
        for _ in range(BBSConnection.FWD_OFFSET_MAX):
            self.bbs.note_fwd_offset('1_MD1BBS-MD7BOX')
        self.assertEqual(1, self.bbs.note_fwd_offset('1_MD1BBS-MD7BOX'))

    def test_no_counter_no_give_up(self):
        """ a BBS object without note_fwd_offset (old fakes): wait as before """
        bbs = MagicMock(spec=['ack_next_fwd_q', 'send_sysop_msg'])
        for _ in range(5):
            c = conn(bbs)
            c._wait_f_accept_msg()
            self.assertEqual(2, len(c._send_next_time))
        bbs.send_sysop_msg.assert_not_called()


if __name__ == '__main__':
    unittest.main()
