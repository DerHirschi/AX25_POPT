"""R69 guard (SECURITY>WEB-45 KANN 1): a new command, query or snapshot whose answer may be a secret without a key
the redact finds must not slip past secret_result (SECURITY>KOORDINATION-421, fern_gui.md 8).

Every module that registers (a line starting with @command( / @query( / @snapshot( outside tests/) is imported.
Then every command with a result, every query and every snapshot whose name matches SUSPECT needs secret_result -
or an entry in NOT_SECRET with the reason why its answer is no secret. An entry of NOT_SECRET that no longer
exists, or that carries secret_result, fails too (the list stays true).
Counter check: without secret_result on udbsync.key_new, or with a new result command 'x.token_get', it fails.
"""
import importlib
import os
import re
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port.commands import COMMANDS, command
from core.ui_port.queries import QUERIES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTERS = re.compile(r'^@(command|query|snapshot)\(', re.M)
# a name that may answer a secret (SECURITY>WEB-45): key, code, pw, passw, secret, token, console
SUSPECT = re.compile(r'(key|code|pw|passw|secret|token|console)')

# name -> why the answer is no secret (read in the handler; a change of the handler needs a look here)
NOT_SECRET = {
    'bbs.mailsrv_set_pw': "'' or a text key, never the password (SECURITY>WEB-45)",
    'prp.ui_key_set': '{own, peer}: the pair, never the key',
    'prp.ui_key_remove': '{own, peer} or {removed, reason}',
    'prp.ui_keys': '{usable, pairs, more}: the pairs with a key, never a key',
    'prp.shell_key_set': '{own, peer}: the pair, never the key (PRIO 104 K1b)',
    'prp.shell_key_remove': '{removed, reason}',
    'prp.cache_keys': 'the keys of the admin client\'s cache (tuples of names), no key material',
    'userdb.bbs_pw_set': '{call: bool}: whether a BBS password is stored',
    'userdb.ftp_code_state': '{call, set, ready}: whether an FTP code secret is stored, never the secret '
                             '(R80, SECURITY>KOORDINATION-781 1)',
    'userdb.sys_password_set': "{warning}: '' or the fixed C6 text (prp_password.sys_password_warning) - never the "
                               'password or its length (R82, SECURITY>KOORDINATION-236)',
}


def _registering_modules():
    mods = []
    for top, dirs, files in os.walk(ROOT):
        rel = os.path.relpath(top, ROOT)
        dirs[:] = sorted(d for d in dirs if d not in ('tests', 'data', '__pycache__') and not d.startswith('.'))
        for name in sorted(files):
            if not name.endswith('.py'):
                continue
            path = os.path.join(top, name)
            with open(path, encoding='utf-8', errors='replace') as f:
                if not REGISTERS.search(f.read()):
                    continue
            mod = os.path.join(rel, name[:-3]) if rel != '.' else name[:-3]
            mods.append(mod.replace(os.sep, '.'))
    return mods


def _suspects():
    """ name -> registry entry of every suspect name (commands only with a result) """
    out = {}
    for name, cmd in COMMANDS.items():
        if cmd.result and SUSPECT.search(name):
            out[name] = cmd
    for name, q in QUERIES.items():       # snapshots are in QUERIES too
        if SUSPECT.search(name):
            out[name] = q
    return out


class TestSecretGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = _registering_modules()
        cls.failed = []
        for mod in cls.modules:
            try:
                importlib.import_module(mod)
            except Exception as ex:      # noqa: BLE001  reported by the test
                cls.failed.append((mod, repr(ex)))

    def test_all_registering_modules_load(self):
        self.assertGreater(len(self.modules), 30)
        self.assertEqual(self.failed, [])
        self.assertIn('udbsync.key_new', COMMANDS)

    def test_suspect_names_marked_or_explained(self):
        missing = sorted(n for n, entry in _suspects().items() if not entry.secret_result and n not in NOT_SECRET)
        self.assertEqual(missing, [], 'mark these secret_result (refused for the network until secret_read) or '
                                      'add them to NOT_SECRET with the reason - with DEV-Security')

    def test_not_secret_list_true(self):
        registry = dict(QUERIES, **{n: c for n, c in COMMANDS.items() if c.result})
        for name, why in NOT_SECRET.items():
            with self.subTest(name=name):
                self.assertIn(name, registry, f'{name}: gone - remove it from NOT_SECRET')
                self.assertFalse(registry[name].secret_result, f'{name}: marked - remove it from NOT_SECRET')
                self.assertTrue(why)

    def test_a_new_suspect_fails(self):
        """ the counter check in the test itself: a new result command with a suspect name is caught """
        with mock.patch.dict(COMMANDS):
            command('test_guard.token_get', role='admin', local_only=True, result=True)(lambda core: 'x')
            self.assertIn('test_guard.token_get', [n for n, e in _suspects().items()
                                                   if not e.secret_result and n not in NOT_SECRET])
            command('test_guard.token_ok', role='admin', local_only=True, result=True, secret_result=True)(
                lambda core: 'x')
            self.assertNotIn('test_guard.token_ok', [n for n, e in _suspects().items()
                                                     if not e.secret_result and n not in NOT_SECRET])


if __name__ == '__main__':
    unittest.main()
