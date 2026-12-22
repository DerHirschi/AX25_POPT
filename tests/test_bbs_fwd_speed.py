"""
PRIO 58d stage 1 (measure): speed per forward partner from the last sessions (bbs_status.BBSStatus), shown in
'FWDINFO STATUS <call>' and given to statistics by BBS.get_partner_speeds. Calls invented (MD<n>xxx).
"""
import unittest
from unittest import mock

from bbs import bbs_status as bs
from bbs.bbs_main import BBS
from test_bbs_status import A, B, NOW, FakeBBS

MIN = bs.SPEED_MIN_BYTES


class TestSpeed(unittest.TestCase):

    def test_median_of_clean_sessions(self):
        st = bs.BBSStatus()
        for i, (dur, size) in enumerate(((10, 3000), (10, 5000), (20, 2000 * 20), (4, 4000))):
            st.session_end(A, started=NOW + i * 100 - dur, now=NOW + i * 100, rx=size // 2, tx=size - size // 2)
        # 300, 500, 2000, 1000 B/s -> median of 4 = (500 + 1000) / 2
        self.assertEqual(st.speed(A), {'bps': 750, 'measured': 4, 'runs': 4, 'aborts': 0})
        st.session_end(A, started=NOW + 990, now=NOW + 1000, rx=MIN * 10)
        self.assertEqual(st.speed(A)['bps'], 1000)                  # 5 values: the middle one

    def test_small_short_and_failed_sessions_not_measured(self):
        st = bs.BBSStatus()
        st.session_end(A, started=NOW - 10, now=NOW, rx=MIN - 1)                    # too few bytes
        st.session_end(A, started=NOW + 99.5, now=NOW + 100, rx=MIN * 4)            # too short
        st.note_error(A, 'timeout', now=NOW + 150)
        st.session_end(A, started=NOW + 140, now=NOW + 200, rx=MIN * 4)             # failed
        self.assertEqual(st.speed(A), {'bps': None, 'measured': 0, 'runs': 3, 'aborts': 1})
        self.assertEqual(st.speed('MD9ZZZ'), {'bps': None, 'measured': 0, 'runs': 0, 'aborts': 0})

    def test_window_is_last_sessions(self):
        st = bs.BBSStatus()
        for i in range(bs.SPEED_SESSIONS):
            st.session_end(A, started=NOW + i * 100 - 10, now=NOW + i * 100, rx=1000 * 10)      # 1000 B/s
        st.note_error(A, 'connect', now=NOW + 5000)
        st.session_end(A, started=NOW + 4990, now=NOW + 5010)
        for i in range(bs.SPEED_SESSIONS):
            st.session_end(A, started=NOW + 9000 + i * 100 - 20, now=NOW + 9000 + i * 100, rx=200 * 20)
        self.assertEqual(st.speed(A), {'bps': 200, 'measured': bs.SPEED_SESSIONS, 'runs': bs.SPEED_SESSIONS,
                                       'aborts': 0})

    def test_snapshot_and_cli(self):
        st = bs.BBSStatus()
        st.session_end(A, started=NOW - 10, now=NOW, rx=3000, tx=1000)
        snap = st.snapshot(FakeBBS(), now=NOW)
        by = {p['call']: p for p in snap['partners']}
        self.assertEqual(by[A]['speed'], {'bps': 400, 'measured': 1, 'runs': 1, 'aborts': 0})
        self.assertEqual(by[B]['speed']['bps'], None)
        one = bs.format_cli(snap, partner=A)
        self.assertIn('Speed 400 B/s (median of 1), aborts 0/1', one)
        self.assertIn('Speed -', bs.format_cli(snap, partner=B).replace(bs.fmt.NONE_TXT, '-'))
        self.assertNotIn('Speed', bs.format_cli(snap))                  # the table keeps its width
        self.assertTrue(all(len(line) <= bs.fmt.LINE_WIDTH for line in one.split('\r')))
        self.assertEqual(st.speeds(), {A: {'bps': 400, 'measured': 1, 'runs': 1, 'aborts': 0}})


class TestSessionBytes(unittest.TestCase):

    def test_end_fwd_conn_passes_session_bytes(self):
        box = BBS.__new__(BBS)
        box._logTag = 't: '
        conn = mock.Mock()
        conn.get_dest_bbs_call.return_value = A
        conn._created, conn._rx_total, conn._tx_total = NOW - 10, 4000, 1000
        conn.get_fwd_header.return_value = []
        box._fwd_connections = [conn]
        box._update_fwd_alarm = lambda: None
        box._check_msg2fwd = lambda: None
        with mock.patch('time.time', return_value=NOW):
            self.assertTrue(box.end_fwd_conn(conn))
        self.assertEqual(box.get_partner_speeds(), {A: {'bps': 500, 'measured': 1, 'runs': 1, 'aborts': 0}})

    def test_connection_counts_tx(self):
        from bbs.bbs_fwd_connection import BBSConnection
        conn = BBSConnection.__new__(BBSConnection)
        conn._ax25_conn, conn._bbs, conn._dest_bbs_call = mock.Mock(), mock.Mock(), A
        conn._reset_conn_timeout = lambda: None
        conn._state = 0
        conn._connection_tx(b'x' * 300)
        conn._connection_tx(b'y' * 200)
        self.assertEqual(conn._tx_total, 500)


if __name__ == '__main__':
    unittest.main()
