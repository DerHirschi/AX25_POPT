""" BBS-22: 'Connection Timeout ... Dead Connection?' must clean up completely.

After t_o_dead_conn minutes without RX/TX the session is ended: abort sent,
error counted, global FWD headers and the session removed, next try only
after t_o_next_conn, AX.25 link released and disconnected.
5 + 30 minutes (defaults) give the ~36 min rhythm seen in a live log.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import time
import unittest

from bbs.bbs_fwd_connection import BBSConnection


class _Ax:
    def __init__(self):
        self.tx = []
        self.disco = 0
        self.bbs_connection = 'set'

    def send_data(self, data):
        self.tx.append(data)

    def conn_disco(self):
        self.disco += 1


class _Bbs:
    def __init__(self):
        self.calls = []

    def end_fwd_conn(self, conn):
        self.calls.append('end_fwd_conn')
        return True

    def set_bbs_timeout(self, call):
        self.calls.append(('timeout', call))

    def set_error(self, call):
        self.calls.append(('error', call))

    def set_bbs_statistic(self, *_a, **_k):
        pass


class _Db:
    def __init__(self):
        self.released = None

    def bbs_outMsg_release_wait_by_list(self, lst):
        self.released = lst


def _conn(state, idle_s, dead_min=5):
    c = object.__new__(BBSConnection)
    c._logTag = 'T '
    c._dest_bbs_call = 'MD7BOX'
    c._fwd_cfg = {'t_o_dead_conn': dead_min}
    c._state = state
    c._closed = False
    c._stop_req = False
    c._send_next_time = ['1_MD4BBS']
    c._ax25_conn = _Ax()
    c._bbs = _Bbs()
    c._db = _Db()
    c._conn_to_timer = time.time() - idle_s
    return c


class TestDeadConnTimeout(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)

    def tearDown(self):
        logging.disable(logging.NOTSET)

    def test_no_timeout_before_limit(self):
        c = _conn(2, idle_s=4 * 60)
        c._check_conn_timeout()
        self.assertFalse(c._closed)
        self.assertEqual(0, c._ax25_conn.disco)

    def test_timeout_in_handshake_cleans_up(self):
        c = _conn(2, idle_s=5 * 60 + 1)
        c._check_conn_timeout()
        self.assertTrue(c._closed)
        self.assertEqual([b'**\r'], c._ax25_conn.tx)
        self.assertEqual([('error', 'MD7BOX'), 'end_fwd_conn', ('timeout', 'MD7BOX')], c._bbs.calls)
        self.assertEqual(['1_MD4BBS'], c._db.released)
        self.assertEqual([], c._send_next_time)
        self.assertIsNone(c._ax25_conn.bbs_connection)
        self.assertEqual(1, c._ax25_conn.disco)

    def test_timeout_while_receiving_mail(self):
        c = _conn(4, idle_s=5 * 60 + 1)
        c._check_conn_timeout()
        self.assertEqual([b'*** Checksum error\r'], c._ax25_conn.tx)
        self.assertIn('end_fwd_conn', c._bbs.calls)

    def test_second_end_does_nothing(self):
        # AX.25 DISC after the timeout calls end_conn() again
        c = _conn(2, idle_s=5 * 60 + 1)
        c._check_conn_timeout()
        c.end_conn()
        c.connection_cron()
        self.assertEqual(1, c._ax25_conn.disco)
        self.assertEqual(1, c._bbs.calls.count('end_fwd_conn'))

    def test_zero_means_default_5_min(self):
        # KOORDINATION decision: 0 no longer switches the timeout off (a silent partner blocked the port for good)
        c = _conn(2, idle_s=10 ** 6, dead_min=0)
        c._check_conn_timeout()
        self.assertTrue(c._closed)
        c = _conn(2, idle_s=4 * 60, dead_min=0)
        c._check_conn_timeout()
        self.assertFalse(c._closed)


class _AxL2(_Ax):
    """ link with a TX backlog in L2 (what was handed over and is not acknowledged yet) """
    def __init__(self, pending):
        super().__init__()
        self.pending = pending

    def _tx_pending_bytes(self):
        return self.pending


class _AxOld(_Ax):
    """ link without _tx_pending_bytes (older L2, NET/ROM L4): buffer length + unACK frames """
    def __init__(self, tx_len, unack):
        super().__init__()
        self.get_tx_buff_len = tx_len
        self.get_unACK_buff_len = unack


class TestDeadConnL2Backlog(unittest.TestCase):
    """ BBS-F1 (Testwache funk_cb_2212, digi): A hands 5 mails to L2 at once, over the busy digi they need ~300 s.
        The timer ran from the hand-over and ended the forward while the mails were still moving. """

    def setUp(self):
        logging.disable(logging.CRITICAL)

    def tearDown(self):
        logging.disable(logging.NOTSET)

    def test_shrinking_backlog_keeps_session(self):
        c = _conn(5, idle_s=4 * 60 + 50)
        c._ax25_conn = _AxL2(5000)
        c._check_conn_timeout()             # first look: no reference yet
        c._ax25_conn.pending = 3000         # acks came in
        c._conn_to_timer -= 20              # now past 5 min since the hand-over
        c._check_conn_timeout()
        self.assertFalse(c._closed)
        self.assertGreater(c._conn_to_timer, time.time() - 5)

    def test_stuck_backlog_still_times_out(self):
        # peer RNR / no acks: the backlog does not move, the dead-connection timeout must stay
        c = _conn(5, idle_s=4 * 60 + 50)
        c._ax25_conn = _AxL2(5000)
        c._check_conn_timeout()
        c._conn_to_timer -= 20
        c._check_conn_timeout()
        self.assertTrue(c._closed)

    def test_empty_backlog_times_out(self):
        c = _conn(5, idle_s=4 * 60 + 50)
        c._ax25_conn = _AxL2(0)
        c._check_conn_timeout()
        c._conn_to_timer -= 20
        c._check_conn_timeout()
        self.assertTrue(c._closed)

    def test_link_without_pending_bytes(self):
        c = _conn(5, idle_s=4 * 60 + 50)
        c._ax25_conn = _AxOld(2000, 7)
        c._check_conn_timeout()
        c._ax25_conn.get_tx_buff_len = 1000
        c._conn_to_timer -= 20
        c._check_conn_timeout()
        self.assertFalse(c._closed)

    def test_unreadable_link_keeps_plain_timer(self):
        c = _conn(5, idle_s=5 * 60 + 1)
        c._ax25_conn = _AxOld('x', 0)
        c._check_conn_timeout()
        self.assertTrue(c._closed)


if __name__ == '__main__':
    unittest.main()
