"""
N43 f (first step): rights_manager.set_prp_password() for GUI and console tools (DEV-Plan-Headless).
Rules in prp/prp_password.py, at least 8 characters (the PRP login can be attacked offline, O16).
Storage still in 'auth_password'; the hashed storage follows after the design decision.
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from UserDB.rights_manager import PRPRightsManager
from prp.prp_password import check_prp_password, PRP_PW_MIN_LEN


class _UserDB:
    def __init__(self):
        self.entries = {}
        self.saved = 0

    def get_entry(self, call_str, add_new=False):
        if call_str not in self.entries and add_new:
            self.entries[call_str] = SimpleNamespace(auth_password=None)
        return self.entries.get(call_str)

    def save_data(self):
        self.saved += 1


def _manager():
    db = _UserDB()
    return PRPRightsManager(SimpleNamespace(userDB=db)), db


class TestRules(unittest.TestCase):
    def test_min_length_10(self):
        """ C6 (user 29.12.): 10 characters, was 8 """
        self.assertEqual(PRP_PW_MIN_LEN, 10)
        self.assertIn('10', check_prp_password('a' * 9))
        self.assertEqual(check_prp_password('a' * 10), '')

    def test_refused(self):
        for pw in ('', None, 'a' * 129, 'abcdefg\x01h', ' abcdefgh', 'abcdefgh '):
            self.assertNotEqual(check_prp_password(pw), '', repr(pw))


class TestSetPrpPassword(unittest.TestCase):
    def test_stores_for_base_call(self):
        rights, db = _manager()
        self.assertEqual(rights.set_prp_password('MD2ABC-7', 'geheim12345'), '')
        # N169: only the hash H in prp_pw_sha256; the SYS field is not touched
        self.assertEqual(db.entries['MD2ABC'].prp_pw_sha256, __import__('hashlib').sha256(b'geheim12345').hexdigest())
        self.assertFalse(getattr(db.entries['MD2ABC'], 'auth_password', None))
        self.assertEqual(db.saved, 1)

    def test_rule_violation_stores_nothing(self):
        rights, db = _manager()
        self.assertIn('10', rights.set_prp_password('MD2ABC', 'kurz'))
        self.assertEqual(db.entries, {})
        self.assertEqual(db.saved, 0)

    def test_clear(self):
        rights, db = _manager()
        rights.set_prp_password('MD2ABC', 'geheim12345')
        rights.clear_prp_password('MD2ABC-1')
        self.assertIsNone(db.entries['MD2ABC'].auth_password)
        rights.clear_prp_password('MD9XXX')             # unknown call: nothing happens
        self.assertEqual(db.saved, 2)


if __name__ == '__main__':
    unittest.main()
