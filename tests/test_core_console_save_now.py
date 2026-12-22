"""
SECURITY>CORE-19 (MUSS 2): with DEV-UserDB's save_data_soon (63d61f66) the rights_manager setters save in the
background, within 1 s. console_access checked FileWatch right after the setter: 'not written', rc 2 and no
audit line, while the change still landed at the end of the process. Now the console saves the user DB itself
(save_data, synchronously) before the check.
These tests turn the background save into a no-op (as if its thread had not written yet) and end the process
with os._exit (no atexit flush): the change must be on disk when the console tool returns, with the audit line.
Valid before and after 63d61f66 (before, the setter saves at once anyway). Example values only (MD<n>xxx).
"""
import tempfile
import types
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_access as ca
from tests.test_core_console_access import BLOCKER, _run

PW = 'ein-langes-web-pw'

IN_PROCESS = BLOCKER + r'''
import json, os, sys
import PoPT                                        # data folders as at a start
from UserDB import rights_manager
if hasattr(rights_manager, 'save_soon'):
    rights_manager.save_soon = lambda user_db: None     # the background save never comes
from UserDB.UserDBmain import USER_DB
if hasattr(USER_DB, 'save_data_soon'):
    USER_DB.save_data_soon = lambda: None
from core import console_access as ca
from cfg.constant import CFG_user_db_json
what = sys.argv[1]
if what == 'level':
    rc = ca.run_set_level('MD2XYZ', 'admin', out=print)
else:
    err = ca.set_password('MD3WEB', 'web', sys.argv[2], role='admin')
    print('ERR', repr(err))
    rc = 2 if err else 0
with open(CFG_user_db_json, encoding='utf-8') as f:
    raw = f.read()
print('DISK', 'MD2XYZ' in raw and '"admin"' in raw.split('MD2XYZ', 1)[1][:4000], 'MD3WEB' in raw)
sys.stdout.flush()
os._exit(rc)                                       # no atexit: only what the tool wrote itself counts
'''


class TestSaveNow(unittest.TestCase):
    def test_level_on_disk_when_the_tool_returns(self):
        from UserDB import rights_manager
        if not hasattr(rights_manager, 'set_rights_level'):
            self.skipTest('before DEV-UserDB 2fcb6e75')
        with tempfile.TemporaryDirectory() as tmp:
            res = _run(IN_PROCESS, tmp, ['level'])
            text = res.stdout + res.stderr
            self.assertEqual(res.returncode, 0, text)
            self.assertIn('Rights level of MD2XYZ: admin', res.stdout)
            self.assertIn('DISK True', res.stdout, text)
            self.assertNotIn('not written', text)

    def test_web_access_on_disk_when_the_tool_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = _run(IN_PROCESS, tmp, ['web', PW])
            text = res.stdout + res.stderr
            self.assertIn("ERR ''", res.stdout, text)
            self.assertIn('DISK', res.stdout)
            self.assertTrue(res.stdout.split('DISK', 1)[1].strip().endswith('True'), text)
            self.assertEqual(res.returncode, 0, text)


class TestOrder(unittest.TestCase):
    """ save_data runs after the setter and before the FileWatch check; the audit follows """
    def test_set_level_saves_before_the_check(self):
        order = []
        db = types.SimpleNamespace(_save_blocked=False, db={}, save_data=lambda: order.append('save'))

        def setter(call, level, user_db=None, by=''):
            order.append('setter')
            return ''

        class Watch:
            def __init__(self, _paths):
                pass

            def not_written(self):
                order.append('check')
                return False
        from UserDB import rights_manager
        with mock.patch.object(rights_manager, 'set_rights_level', setter, create=True), \
                mock.patch.object(rights_manager, 'known_rights_levels', lambda: ('admin',), create=True), \
                mock.patch.object(ca, 'FileWatch', Watch), \
                mock.patch.object(ca, 'check_writable', lambda _p: ''), \
                mock.patch.object(ca, '_audit', lambda *a, **kw: order.append('audit') or True):
            self.assertEqual(ca.set_level('MD2XYZ', 'admin', user_db=db), '')
        self.assertEqual(order, ['setter', 'save', 'check', 'audit'])

    def test_stand_in_without_save_data(self):
        ca._save_now(types.SimpleNamespace())          # nothing to call, no error
        ca._save_now(None)


if __name__ == '__main__':
    unittest.main()
