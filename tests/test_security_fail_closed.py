"""
AP-10 (DEV-Cleanup, login and lock paths): an error in the security core never turns into 'allowed' or
'no wait' without a trace, and never loses intact data.
S1 core/security/calls.py CallBlockList.state, S2 core/security/store.py read_json/write_json_atomic.
(P1/A2 engine.login_wait: tests/test_security_login_guard.py)
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from core.security import store
from core.security.calls import CallBlockList


class TestCallStateBrokenData(unittest.TestCase):
    def test_s1_broken_port_table_is_logged_and_not_blocked(self):
        cbl = CallBlockList(lambda: {3: ['not', 'a', 'dict']}, lambda data: None)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertEqual(cbl.state(3, 'MD2ABC'), 0)
        self.assertIn('call block list unreadable', '\n'.join(logs.output))

    def test_s1_good_data_unchanged(self):
        cbl = CallBlockList(lambda: {3: {'MD2ABC': 2}}, lambda data: None)
        self.assertEqual(cbl.state(3, 'MD2ABC-7'), 2)
        self.assertEqual(cbl.state(4, 'MD2ABC'), 0)


class TestStoreReadErrors(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'bans.json')
        self._unreadable = set(store._UNREADABLE)

    def tearDown(self):
        store._UNREADABLE.clear()
        store._UNREADABLE.update(self._unreadable)
        if os.path.exists(self.path):
            os.chmod(self.path, 0o600)
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_s2_broken_json_goes_to_bad(self):
        with open(self.path, 'w', encoding='utf-8') as file:
            file.write('{broken')
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(store.read_json(self.path, {}), {})
        self.assertTrue(os.path.exists(self.path + '.bad'))
        store.write_json_atomic(self.path, {'ok': 1})                   # a new file may be written
        self.assertEqual(store.read_json(self.path, {}), {'ok': 1})

    def test_s2_unreadable_file_stays_and_is_not_overwritten(self):
        store.write_json_atomic(self.path, {'203.0.113.5': {'until': 1}})
        with mock.patch('builtins.open', side_effect=PermissionError(13, 'Permission denied')):
            with self.assertLogs('PoPT', level='ERROR') as logs:
                self.assertEqual(store.read_json(self.path, {}), {})
        self.assertIn('not overwritten', '\n'.join(logs.output))
        self.assertFalse(os.path.exists(self.path + '.bad'))
        with self.assertRaises(OSError):
            store.write_json_atomic(self.path, {})                       # the next save must not wipe it
        st = store.SecurityStore(self.dir)
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(st.save_bans({}))
        with open(self.path, encoding='utf-8') as file:
            self.assertEqual(json.load(file), {'203.0.113.5': {'until': 1}})


if __name__ == '__main__':
    unittest.main()
