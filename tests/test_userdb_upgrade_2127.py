"""Upgrade path 2.127.11 -> current (KOORDINATION>USERDB-24): user DB and MH files written by 2.127.11 itself
(tests/old_userdb/v2_127_11, example values only) load without errors, keep every value the sysop set, and a
second save/load changes nothing."""
import json
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from cfg_tmpdir import TmpDataDirMixin
from cfg.logger_config import logger
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'old_userdb', 'v2_127_11')


def _copy(name, target):
    shutil.copy(os.path.join(FIXTURE, name), target)
    os.chmod(target, 0o600)


class UserDBUpgradeTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        _copy('UserDB.json', 'data/UserDB.json')

    def _load(self):
        from UserDB.UserDBmain import UserDB
        return UserDB()

    def test_loads_without_warning_and_keeps_values(self):
        with self.assertLogs(logger, level='INFO') as logs:
            db = self._load()
        bad = [r.getMessage() for r in logs.records if r.levelname in ('WARNING', 'ERROR', 'CRITICAL')]
        self.assertEqual([], bad)
        ent = db.get_entry('MD1ABC', add_new=False)
        self.assertEqual(('Max Müller', 'Ölde', 'JO40AB12', 'admin', 'auth-secret', 'a b c d e f g', 7),
                         (ent.Name, ent.QTH, ent.LOC, ent.rights, ent.auth_password, ent.sys_pw, ent.Connects))
        self.assertEqual(('192.0.2.17', 10093), tuple(ent.AXIP))
        self.assertTrue(db.get_entry('MD3BAD', add_new=False).blocked)
        self.assertEqual({'no_login': ['Q', 'H'], 'with_login': ['all']}, db.get_entry('MD2BBS', add_new=False).rights)
        self.assertEqual('Zeile1\nZeile2', db.get_entry('MD5LST', add_new=False).Info)
        self.assertTrue(os.path.exists('data/UserDB.json.v1.bak'))       # copy of the old file before migrating

    def test_public_fields_get_sources(self):
        db = self._load()
        self.assertIn('name', db.get_meta('MD1ABC'))

    def test_never_connected_last_conn_cleared(self):
        db = self._load()
        self.assertEqual('30.11.26 20:00:00', db.get_entry('MD1ABC', add_new=False).last_conn)   # connected 7x
        for call in ('MD2BBS', 'MD3BAD', 'MD4EMP', 'MD5LST', 'MD6ADM'):
            self.assertIsNone(db.get_entry(call, add_new=False).last_conn, call)

    def test_second_start_changes_nothing(self):
        db = self._load()
        db.save_data()
        with open('data/UserDB.json', 'rb') as f:
            first = json.load(f)
        db2 = self._load()
        db2.save_data()
        with open('data/UserDB.json', 'rb') as f:
            second = json.load(f)
        for data in (first, second):
            for ent in data.values():
                ent.pop('last_edit', None)
        self.assertEqual(first, second)
        with open(os.path.join(FIXTURE, 'UserDB.json'), encoding='utf-8') as f:
            old = json.load(f)
        from UserDB.UserDBmain import Client
        for call, ent in old.items():                     # no field of 2.127.11 lost (way back)
            if call != 'ALL':                             # the beacon entry ALL is built anew at every start
                # B19: a field left out holds the class default, the same as in 2.127.11 (its file has it)
                for name in set(ent) - {'last_edit'} - set(second[call]):
                    self.assertEqual(getattr(Client, name, None), ent[name], (call, name))


class MHUpgradeTest(unittest.TestCase):
    def test_old_mh_loads(self):
        from ax25.ax25_util import ax25MHList, ax25Statistics
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'mh.popt')
            _copy('mh_data.popt', path)
            with mock.patch.object(ax25MHList, 'CFG_mh_data_file', path), \
                    mock.patch.object(ax25MHList, 'USER_DB', mock.MagicMock()):
                mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
                mh._own_bases = (time.monotonic() + 3600, frozenset({'MD1OWN'}))
                calls = {(p, c) for p, pdb in mh._MH_db.items() for c in pdb}
                self.assertEqual({(0, 'MD1ABC-7'), (0, 'MD2BBS'), (0, 'MD7AXP'), (1, 'MD2BBS'), (2, 'MD4EMP')}, calls)
                self.assertEqual(('192.0.2.30', 10095), tuple(mh._MH_db[0]['MD7AXP'].axip_add))
                self.assertEqual(['MD9DIG'], mh._MH_db[0]['MD2BBS'].route)
                self.assertEqual(5, len(mh.get_sort_mh_entry('last', False)))
                mh.save_mh_data()
                self.assertEqual([], [n for n in os.listdir(tmp) if '.corrupt-' in n])


if __name__ == '__main__':
    unittest.main()
