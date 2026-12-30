""" USERDB-139 / CORE>USERDB-19: the User-DB field ansi (auto / yes / no; default auto = the core decides by the
SID flag A or the software). Saved only off the default, loaded again, read by the 2.127.99 load code without
harm, set over the facade only with the three values, never sent to partners (LOCAL_ONLY). Temp directory,
invented calls (MD<n>xxx). """
import cli  # noqa: F401  (import order)
import json
import unittest

from tests.test_userdb_b19_downgrade import _old
from tests.test_userdb_b19_json_diff import _Tmp, _call


class TestStore(_Tmp):
    def test_default_auto_not_written_yes_no_kept(self):
        udb = self.fill(self.start(), 3)
        udb.get_entry(_call(1), add_new=False).ansi = 'yes'
        udb.get_entry(_call(2), add_new=False).ansi = 'no'
        udb.save_data()
        with open(self.json, encoding='utf-8') as inp:
            raw = json.load(inp)
        self.assertNotIn('ansi', raw[_call(0)])
        self.assertEqual(('yes', 'no'), (raw[_call(1)]['ansi'], raw[_call(2)]['ansi']))
        again = self.start()
        self.assertEqual(['auto', 'yes', 'no'], [again.db[_call(i)].ansi for i in range(3)])

    def test_old_version_loads_it(self):
        udb = self.fill(self.start(), 2)
        udb.get_entry(_call(1), add_new=False).ansi = 'yes'
        udb.save_data()
        with open(self.json, encoding='utf-8') as inp:
            loaded = _old().load_2127_99(json.load(inp))
        self.assertIn(_call(1), loaded)
        self.assertEqual(udb.db[_call(1)].QTH, loaded[_call(1)].QTH)


class TestRules(unittest.TestCase):
    def test_local_only_and_default(self):
        from UserDB.UserDBmain import Client, LOCAL_ONLY_FIELDS
        self.assertIn('ansi', LOCAL_ONLY_FIELDS)
        self.assertEqual('auto', Client.ansi)

    def test_facade_values(self):
        from UserDB import userdb_ui_port as up
        from UserDB.userdb_fields import ENTRY_FIELDS, SET_FIELDS
        self.assertIn('ansi', ENTRY_FIELDS)
        self.assertIn('ansi', SET_FIELDS)
        check = up._checked_fields
        for mode in ('auto', 'yes', 'no'):
            self.assertEqual(mode, check({'ansi': mode})['ansi'])
        for bad in ('YES', 'ja', '', 'maybe'):
            with self.assertRaises(ValueError, msg=bad):
                check({'ansi': bad})


if __name__ == '__main__':
    unittest.main()
