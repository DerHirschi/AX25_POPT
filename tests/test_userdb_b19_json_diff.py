""" B19 (audit N10/F3): UserDB.json holds per entry only the values that differ from the class default of
Client, plus UserDBmain.SNAPSHOT_KEEP. A save and a new load give every value back. The user DB file lives in
a temp directory (UserDBmain paths patched); nothing of data/ is read. Calls are invented (MD<n>xxx). """
import cli  # noqa: F401  (import order)
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from UserDB import UserDBmain
from UserDB.prp_secret import legacy_keys
from cfg.cfg_fnc import convert_obj_to_dict


def _call(i):
    return f'MD{i % 10}B{chr(65 + i // 10 % 26)}{chr(65 + i % 26)}'


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.json = os.path.join(self.tmp, 'UserDB.json')
        for name, value in (('CFG_user_db_json', self.json), ('CFG_user_db', os.path.join(self.tmp, 'UserDB.popt')),
                            ('CFG_user_db_json_bak', self.json + '.bak'),
                            ('CFG_prp_keep_json', self.json + '.prp_keep')):
            if hasattr(UserDBmain, name):
                p = mock.patch.object(UserDBmain, name, value)
                p.start()
                self.addCleanup(p.stop)
        p = mock.patch('core.security.get_security', side_effect=RuntimeError('no audit in this test'))
        p.start()
        self.addCleanup(p.stop)

    def start(self):
        udb = UserDBmain.UserDB()
        self.assertFalse(getattr(udb, '_save_blocked', False))
        return udb

    def raw(self):
        with open(self.json, encoding='utf-8') as inp:
            return json.load(inp)

    def fill(self, udb, n=3):
        for i in range(n):
            ent = udb.get_entry(_call(i), add_new=True)
            ent.Name = f'Name {i}'
            ent.Lat = 50.5 + i
            ent.Connects = i + 1
            ent.routes = [['MD9DIG']]
        return udb


def _defaults_of(kind):
    """ names of Client with a class default of type kind, outside SNAPSHOT_KEEP """
    return sorted(n for n in dir(UserDBmain.Client) if '__' not in n and n not in UserDBmain.SNAPSHOT_KEEP
                  and type(getattr(UserDBmain.Client, n)) is kind)


class TestDiffOnly(_Tmp):
    def test_defaults_left_out_changes_written(self):
        udb = self.fill(self.start())
        udb.save_data()
        saved = self.raw()[_call(1)]
        self.assertEqual(('Name 1', 51.5, 2, [['MD9DIG']]),
                         (saved['Name'], saved['Lat'], saved['Connects'], saved['routes']))
        self.assertNotIn('QTH', saved)                  # '' = the class default
        self.assertNotIn('Email', saved)

    def test_keep_fields_always_written(self):
        udb = self.fill(self.start())
        udb.save_data()
        saved = self.raw()[_call(0)]
        for name in ('meta', 'prp_pw_sha256', 'call_str', 'last_conn', 'last_edit', 'blocked', 'telnet_access',
                     'gui_role', 'mail_access', 'web_state', 'udb_private', 'prp_auto_login', 'sys_pw_autologin'):
            self.assertIn(name, saved, name)            # a fixed list: a shorter SNAPSHOT_KEEP is red

    def test_reload_gives_every_value_back(self):
        self.fill(self.start()).save_data()
        udb = self.start()              # the load stamps meta of new entries: compare a loaded DB
        before = {k: json.dumps(convert_obj_to_dict(e), sort_keys=True, default=str) for k, e in udb.db.items()
                  if k != 'ALL'}
        udb.save_data()
        again = self.start()
        after = {k: json.dumps(convert_obj_to_dict(e), sort_keys=True, default=str) for k, e in again.db.items()
                 if k != 'ALL'}
        self.assertEqual(before, after)

    def test_no_v1_repair_and_no_legacy_after_reload(self):
        """ the load reads the presence of 'meta' (v1 file) and prp_pw_sha256 (before N169) """
        udb = self.fill(self.start())
        udb.save_data()
        self.assertEqual(set(), legacy_keys(self.raw()))
        with mock.patch.object(UserDBmain.UserDB, '_repair_never_connected') as repair:
            self.start()
        repair.assert_not_called()

    def test_secret_written_when_set_left_out_when_none(self):
        udb = self.fill(self.start(), 1)
        ent = udb.get_entry(_call(0), add_new=False)
        ent.auth_password = 'MD-Test-Pw-b19'
        udb.save_data()
        self.assertEqual('MD-Test-Pw-b19', self.raw()[_call(0)]['auth_password'])
        ent.auth_password = None
        udb.save_data()
        self.assertNotIn('auth_password', self.raw()[_call(0)])          # revoked: nothing of it on disk
        self.assertIsNone(self.start().get_entry(_call(0), add_new=False).auth_password)

    def test_type_counts(self):
        """ 0 is not False, 1.0 is not 1: a value of another type than the default is written """
        bools = _defaults_of(bool)
        self.assertTrue(bools)
        udb = self.fill(self.start(), 1)
        ent = udb.get_entry(_call(0), add_new=False)
        setattr(ent, bools[0], 0 if getattr(UserDBmain.Client, bools[0]) is False else 1)
        udb.save_data()
        self.assertIn(bools[0], self.raw()[_call(0)])

    def test_list_default_own_copy_after_load(self):
        udb = self.start()
        for i in range(2):
            udb.get_entry(_call(i), add_new=True).Name = 'x'
        udb.save_data()
        self.assertNotIn('CText', [n for n in self.raw()[_call(0)] if self.raw()[_call(0)][n] == []])
        again = self.start()
        lists = _defaults_of(list)
        if lists:
            one, two = again.get_entry(_call(0), add_new=False), again.get_entry(_call(1), add_new=False)
            getattr(one, lists[0]).append('MD1XXX')
            self.assertEqual([], getattr(two, lists[0]))
            self.assertEqual([], getattr(UserDBmain.Client, lists[0]))

    def test_file_much_smaller(self):
        udb = self.fill(self.start(), 300)
        udb.save_data()
        small = os.path.getsize(self.json)
        full = len(json.dumps({k: convert_obj_to_dict(e) for k, e in udb.db.items()}, default=str))
        self.assertLess(small, full * 0.5, (small, full))
        print(f'[B19] 300 entries: {full} -> {small} bytes')

    def test_old_full_file_still_loads(self):
        """ a file of before B19 (every field) loads as before """
        udb = self.fill(self.start())
        full = {k: convert_obj_to_dict(e) for k, e in udb.db.items() if k != 'ALL'}
        with open(self.json, 'w', encoding='utf-8') as out:
            json.dump(full, out, default=str)
        again = self.start()
        self.assertEqual('Name 2', again.get_entry(_call(2), add_new=False).Name)


class TestSnapshotRule(unittest.TestCase):
    def test_is_class_default(self):
        f = UserDBmain._is_class_default
        self.assertTrue(f(UserDBmain.Client, 'QTH', ''))
        self.assertFalse(f(UserDBmain.Client, 'QTH', 'Ort'))
        self.assertFalse(f(UserDBmain.Client, 'not_a_class_name', ''))
        bools = _defaults_of(bool)
        self.assertFalse(f(UserDBmain.Client, bools[0], int(getattr(UserDBmain.Client, bools[0]))))


if __name__ == '__main__':
    unittest.main()
