import cli  # noqa: F401  (import order: avoids circular imports)
"""
PLAN_DATEN S1 (KOORDINATION>CONFIG-28): database backend and login in the config ('db_cfg')
instead of constants in cfg/constant.py. The password is a secret (not exported, not logged).
"""
import json
import pickle
import unittest
from unittest import mock

from cfg import cfg_transfer, constant, db_cfg
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

TEST_PASS = 'test-secret-xyz'


class DbCfgTest(unittest.TestCase):
    def test_default_from_constants(self):
        cfg = db_cfg.getNew_db_cfg()
        self.assertEqual(cfg['backend'], 'mysql' if constant.MYSQL else 'sqlite')
        self.assertEqual(cfg['name'], constant.MYSQL_DB)
        self.assertEqual(cfg['user'], constant.MYSQL_USER)
        self.assertEqual(cfg['port'], db_cfg.DEFAULT_MYSQL_PORT)

    def test_changed_constants_taken_over(self):
        with mock.patch.multiple(constant, MYSQL=True, MYSQL_DB='md_db', MYSQL_HOST='db.example'):
            cfg = db_cfg.getNew_db_cfg()
        self.assertEqual((cfg['backend'], cfg['name'], cfg['host']), ('mysql', 'md_db', 'db.example'))

    def test_password_only_with_mysql(self):
        # G2: with SQLite the shipped password of constant.py does not go into the config
        with mock.patch.multiple(constant, MYSQL=False, MYSQL_PASS=TEST_PASS):
            self.assertEqual(db_cfg.getNew_db_cfg()['password'], '')
        with mock.patch.multiple(constant, MYSQL=True, MYSQL_PASS=TEST_PASS):
            self.assertEqual(db_cfg.getNew_db_cfg()['password'], TEST_PASS)

    def test_normalize_maint(self):
        # G3
        good = db_cfg.getNew_db_maint_cfg()
        self.assertEqual(db_cfg.normalize_db_maint_cfg(good), good)
        bad = db_cfg.normalize_db_maint_cfg({
            'backup_on': 'yes', 'time': '25:00', 'backup_dir': '../elsewhere', 'keep_daily': 0,
            'keep_weekly': True, 'check_on': 1, 'check_weekday': 7, 'future': 1})
        self.assertEqual({k: v for k, v in bad.items() if k != 'future'}, good)
        self.assertEqual(bad['future'], 1)
        ok = db_cfg.normalize_db_maint_cfg({'time': ' 04:15 ', 'backup_dir': '/media/usb/popt',
                                            'keep_daily': 7, 'check_weekday': 0, 'backup_on': True})
        self.assertEqual((ok['time'], ok['backup_dir'], ok['keep_daily'], ok['check_weekday'], ok['backup_on']),
                         ('04:15', '/media/usb/popt', 7, 0, True))
        self.assertEqual(db_cfg.normalize_db_maint_cfg(None), good)

    def test_conn_hist_keep_days(self):
        # DB>CONFIG-3: 0 = never delete stays valid; same default and limit as the DB side
        norm = db_cfg.normalize_db_maint_cfg
        self.assertEqual(db_cfg.getNew_db_maint_cfg()['conn_hist_keep_days'], 365)
        # same rule as the DB and the nightly job (CORE>CONFIG-9): clamp above the limit, text as number
        for value, result in ((0, 0), (36500, 36500), (36501, 36500), (-1, 365), ('30', 30), ('x', 365), (None, 365)):
            with self.subTest(value=value):
                self.assertEqual(norm({'conn_hist_keep_days': value})['conn_hist_keep_days'], result)
        try:
            from sql_db import db_conn_hist
        except ImportError:
            return
        if hasattr(db_conn_hist, 'CONN_HIST_KEEP_DAYS'):        # DB part (feature/db) merged
            self.assertEqual(db_conn_hist.CONN_HIST_KEEP_DAYS, 365)
            self.assertEqual(db_conn_hist.CONN_HIST_KEEP_DAYS_MAX, db_cfg.MAINT_LIMITS['conn_hist_keep_days'][1])

    def test_net_inventory_purge_on(self):
        # CORE>DB-5: switch of the night job's inventory purge, on by default, only a real bool counts
        norm = db_cfg.normalize_db_maint_cfg
        self.assertIs(db_cfg.getNew_db_maint_cfg()['net_inventory_purge_on'], True)
        for value, result in ((False, False), (True, True), (0, True), ('no', True), (None, True)):
            with self.subTest(value=value):
                self.assertIs(norm({'net_inventory_purge_on': value})['net_inventory_purge_on'], result)
        self.assertIs(norm({})['net_inventory_purge_on'], True)              # older config without the key

    def test_bbs_hold_log_keep_days(self):
        # R41: same rule as sql_db.db_bbs_hold.hold_log_keep_days, 0 = never delete
        norm = db_cfg.normalize_db_maint_cfg
        self.assertEqual(db_cfg.getNew_db_maint_cfg()['bbs_hold_log_keep_days'], 90)
        for value, result in ((0, 0), (3650, 3650), (3651, 3650), (-1, 90), ('30', 30), ('x', 90), (None, 90)):
            with self.subTest(value=value):
                self.assertEqual(norm({'bbs_hold_log_keep_days': value})['bbs_hold_log_keep_days'], result)
        self.assertEqual(norm({})['bbs_hold_log_keep_days'], 90)
        try:
            from sql_db import db_bbs_hold
        except ImportError:
            return
        self.assertEqual(db_bbs_hold.HOLD_LOG_KEEP_DAYS, 90)
        self.assertEqual(db_bbs_hold.HOLD_LOG_KEEP_DAYS_MAX, db_cfg.MAINT_LIMITS['bbs_hold_log_keep_days'][1])

    def test_normalize(self):
        cfg = db_cfg.normalize_db_cfg({'backend': ' MySQL ', 'port': '99999', 'name': ' md_db ',
                                       'user': 5, 'password': ' p ', 'future': 1})
        self.assertEqual(cfg['backend'], 'mysql')
        self.assertEqual(cfg['port'], db_cfg.DEFAULT_MYSQL_PORT)
        self.assertEqual(cfg['name'], 'md_db')
        self.assertEqual(cfg['user'], constant.MYSQL_USER)     # invalid -> default
        self.assertEqual(cfg['password'], ' p ')                # kept as typed
        self.assertEqual(cfg['future'], 1)                      # newer PoPT
        self.assertEqual(db_cfg.normalize_db_cfg({'backend': 'oracle'})['backend'],
                         db_cfg.getNew_db_cfg()['backend'])
        self.assertEqual(db_cfg.normalize_db_cfg(None), db_cfg.getNew_db_cfg())

    def test_for_log_hides_password(self):
        out = db_cfg.db_cfg_for_log({'user': 'u', 'password': TEST_PASS})
        self.assertEqual(out, {'user': 'u', 'password': '***'})
        self.assertEqual(db_cfg.db_cfg_for_log({'password': ''})['password'], '')


class MainCfgDbTest(TmpDataDirMixin, unittest.TestCase):
    def test_old_config_starts_unchanged(self):
        with open(CFG_data_path + CFG_MAIN_data_file, 'wb') as file:
            pickle.dump({'mh_cfg': {}}, file, 2)                # file of an older PoPT: no db_cfg
        cfg = Main_CFG()
        self.assertEqual(cfg.get_db_cfg(), db_cfg.getNew_db_cfg())

    def test_set_get_and_stored(self):
        cfg = Main_CFG()
        cfg.set_db_cfg({'backend': 'mysql', 'name': 'other_db', 'password': TEST_PASS})
        self.assertEqual(cfg.get_db_cfg()['name'], 'other_db')
        cfg.save_MAIN_CFG_to_file()
        again = Main_CFG()
        self.assertEqual(again.get_db_cfg()['name'], 'other_db')
        # later changes of the constants no longer count
        with mock.patch.object(constant, 'MYSQL_DB', 'changed_db'):
            self.assertEqual(Main_CFG().get_db_cfg()['name'], 'other_db')

    def test_get_is_a_copy(self):
        cfg = Main_CFG()
        cfg.get_db_cfg()['name'] = 'x'
        self.assertNotEqual(cfg.get_db_cfg()['name'], 'x')

    def test_export_without_password_import_keeps_local(self):
        cfg = Main_CFG()
        cfg.set_db_cfg({'backend': 'mysql', 'name': 'md_db', 'password': TEST_PASS})
        doc = cfg_transfer.build_export(cfg, sections=['database'])
        text = json.dumps(doc)
        self.assertNotIn(TEST_PASS, text)
        self.assertIn('md_db', text)
        self.assertIn('database', cfg_transfer.RESTART_SECTIONS)
        doc['sections']['database']['db_cfg']['name'] = 'md2_db'
        cfg_transfer.apply_import(cfg, doc, backup=False)
        self.assertEqual(cfg.get_db_cfg()['name'], 'md2_db')
        self.assertEqual(cfg.get_db_cfg()['password'], TEST_PASS)   # local secret kept

    def test_export_with_secrets(self):
        cfg = Main_CFG()
        cfg.set_db_cfg({'password': TEST_PASS})
        doc = cfg_transfer.build_export(cfg, sections=['database'], with_secrets=True)
        self.assertIn(TEST_PASS, json.dumps(doc))

    def test_db_maint_default_stored_and_exported(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_CFG_by_key('db_maint_cfg'), db_cfg.getNew_db_maint_cfg())
        maint = cfg.get_CFG_by_key('db_maint_cfg')
        maint['backup_on'] = True
        cfg.set_CFG_by_key('db_maint_cfg', maint)
        cfg.save_MAIN_CFG_to_file()
        self.assertTrue(Main_CFG().get_CFG_by_key('db_maint_cfg')['backup_on'])
        doc = cfg_transfer.build_export(cfg, sections=['database'])
        self.assertTrue(doc['sections']['database']['db_maint_cfg']['backup_on'])
        doc['sections']['database']['db_maint_cfg']['keep_daily'] = 0     # import is normalized
        cfg_transfer.apply_import(cfg, doc, backup=False)
        self.assertEqual(cfg.get_db_maint_cfg()['keep_daily'], db_cfg.getNew_db_maint_cfg()['keep_daily'])
        self.assertTrue(cfg.get_db_maint_cfg()['backup_on'])

    def test_password_not_logged(self):
        cfg = Main_CFG()
        cfg.set_db_cfg({'password': TEST_PASS})
        with self.assertLogs('PoPT', 'DEBUG') as logs:
            cfg.save_MAIN_CFG_to_file()
            cfg.request_save()
            cfg.close_saves(30)
        self.assertNotIn(TEST_PASS, '\n'.join(logs.output))



class MaintTimeTest(unittest.TestCase):
    def test_valid_maint_time(self):
        for text, ok in (('03:30', True), (' 23:59 ', True), ('00:00', True), ('24:00', False), ('3:30', False),
                         ('03:60', False), ('', False), (None, False), (330, False)):
            with self.subTest(text=text):
                self.assertIs(db_cfg.valid_maint_time(text), ok)


if __name__ == '__main__':
    unittest.main()
