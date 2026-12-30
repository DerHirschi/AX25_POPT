"""Autosave V2 migration (DEV-Config): one backup of the config files per start before runtime data
leaves popt_cfg.popt - for the runtime files (cfg/runtime_store.py) and for the connection history
before its import into the SQL database (ax25Statistics, S3). Real Main_CFG and SQLite in a temporary
data/ directory. Invented calls (MD<n>xxx).
"""
import cli  # noqa: F401  (import order of the PoPT modules, as in the other tests)

import os
import pickle
import unittest
from datetime import datetime, timedelta
from unittest import mock

from ax25.ax25_util import ax25Statistics
from ax25.ax25_util.ax25Statistics import MH
from cfg import popt_config, runtime_store
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.default_config import getNew_ConnHistory_struc
from cfg.popt_config import Main_CFG
from cfg.runtime_store import RuntimeSpec
from sql_db import db_main
from sql_db.db_main import SQL_Database

from cfg_tmpdir import TmpDataDirMixin
from db_close_helper import close_sql  # noqa: E402

WAIT = 30
T0 = datetime(2026, 12, 1, 10, 0, 0)
KEEP = ax25Statistics.CONN_HIST_PICKLE_KEEP
SPEC = {'t': RuntimeSpec('t_runtime.popt', dict, (('t_old',),))}


def ent(minutes):
    return getNew_ConnHistory_struc(
        ch_id=1, port_id=0, from_call='MD1AAA', own_call='MD9OWN', via=[], locator='', distance=0,
        typ='USER', conn_incoming=True, time=T0 + timedelta(minutes=minutes), disco=True,
        inter_connect=False, duration=timedelta(seconds=30), tx_bytes_n=1, rx_bytes_n=2, tx_pack_n=1,
        rx_pack_n=1, image_typ='USER-DISCO-IN')


def read_pickle(path):
    with open(path, 'rb') as file:
        return pickle.load(file)


class V2MoveBackupTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        for target in (popt_config, runtime_store, ax25Statistics, db_main):
            quiet = mock.patch.object(target, 'logger')
            quiet.start()
            self.addCleanup(quiet.stop)
        for target in (popt_config, runtime_store):
            spec = mock.patch.object(target, 'RUNTIME_FILES', SPEC)
            spec.start()
            self.addCleanup(spec.stop)
        with mock.patch.object(db_main, 'MYSQL', False):
            self.sql = SQL_Database(port_handler=None)
        self.assertIsNotNone(self.sql.db)

    def tearDown(self):
        close_sql(self.sql)     # all connections: Windows keeps data/popt_db locked otherwise (W-T2)
        super().tearDown()

    # helpers
    @staticmethod
    def write_main(config):
        with open(CFG_data_path + CFG_MAIN_data_file, 'wb') as file:
            pickle.dump(config, file, 2)

    def start(self):
        """ One PoPT start: Main_CFG, then the MH connection history on the database (PoPTCore.set_DB). """
        cfg = Main_CFG()
        self.addCleanup(cfg.close_saves, WAIT)
        with mock.patch.object(ax25Statistics, 'POPT_CFG', cfg):
            mh = MH.__new__(MH)
            mh._init_conn_hist_state(cfg.get_conn_hist())
            mh._init_conn_hist_db(self.sql)
        return cfg, mh

    @staticmethod
    def stop(cfg, mh):
        with mock.patch.object(ax25Statistics, 'POPT_CFG', cfg):
            mh.save_conn_hist()
        cfg.save_MAIN_CFG_to_file()

    @staticmethod
    def backups():
        path = CFG_data_path + 'backup'
        return sorted(d for d in os.listdir(path) if d.endswith('-runtime')) if os.path.isdir(path) else []

    def backup_main(self, name):
        return read_pickle(os.path.join(CFG_data_path, 'backup', name, CFG_MAIN_data_file))

    # tests
    def test_history_only_backup_before_import(self):
        # no runtime file data to move (e.g. no APRS): the history move alone makes the backup
        hist = [ent(m) for m in range(KEEP + 100)]
        self.write_main({'conn_history': hist})
        cfg, mh = self.start()
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(self.backup_main(self.backups()[0])['conn_history'], hist)
        self.assertEqual(self.sql.conn_hist_count(), len(hist))
        self.stop(cfg, mh)
        self.assertEqual(len(read_pickle(CFG_data_path + CFG_MAIN_data_file)['conn_history']), KEEP)

    def test_one_backup_for_runtime_files_and_history(self):
        hist = [ent(m) for m in range(KEEP + 1)]
        self.write_main({'conn_history': hist, 't_old': {'k': 1}})
        self.start()
        self.assertEqual(len(self.backups()), 1)
        saved = self.backup_main(self.backups()[0])
        self.assertEqual(saved['t_old'], {'k': 1})
        self.assertEqual(saved['conn_history'], hist)

    def test_second_start_no_new_backup(self):
        self.write_main({'conn_history': [ent(m) for m in range(KEEP + 50)], 't_old': {'k': 1}})
        self.stop(*self.start())
        cfg, mh = self.start()
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(self.sql.conn_hist_count(), KEEP + 50)
        self.assertEqual(len(mh.get_conn_hist()), KEEP + 50)

    def test_small_history_no_backup(self):
        self.write_main({'conn_history': [ent(m) for m in range(KEEP)]})
        self.start()
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.sql.conn_hist_count(), KEEP)

    def test_backup_fails_history_stays(self):
        hist = [ent(m) for m in range(KEEP + 10)]
        self.write_main({'conn_history': hist})
        with mock.patch.object(popt_config, 'make_backup', side_effect=OSError('disk full')):
            cfg, mh = self.start()
        self.assertIsNone(mh._conn_hist_db)
        self.sql.check_tables_exists('conn_hist')      # not even created: the database was not touched
        self.assertEqual(self.sql.conn_hist_count(), 0)
        self.stop(cfg, mh)
        self.assertEqual(read_pickle(CFG_data_path + CFG_MAIN_data_file)['conn_history'], hist)
        # next start: backup works, the move follows
        self.start()
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(self.sql.conn_hist_count(), len(hist))

    def test_backup_before_move_once(self):
        cfg = Main_CFG()
        self.addCleanup(cfg.close_saves, WAIT)
        first = cfg.backup_before_move()
        self.assertEqual(cfg.backup_before_move(), first)
        self.assertEqual(self.backups(), [os.path.basename(first)])


if __name__ == '__main__':
    unittest.main()
