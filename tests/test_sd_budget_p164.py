import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 164 S8 (SKIZZE_P164_SD_SCHONUNG section 5): the budget test. One simulated hour of a station on a real
SQLite file (WAL): 5 ports with frames every minute, 2 connects a minute (connection history), peer_params records,
an APRS-WX row a minute, the StatBatch on a fake clock and one autosave. It counts
- commits: SQL_DB.commit_query calls that end a write transaction;
- checkpoint rounds with work: the WAL checkpointer's own rule (db_checkpoint.round_due) replayed every poll on the
  real WAL frame count, each due round a real PASSIVE checkpoint;
- atomic rewrites (write_file_atomic) of the MH file and the main config at the autosave.
Limits per hour, SD mode: commits <= 12, rounds <= 8, rewrites <= 2 (0 without a change), uptime beats <= 2.
Without it: commits <= 130 (conn_hist keeps its own commit, section 7), rounds <= 70.
No bytes: they depend on the file system (sd_ws.sh measures them on the Pi).
Counter-checks: StatBatch.flush without db.transaction() - both red (318 commits in the SD mode, 478 normal);
ax25MHList._save_alarm_state without its digest - test_sd_mode_one_hour red (1 rewrite). """
import copy
import os
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from cfg import sd_mode
from cfg_tmpdir import TmpDataDirMixin

POLL_S = 0.5            # db_checkpoint.POLL_S: the checkpointer looks at the WAL this often
HOUR_S = 3600
T0 = datetime(2026, 12, 29, 10, 0)


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _Holding:
    """ stat_batch._BATCH[0] while the hour runs: holding() is true, the old writers only collect """
    def __init__(self, batch):
        self.batch = batch
        self.running = True


def _conn_ent(minute, n):
    from cfg.default_config import getNew_ConnHistory_struc
    return getNew_ConnHistory_struc(
        ch_id=1 + n, port_id=n % 5, from_call=f'MD{1 + n}ABC', own_call='MD9OWN', via=[], locator='JO00AA',
        distance=10, typ='USER', conn_incoming=True, time=T0 + timedelta(minutes=minute, seconds=10 + n),
        disco=True, inter_connect=False, duration=timedelta(seconds=40), tx_bytes_n=500, rx_bytes_n=900,
        tx_pack_n=5, rx_pack_n=9, image_typ='USER-DISCO-IN')


def _wx(minute):
    return {'from': 'MD1WX', 'to': 'APRS', 'via': '', 'path': [], 'port_id': 0, 'symbol': '_', 'symbol_table': '/',
            'locator': 'JO00aa', 'distance': 12.3, 'latitude': 50.0, 'longitude': 8.0, 'raw_timestamp': '',
            'comment': 'test', 'weather': {'temperature': 1.0 + minute / 10, 'humidity': 50, 'pressure': 1013.2},
            'luminosity': {}}


def _peer(minute, n):
    return {'call': f'MD{1 + n}ABC', 'port': n % 5, 'last_seen': (T0 + timedelta(minutes=minute)).timestamp(),
            'irtt_ms': 900 + minute, 'n_links': 1}


class Budget(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        saved = copy.deepcopy(sd_mode._state)
        self.addCleanup(lambda: sd_mode._state.update(saved))
        from ax25.ax25_util import ax25Statistics
        from sql_db import db_main
        for target in (db_main, ax25Statistics):
            quiet = mock.patch.object(target, 'logger')
            quiet.start()
            self.addCleanup(quiet.stop)
        p = mock.patch.object(ax25Statistics, 'POPT_CFG', mock.MagicMock())
        p.start()
        self.addCleanup(p.stop)

    # ------------------------------------------------------------------ the station
    def _station(self):
        from ax25.ax25_l3 import peer_params
        from ax25.ax25_util.ax25PortStatistic import PortStatistic
        from ax25.ax25_util.ax25Statistics import MH
        from sql_db import db_main
        from sql_db.db_main import SQL_Database
        from UserDB.peer_params import PeerParamsStore
        with mock.patch.object(db_main, 'MYSQL', False):
            db = SQL_Database(port_handler=None)
        self.assertIsNotNone(db.db)
        self.addCleanup(self._close, db)
        db.stop_checkpointer()              # the hour replays its rule (round_due) on a fake clock instead
        for group in ('port_stat', 'aprs', 'peer_params'):
            db.check_tables_exists(group)
        mh = MH.__new__(MH)
        mh._init_conn_hist_state([])
        mh._init_conn_hist_db(db)
        ps = PortStatistic()
        ps._db = db
        store = PeerParamsStore(db)
        peer_params.drain(None, 10 ** 6, 10.0)
        self.addCleanup(peer_params.drain, None, 10 ** 6, 10.0)
        return SimpleNamespace(db=db, mh=mh, ps=ps, store=store, path=db._sqlite_path())

    @staticmethod
    def _close(db):
        if db.db:
            db.db.close()
            db.db = None

    def _count_commits(self, db):
        counts = {'commits': 0}
        real = db.db.commit_query
        conn = db.db.conn

        def counting():
            if conn.in_transaction:         # a commit that ends a write (not an empty one after a read)
                counts['commits'] += 1
            return real()
        db.db.commit_query = counting
        return counts

    # ------------------------------------------------------------------ the hour
    def _one_hour(self, sd_on: bool) -> dict:
        from ax25.ax25_l3 import peer_params
        from ax25.ax25_util.ax25PortStatistic import get_port_stat_struct
        from core import stat_batch
        from core.notify import uptime_beat_s
        from sql_db import db_checkpoint
        sd_mode.init({'mode': 'on' if sd_on else 'off'}, '/')
        st = self._station()
        clock = _Clock()
        batch = stat_batch.StatBatch(lambda: st.db, clock=clock)
        batch.register('conn_hist', st.mh.conn_hist_task, own_tx=True)
        batch.register('port_stat', st.ps.batch_flush)
        batch.register('peer_params', lambda: peer_params.batch_drain(lambda: st.store))
        batch.register('aprs_wx', st.db.aprsWX_flush_pending)
        p = mock.patch.object(stat_batch, '_BATCH', [_Holding(batch)])
        p.start()
        self.addCleanup(p.stop)
        self.assertTrue(stat_batch.holding())
        # the state before the hour: everything written and checkpointed (start, a night job)
        st.db.wal_checkpoint('TRUNCATE')
        counts = self._count_commits(st.db)
        idle = db_checkpoint.idle_s()
        rounds, last, copied = 0, clock.t, None
        start = clock.t
        for step in range(int(HOUR_S / POLL_S)):
            clock.t = start + step * POLL_S
            if step % int(60 / POLL_S) == 0:            # a new minute: 5 port rows, 2 connects, peers, a WX row
                minute = step // int(60 / POLL_S)
                buf = {}
                for port in range(5):
                    row = get_port_stat_struct(T0 + timedelta(minutes=minute))
                    row['N_pack'] = 7
                    buf[port] = row
                with st.ps._lock:
                    st.ps._queue_rows(buf)
                for n in range(2):
                    st.mh.add_conn_hist(_conn_ent(minute, n))
                    peer_params.submit(_peer(minute, n))
                st.db.aprsWX_insert_data(_wx(minute))
            if batch.due():
                batch.flush()
            got = db_checkpoint.wal_frame_count(st.path)
            if not db_checkpoint.wal_bytes(st.path) or got is None:
                last = clock.t
                continue
            salts, frames = got
            left = frames - copied[1] if copied is not None and copied[0] == salts else frames
            if db_checkpoint.round_due(left, clock.t - last, idle=idle):
                db_checkpoint.checkpoint(st.path, 'PASSIVE')
                rounds += 1
                copied, last = (salts, frames), clock.t
        batch.flush()                                   # what the hour collected is written (no loss)
        counts['rounds'] = rounds
        counts['rewrites'] = self._autosave(st)
        counts['beats'] = HOUR_S // uptime_beat_s()
        counts['port_rows'] = st.db.db.conn.execute('SELECT COUNT(*) FROM PortStatistic').fetchone()[0]
        counts['conn_rows'] = st.db.conn_hist_count()
        counts['wx_rows'] = st.db.db.conn.execute('SELECT COUNT(*) FROM APRSwx').fetchone()[0]
        return counts

    def _autosave(self, st) -> int:
        """ one autosave of the hour: the MH file and the main config, both unchanged since the start """
        from ax25.ax25_util import ax25MHList, ax25Statistics
        from cfg import popt_config
        writes = []
        mh_file = os.path.join(os.getcwd(), 'mh.popt')
        mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
        cfg = popt_config.Main_CFG()
        self.addCleanup(cfg.close_saves, 10.0)
        real_mh, real_cfg = ax25MHList.write_file_atomic, popt_config.write_file_atomic
        with mock.patch.object(ax25MHList, 'CFG_mh_data_file', mh_file):
            mh.save_mh_data()                           # at the start
            self.assertTrue(cfg.request_save())
            self.assertTrue(cfg.flush_saves(10.0))
            with mock.patch.object(ax25MHList, 'write_file_atomic',
                                   lambda *a, **k: writes.append('mh') or real_mh(*a, **k)), \
                    mock.patch.object(popt_config, 'write_file_atomic',
                                      lambda *a, **k: writes.append('cfg') or real_cfg(*a, **k)):
                mh.save_mh_data()                       # the autosave of the hour
                self.assertTrue(cfg.request_save())
                self.assertTrue(cfg.flush_saves(10.0))
        return len(writes)

    # ------------------------------------------------------------------ the limits
    def _all_written(self, c):
        self.assertEqual(c['port_rows'], 300)
        self.assertEqual(c['conn_rows'], 120)
        self.assertEqual(c['wx_rows'], 60)

    def test_sd_mode_one_hour(self):
        c = self._one_hour(sd_on=True)
        self._all_written(c)
        self.assertLessEqual(c['commits'], 12, c)
        self.assertLessEqual(c['rounds'], 8, c)
        self.assertEqual(c['rewrites'], 0, c)       # nothing changed: nothing rewritten
        self.assertLessEqual(c['beats'], 2, c)

    def test_normal_mode_one_hour(self):
        c = self._one_hour(sd_on=False)
        self._all_written(c)
        self.assertLessEqual(c['commits'], 130, c)
        self.assertLessEqual(c['rounds'], 70, c)
        self.assertGreater(c['commits'], 12, c)     # the contrast: the SD mode is what saves the commits


if __name__ == '__main__':
    unittest.main()
