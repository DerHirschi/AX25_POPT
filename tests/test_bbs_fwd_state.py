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
        self.assertEqual(dict(active=2, queued=3, held=None, last_error=None, last_error_ts=None), st)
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

    def test_copy_each_call(self):
        bbs = _bbs()
        a = bbs.fwd_state()
        a['active'] = 99
        self.assertEqual(2, bbs.fwd_state()['active'])


if __name__ == '__main__':
    unittest.main()
