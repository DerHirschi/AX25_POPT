""" GUI-35 system schema: bbs.fwd_state() from memory, no DB access. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest
from unittest.mock import MagicMock

from bbs.bbs_main import BBS


def _bbs():
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'test> '
    bbs._fwd_connections = [object(), object()]
    bbs._fwd_BBS_q = {'MD1BBS': {'bbs_fwd_q': {'1_X': {}, '2_X': {}}}, 'MD2BBS': {'bbs_fwd_q': {}},
                      'MD3BBS': {'bbs_fwd_error_c': 0, 'bbs_fwd_q': {'3_X': {}}}}
    bbs._last_fwd_error = None
    bbs._db = MagicMock()
    return bbs


class TestFwdState(unittest.TestCase):
    def test_counts_without_db(self):
        bbs = _bbs()
        st = bbs.fwd_state()
        self.assertEqual(dict(active=2, queued=3, held=None, last_error=None, last_error_ts=None, rx_bytes=0,
                              tx_bytes=0), st)
        self.assertEqual([], bbs._db.mock_calls)

    def test_last_error(self):
        bbs = _bbs()
        bbs.set_bbs_statistic = MagicMock()
        bbs.set_error('MD3BBS')
        st = bbs.fwd_state()
        self.assertEqual('MD3BBS: session error', st['last_error'])
        self.assertLessEqual(abs(st['last_error_ts'] - time.time()), 5)
        bbs.note_fwd_error('MD1BBS', 'x' * 200)
        self.assertEqual(80, len(bbs.fwd_state()['last_error']))

    def test_bytes_since_start(self):
        """ SY6 (GUI>BBS-58): sums of all partners, only rising, also after a partner is gone """
        bbs = _bbs()
        bbs._fwd_bytes = {'bytes_rx': 0, 'bytes_tx': 0}
        bbs._fwd_BBS_q['MD1BBS']['bbs_fwd_statistic'] = {'bytes_rx': 0, 'bytes_tx': 0}
        bbs.set_bbs_statistic('MD1BBS', 'bytes_rx', 100)
        bbs.set_bbs_statistic('MD1BBS', 'bytes_tx', 40)
        bbs.set_bbs_statistic('MD1BBS', 'mail_bytes_rx', 7)          # not a byte count of the link
        del bbs._fwd_BBS_q['MD1BBS']
        bbs.set_bbs_statistic('MD1BBS', 'bytes_rx', 5)               # partner gone: still counted
        bbs.set_bbs_statistic('MD2BBS', 'bytes_tx', -3)              # never down
        st = bbs.fwd_state()
        self.assertEqual((st['rx_bytes'], st['tx_bytes']), (105, 40))
        del bbs._fwd_bytes                                           # an object without the counter
        self.assertEqual((bbs.fwd_state()['rx_bytes'], bbs.fwd_state()['tx_bytes']), (0, 0))

    def test_copy_each_call(self):
        bbs = _bbs()
        a = bbs.fwd_state()
        a['active'] = 99
        self.assertEqual(2, bbs.fwd_state()['active'])


if __name__ == '__main__':
    unittest.main()
