""" R62b (KOORDINATION>RECHTE-43): level_edit_error and the protected levels live in the pure UserDB.rights_values,
so the rights level editor checks a rename/delete without importing UserDB.rights_manager (the core).

- the old names in UserDB.rights_manager are the same objects (identity);
- rights_values passes the purity probe; counter-case: rights_manager does not;
- the rules are unchanged.
"""
import os
import unittest

from UserDB import rights_manager as rm
from UserDB import rights_values as rv
from test_import_allowed_pure import violations

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
NAMES = ('TELNET_GUEST_LEVEL', 'PROTECTED_LEVELS', '_PROTECTED_ERROR', 'level_edit_error')


class TestOldNames(unittest.TestCase):
    def test_same_objects(self):
        for name in NAMES:
            with self.subTest(name=name):
                self.assertIs(getattr(rm, name), getattr(rv, name))


class TestPure(unittest.TestCase):
    def test_rights_values_pure(self):
        self.assertEqual(violations('UserDB.rights_values'), [])

    def test_counter_case_rights_manager_not_pure(self):
        self.assertNotEqual(violations('UserDB.rights_manager', pure=set()), [])


class TestRules(unittest.TestCase):
    def test_rules(self):
        f = rv.level_edit_error
        self.assertEqual(f('guest', 'basic', False), 'error_level_guest_protected')
        self.assertEqual(f('minimal', 'basic', True), 'error_level_minimal_protected')
        self.assertEqual(f('telnet_guest', 'basic', False), 'error_level_telnet_guest_protected')
        self.assertEqual(f('basic', 'basic', True), 'error_delete_standard_level')
        self.assertEqual(f('basic', 'basic', False), '')
        self.assertEqual(f('admin', 'basic', True), '')


if __name__ == '__main__':
    unittest.main()
