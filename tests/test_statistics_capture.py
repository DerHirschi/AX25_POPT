"""Characterisation tests (DEV-Statistik S1/S0): how the port statistic is recorded.

ax25PortStatistic.PortStatistic sums frames per port into a minute buffer; on the first frame of
another minute the buffer is written as one PortStatistic row per port. ax25Statistics.MH is the
facade with the historic method names. The tests pin the current behaviour, including the known
fault F1 from berichte/BERICHT_STATISTIK_ANALYSE.md; its wanted behaviour is kept as an
expectedFailure test, so the fix in round S2a turns it into an "unexpected success".
"""
import unittest
from collections import deque
from datetime import datetime
from unittest.mock import MagicMock, patch

from ax25.ax25_util import ax25PortStatistic
from ax25.ax25_util.ax25PortStatistic import PortStatistic, get_port_stat_struct
from ax25.ax25_util.ax25Statistics import MH

from stat_fake import RecordingDB, frame, make_clock

T0 = datetime(2026, 12, 19, 10, 5, 0)


def make_stat(db=None):
    """PortStatistic created while the module clock is patched (start minute = clock)."""
    stat = PortStatistic()
    stat.set_DB(db)
    return stat


def make_mh(db=None):
    """MH facade without __init__ (no MH file, no config): only the port statistic part."""
    mh = MH.__new__(MH)
    mh.port_statistic = make_stat(db)
    return mh


class _ClockCase(unittest.TestCase):

    def setUp(self):
        self.clock = make_clock(T0)
        patcher = patch.object(ax25PortStatistic, 'datetime', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.db = RecordingDB()
        self.mh = make_mh(self.db)
        self.stat = self.mh.port_statistic

    def at(self, hour, minute, second=0):
        self.clock.current = datetime(2026, 12, 19, hour, minute, second)

    def feed(self, port_id=0, **kw):
        self.stat.add_frame(port_id, frame(**kw))


class TestStruct(unittest.TestCase):

    def test_struct_keys(self):
        struct = get_port_stat_struct()
        flags = ('I', 'SABM', 'DM', 'DISC', 'REJ', 'SREJ', 'RR', 'RNR', 'UI', 'UA', 'FRMR')
        expected = {'N_pack', 'DATA_W_HEADER', 'DATA', 'time'} | set(flags) | {f'n_{f}' for f in flags}
        self.assertEqual(set(struct), expected)
        self.assertTrue(all(struct[k] == 0 for k in struct if k != 'time'))

    def test_struct_time_is_current_minute(self):
        clock = make_clock(datetime(2026, 12, 19, 10, 5, 42, 123))
        with patch.object(ax25PortStatistic, 'datetime', clock):
            self.assertEqual(get_port_stat_struct()['time'], '2026-12-19 10:05:00')


class TestMinuteBuffer(_ClockCase):

    def test_frames_of_one_minute_are_summed(self):
        self.feed(flag='I', raw_len=30, payload_len=14)
        self.feed(flag='I', raw_len=40, payload_len=24)
        self.feed(flag='RR', raw_len=16, payload_len=0)
        buf = self.stat._stat_buf[0]
        self.assertEqual(buf['N_pack'], 3)
        self.assertEqual((buf['n_I'], buf['I']), (2, 70))           # count and bytes incl. header
        self.assertEqual((buf['n_RR'], buf['RR']), (1, 16))
        self.assertEqual(buf['DATA_W_HEADER'], 86)
        self.assertEqual(buf['DATA'], 38)
        self.assertEqual(self.db.rows, [])                            # nothing written within the minute

    def test_ports_have_own_buffers(self):
        self.feed(port_id=0)
        self.feed(port_id=3, flag='UI')
        self.assertEqual(sorted(self.stat._stat_buf), [0, 3])
        self.assertEqual(self.stat._stat_buf[3]['n_UI'], 1)
        self.assertEqual(self.stat._stat_buf[0]['n_UI'], 0)

    def test_unknown_frame_type_only_in_totals(self):
        for flag in ('SABME', 'XID', 'TEST', ''):
            self.feed(flag=flag, raw_len=20, payload_len=5)
        buf = self.stat._stat_buf[0]
        self.assertEqual(buf['N_pack'], 4)
        self.assertEqual(buf['DATA_W_HEADER'], 80)
        self.assertEqual(sum(v for k, v in buf.items() if k.startswith('n_')), 0)

    def test_minute_change_writes_one_row_per_port(self):
        self.feed(port_id=0)
        self.feed(port_id=1, flag='UI', raw_len=50, payload_len=30)
        self.at(10, 6)
        self.feed(port_id=0)                                          # first frame of the next minute
        self.assertEqual(len(self.db.rows), 2)
        by_port = {r['port_id']: r for r in self.db.rows}
        self.assertEqual(by_port[0]['time'], '2026-12-19 10:05:00')
        self.assertEqual(by_port[0]['N_pack'], 1)
        self.assertEqual(by_port[1]['n_UI'], 1)
        self.assertEqual(by_port[1]['DATA'], 30)
        # the new minute starts with a fresh buffer holding the triggering frame
        self.assertEqual(list(self.stat._stat_buf), [0])
        self.assertEqual(self.stat._stat_buf[0]['time'], '2026-12-19 10:06:00')
        self.assertEqual(self.stat._stat_buf[0]['N_pack'], 1)

    def test_quiet_minutes_write_no_rows(self):
        self.feed()
        self.at(10, 40)                                               # 35 minutes without traffic
        self.feed()
        self.assertEqual([r['time'] for r in self.db.rows], ['2026-12-19 10:05:00'])

    def test_row_time_is_first_frame_of_minute_not_rx_time(self):
        self.at(10, 5, 59)
        self.feed()                                                   # frame rx_time is 10:00 (stat_fake)
        self.at(10, 6)
        self.feed()
        self.assertEqual(self.db.rows[0]['time'], '2026-12-19 10:05:00')

    def test_without_db_nothing_is_flushed(self):
        stat = make_stat(db=None)
        stat.add_frame(0, frame())
        self.at(10, 6)
        stat.add_frame(0, frame())
        self.assertEqual(stat._stat_buf[0]['N_pack'], 2)              # keeps summing into one buffer

    # --- F2 (fixed in S0): the full minute timestamp is compared, not only the minute number -----
    def test_F2_same_minute_number_one_hour_later_is_a_new_row(self):
        self.feed()
        self.at(11, 5)                                                # other hour, same minute number
        self.feed()
        self.assertEqual([r['time'] for r in self.db.rows], ['2026-12-19 10:05:00'])
        self.assertEqual(self.stat._stat_buf[0]['time'], '2026-12-19 11:05:00')


class TestSavePortStat(_ClockCase):
    """Autosave / shutdown: MH.save_PortStat() (core/popt_core.save_popt_data)."""

    def test_save_writes_running_minute(self):
        self.feed()
        self.feed(port_id=2, flag='UI')
        self.mh.save_PortStat()
        self.assertEqual(sorted(r['port_id'] for r in self.db.rows), [0, 2])

    def test_save_without_db_is_noop(self):
        mh = make_mh(db=None)
        mh.port_statistic.add_frame(0, frame())
        mh.save_PortStat()                                            # must not raise

    # --- F1: the buffer is not cleared -> the minute is written twice ---------------------------
    def test_F1_autosave_then_minute_change_writes_minute_twice(self):
        self.feed()
        self.mh.save_PortStat()                                       # autosave in the middle of 10:05
        self.feed()
        self.at(10, 6)
        self.feed()
        times = [r['time'] for r in self.db.rows]
        self.assertEqual(times, ['2026-12-19 10:05:00', '2026-12-19 10:05:00'])
        self.assertEqual([r['N_pack'] for r in self.db.rows], [1, 2])   # second row contains the first

    @unittest.expectedFailure
    def test_F1_wanted_each_frame_counted_once(self):
        self.feed()
        self.mh.save_PortStat()
        self.feed()
        self.at(10, 6)
        self.feed()
        self.assertEqual(sum(r['N_pack'] for r in self.db.rows if r['time'] == '2026-12-19 10:05:00'), 2)


class TestMhInput(unittest.TestCase):
    """mh_input(): only received frames reach the buffer; the byte counters see RX here and TX in tx_out."""

    def setUp(self):
        self.mh = make_mh()
        self.mh._mh_inp_buffer = MagicMock()

    def test_rx_frame_buffered_and_counted(self):
        self.mh.mh_input(frame(raw_len=33), port_id=1, tx=False)
        self.mh._mh_inp_buffer.buffer_write.assert_called_once()
        self.assertEqual(self.mh.get_port_byte_counters(), {1: (33, 0, 1, 0)})

    def test_tx_frame_is_ignored(self):
        self.mh.mh_input(frame(raw_len=33), port_id=1, tx=True)
        self.mh._mh_inp_buffer.buffer_write.assert_not_called()
        self.assertEqual(self.mh.get_port_byte_counters(), {})

    def test_tx_bytes_only_via_count_port_bytes(self):
        self.mh.count_port_bytes(1, 40, tx=True)
        self.mh.count_port_bytes(1, 10, tx=False)
        self.assertEqual(self.mh.get_port_byte_counters(), {1: (10, 40, 1, 1)})


class TestBandwidth(unittest.TestCase):

    def setUp(self):
        self.clock = make_clock(T0)
        patcher = patch.object(ax25PortStatistic, 'datetime', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_unknown_port_is_zero(self):
        self.assertEqual(make_mh().get_bandwidth(5), [0.0] * 60)

    def test_percent_of_baud_newest_first(self):
        mh = make_mh()
        mh.port_statistic._bandwidth = {0: deque([0] * 59 + [750], maxlen=60)}   # 750 bytes in newest 10 s
        bw = mh.get_bandwidth(0, baud=1200)                             # 1200 Bd = 1500 bytes / 10 s
        self.assertEqual(len(bw), 60)
        self.assertAlmostEqual(bw[0], 50.0)
        self.assertEqual(sum(bw[1:]), 0.0)

    def test_percent_capped_at_100(self):
        mh = make_mh()
        mh.port_statistic._bandwidth = {0: deque([0] * 59 + [10 ** 6], maxlen=60)}
        self.assertEqual(mh.get_bandwidth(0, baud=1200)[0], 100.0)

    def test_frames_fill_10s_buckets(self):
        stat = make_stat()
        f = frame(raw_len=20)
        f['rx_time'] = datetime(2026, 12, 19, 10, 5, 3)
        stat.add_frame(0, f)
        f2 = frame(raw_len=30)
        f2['rx_time'] = datetime(2026, 12, 19, 10, 5, 25)              # two buckets later
        stat.add_frame(0, f2)
        self.assertEqual(list(stat._bandwidth[0])[-3:], [20, 0, 30])


if __name__ == '__main__':
    unittest.main()
