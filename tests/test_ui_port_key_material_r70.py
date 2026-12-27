"""R70 KEY_MATERIAL (SECURITY>CORE-68 KANN 1, CORE-69 conditions 1-4): key material is '***' for a network client
with and without secret_read, also under a key no SECRET_KEY names. Counter check: without KEY_MATERIAL in
redact_result test_always_masked fails (pair_key / sync_key went out plain)."""
import unittest

from core.ui_port import leaks

MATERIAL = ('pair_key', 'sync_key', 'udbsync_key', 'salt', 'pw_salt', 'priv_key', 'private_key', 'prp_pw_sha256',
            'sha256', 'pw_hash', 'password_hash', 'pass_hash')
HARMLESS = ('blhash', 'msg_hash', 'cache_key', 'key', 'default_salty_name', 'hash_algo_name', 'keyboard', 'sha')


class TestKeyMaterial(unittest.TestCase):
    def test_pattern(self):
        for k in MATERIAL:
            with self.subTest(k=k):
                self.assertTrue(leaks.KEY_MATERIAL.search(k), k)
        for k in HARMLESS:
            with self.subTest(k=k):
                self.assertFalse(leaks.KEY_MATERIAL.search(k), k)

    def test_a_part_of_never_read(self):
        """ condition 1: what is always masked is never readable with reveal either """
        for k in MATERIAL:
            with self.subTest(k=k):
                self.assertTrue(leaks.NEVER_READ.search(k), k)

    def test_always_masked(self):
        value = {'a': {k: 'abc123' for k in MATERIAL}, 'l': [{'pair_key': 'x'}]}
        for fnc in (leaks.redact_result, leaks.redact, lambda v: leaks.reveal(v)[0]):
            out = fnc(value)
            with self.subTest(fnc=fnc):
                self.assertEqual(set(out['a'].values()), {leaks.REDACTED})
                self.assertEqual(out['l'][0]['pair_key'], leaks.REDACTED)

    def test_harmless_pass(self):
        """ condition 2 """
        value = {k: 'abc123' for k in HARMLESS}
        self.assertEqual(leaks.redact_result(value), value)
        self.assertEqual(leaks.reveal(value)[0], value)

    def test_bool_none_stay(self):
        """ condition 4: set or not is allowed """
        value = {'pair_key': True, 'sync_key': None, 'salt': False}
        self.assertEqual(leaks.redact_result(value), value)
        self.assertEqual(leaks.reveal(value)[0], value)
        self.assertEqual(leaks.redact(value), value)

    def test_reveal_names_no_path_for_key_material(self):
        out, paths = leaks.reveal({'pair_key': 'x', 'password': 'y'})
        self.assertEqual(out, {'pair_key': leaks.REDACTED, 'password': 'y'})
        self.assertEqual(paths, ['password'])


if __name__ == '__main__':
    unittest.main()
