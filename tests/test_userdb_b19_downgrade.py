""" B19 downgrade (KOORDINATION): a UserDB.json written now (only values off the class default) and loaded by
the load code of 2.127.99 (frozen copy tests/old_userdb/v2_127_99) gives the same value for every field of that
version as the load of today. Temp directory, invented calls (MD<n>xxx). """
import cli  # noqa: F401  (import order)
import importlib.util
import json
import os

from tests.test_userdb_b19_json_diff import _Tmp, _call

_FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'old_userdb', 'v2_127_99', 'loader_2127_99.py')


def _old():
    spec = importlib.util.spec_from_file_location('loader_2127_99', _FIX)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestDowngrade(_Tmp):
    def _saved(self):
        udb = self.fill(self.start(), 5)
        ent = udb.get_entry(_call(1), add_new=True)
        ent.QTH = 'Musterstadt'
        ent.blocked = True
        ent.telnet_access = 'off'
        ent.auth_password = 'MD-Test-Pw-b19d'
        ent.prp_handshake_always = False
        udb.get_entry(_call(2), add_new=False).Connects = 0
        udb.save_data()
        return self.start()                 # today's load of the new file

    def test_old_load_same_values(self):
        now = self._saved()
        old = _old()
        with open(self.json, encoding='utf-8') as inp:
            loaded = old.load_2127_99(json.load(inp))
        names = [n for n in dir(old.Client) if '__' not in n and not callable(getattr(old.Client, n))]
        self.assertGreater(len(names), 60)
        for key, ent in now.db.items():
            if key == 'ALL':
                continue
            self.assertIn(key, loaded)
            for name in names:
                got, want = getattr(loaded[key], name), getattr(ent, name)
                if isinstance(want, tuple):     # JSON gives a list for a tuple, in either version
                    want = list(want)
                if isinstance(got, tuple):
                    got = list(got)
                self.assertEqual(want, got, (key, name))
        self.assertTrue(loaded[_call(1)].blocked)
        self.assertEqual('off', loaded[_call(1)].telnet_access)
        self.assertIs(False, loaded[_call(1)].prp_handshake_always)

    def test_old_defaults_same_as_now(self):
        """ the frozen 2.127.99 defaults equal today's for every field the new file may leave out """
        from UserDB.UserDBmain import Client, SNAPSHOT_KEEP
        old = _old()
        for name in dir(old.Client):
            if '__' in name or callable(getattr(old.Client, name)) or name in SNAPSHOT_KEEP:
                continue
            self.assertEqual(getattr(old.Client, name), getattr(Client, name, None), name)

    def test_old_lists_own_copy(self):
        self._saved()
        old = _old()
        with open(self.json, encoding='utf-8') as inp:
            loaded = old.load_2127_99(json.load(inp))
        one, two = loaded[_call(0)], loaded[_call(3)]
        one.NODE.append('MD1XXX')
        self.assertEqual([], two.NODE)


if __name__ == '__main__':
    import unittest
    unittest.main()
