"""B14 (data plan S1): SQL_Database reads backend and login from the database settings of the config
(POPT_CFG.get_db_cfg of DEV-Config) and falls back to cfg/constant.py. Invented values only."""
import os
import sys
import types
import unittest
from unittest import mock

import cfg.popt_config  # noqa: F401  (see TestDbSettings.setUp)
from cfg_tmpdir import TmpDataDirMixin
from sql_db import db_main
from sql_db.db_main import SQL_Database, SQLITE_DB_FILE, db_settings

SECRET = 'not-a-real-pw-4711'


def mysql_cfg(**kw):
    cfg = dict(backend='mysql', host='192.0.2.10', port=10093, name='popt_test', user='md1abc', password=SECRET)
    cfg.update(kw)
    return cfg


class _FakeMySQLModule(types.ModuleType):
    """ Stands in for sql_db.my_sql (no server, no driver needed): records the config it gets. """

    def __init__(self):
        super().__init__('sql_db.my_sql')
        self.configs = []
        outer = self

        class SQL_DB:
            def __init__(self, config):
                outer.configs.append(dict(config))
                self.conn = None

            def close(self):
                pass
        self.SQL_DB = SQL_DB


class TestDbSettings(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.fake = _FakeMySQLModule()
        # patch.dict restores sys.modules at the end of each test: a module first imported inside a test (here
        # cfg.popt_config) would be dropped from it but stay an attribute of its package. Python 3.8's mock then
        # patched that old module while db_settings() imported a new one (real config: SQLite; vps only).
        # Imported above, it is part of the saved sys.modules.
        patcher = mock.patch.dict(sys.modules, {'sql_db.my_sql': self.fake})
        patcher.start()
        self.addCleanup(patcher.stop)

    def open(self, settings=None, getter=None):
        cfg_obj = types.SimpleNamespace() if getter is None else types.SimpleNamespace(get_db_cfg=getter)
        with mock.patch('cfg.popt_config.POPT_CFG', cfg_obj), self.assertLogs('PoPT', 'DEBUG') as logs:
            db = SQL_Database(port_handler=None, db_cfg=settings)
        self.addCleanup(lambda: db.db and db.db.close())
        return db, '\n'.join(logs.output)

    def test_mysql_from_config_name_and_port(self):
        db, log = self.open(getter=lambda: mysql_cfg())
        self.assertTrue(db.MYSQL)
        self.assertEqual(len(self.fake.configs), 1)
        got = self.fake.configs[0]
        self.assertEqual((got['database'], got['host'], got['port'], got['user']),
                         ('popt_test', '192.0.2.10', 10093, 'md1abc'))
        self.assertEqual(got['password'], SECRET)
        self.assertIs(got['raise_on_warnings'], False)              # warnings are logged, not raised (KOORDINATION 21.12.)
        self.assertIs(got['get_warnings'], True)
        self.assertNotIn(SECRET, log)                               # never logged

    def test_sqlite_from_config_keeps_the_file(self):
        db, _log = self.open(getter=lambda: mysql_cfg(backend='sqlite', name='popt_test'))
        self.assertFalse(db.MYSQL)
        self.assertEqual(self.fake.configs, [])
        self.assertEqual(db._db_config, {'database': SQLITE_DB_FILE})
        self.assertTrue(os.path.isfile(os.path.join('data', SQLITE_DB_FILE)))
        self.assertFalse(os.path.exists(os.path.join('data', 'popt_test')))

    def test_explicit_settings_win(self):
        db, _log = self.open(settings=mysql_cfg(port=None), getter=lambda: mysql_cfg(backend='sqlite'))
        self.assertTrue(db.MYSQL)
        self.assertEqual(self.fake.configs[0]['port'], db_main.DEFAULT_MYSQL_PORT)

    def test_without_config_key_constants_as_before(self):
        with mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace()), \
                mock.patch.object(db_main, 'MYSQL', False):
            settings = db_settings()
        self.assertEqual(settings['backend'], 'sqlite')
        self.assertEqual(set(settings), {'backend', 'host', 'port', 'name', 'user', 'password'})
        with mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace()), \
                mock.patch.object(db_main, 'MYSQL', True):
            self.assertEqual(db_settings()['backend'], 'mysql')

    def test_broken_config_falls_back(self):
        def broken():
            raise KeyError('db_cfg')
        for getter in (broken, lambda: {'backend': 'oracle'}, lambda: None):
            with mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace(get_db_cfg=getter)), \
                    mock.patch.object(db_main, 'MYSQL', False), self.assertLogs('PoPT', 'WARNING') as logs:
                self.assertEqual(db_settings()['backend'], 'sqlite')
            self.assertIn('cfg/constant.py', logs.output[0])

    def test_real_config_object(self):
        """ The POPT_CFG of this PoPT: with get_db_cfg (DEV-Config S1) or without (before the merge). """
        settings = db_settings()
        self.assertIn(settings['backend'], ('sqlite', 'mysql'))


if __name__ == '__main__':
    unittest.main()
