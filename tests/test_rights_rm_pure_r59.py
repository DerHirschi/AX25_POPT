""" R59 (KOORDINATION>RECHTE-39): UserDB.rights_manager holds no state at import.

- the module never reads a name bare that is only reachable through its __getattr__ (a bare name does not reach
  the module __getattr__: NameError at run time) - AST check, with a counter-case;
- the old names stay: POPT_CFG, is_remote_locked, remote_lock_refused, CLI_DEF_CMD_*, RIGHTS_LEVELS;
- mock.patch('UserDB.rights_manager.POPT_CFG') still reaches the checks, and after the patch the real config.
The import proof itself: tests/test_import_allowed_pure.py (UserDB.rights_manager in IMPORT_PURE).
"""
import ast
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from UserDB import rights_manager as rm

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
LATE_NAMES = frozenset(rm._LATE) | {'RIGHTS_LEVELS'}


def bare_late_reads(src: str, names=LATE_NAMES) -> list:
    """ (line, name) of every read of a late name that is not bound in the same function (import, assignment,
    argument); strings and attributes (x.POPT_CFG) do not count """
    tree = ast.parse(src)
    out = []

    def bound_in(func) -> set:
        got = {a.arg for a in ast.walk(func.args) if isinstance(a, ast.arg)}
        for node in ast.walk(func):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                got |= {(a.asname or a.name).split('.')[0] for a in node.names}
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                got.add(node.id)
        return got

    def visit(node, bound):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                visit(child, bound | bound_in(child))
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load) and child.id in names \
                    and child.id not in bound:
                out.append((child.lineno, child.id))
            else:
                visit(child, bound)
    visit(tree, set())
    return out


class TestNoBareLateName(unittest.TestCase):
    def test_module_reads_no_late_name_bare(self):
        with open(os.path.join(ROOT, 'UserDB', 'rights_manager.py'), encoding='utf-8') as f:
            self.assertEqual(bare_late_reads(f.read()), [])

    def test_counter_case(self):
        src = ("def a():\n    return POPT_CFG.prp_cfg\n"
               "def b():\n    from cli.cli_const import CLI_DEF_CMD_BASIC\n    return CLI_DEF_CMD_BASIC\n"
               "def c(x):\n    return x.POPT_CFG, 'RIGHTS_LEVELS'\n"
               "X = RIGHTS_LEVELS\n")
        self.assertEqual(bare_late_reads(src), [(2, 'POPT_CFG'), (8, 'RIGHTS_LEVELS')])


class TestOldNames(unittest.TestCase):
    def test_names_reachable(self):
        from cfg.popt_config import POPT_CFG
        from cli import cli_const
        from core.security import remote_lock
        self.assertIs(rm.POPT_CFG, POPT_CFG)
        self.assertIs(rm.is_remote_locked, remote_lock.is_remote_locked)
        self.assertIs(rm.remote_lock_refused, remote_lock.refused)
        for name in ('SYSOP', 'NODE', 'BOX', 'MCAST', 'CONV', 'BASIC'):
            self.assertIs(getattr(rm, 'CLI_DEF_CMD_' + name), getattr(cli_const, 'CLI_DEF_CMD_' + name))
        self.assertIn('basic', rm.RIGHTS_LEVELS)
        self.assertNotIn(rm.TELNET_GUEST_LEVEL, rm.RIGHTS_LEVELS)
        self.assertIs(rm.RIGHTS_LEVELS, rm.RIGHTS_LEVELS)       # computed once
        from UserDB.rights_manager import POPT_CFG as again    # from-import goes through __getattr__ too
        self.assertIs(again, POPT_CFG)
        with self.assertRaises(AttributeError):
            rm.NO_SUCH_NAME     # noqa: B018

    def test_patch_reaches_checks_and_goes_away(self):
        from cfg.popt_config import POPT_CFG
        db = SimpleNamespace(get_entry=lambda *_a, **_k: None)
        with patch('UserDB.rights_manager.POPT_CFG') as cfg:
            cfg.global_rights = {'block_list': ['MD1ABC'], 'remote_access_allowed': True}
            self.assertTrue(rm.is_blocked('MD1ABC', user_db=db))
            self.assertIs(rm._cfg(), cfg)
        self.assertNotIn('POPT_CFG', vars(rm))
        self.assertIs(rm._cfg(), POPT_CFG)
        with patch('UserDB.rights_manager.is_remote_locked', return_value=None):
            self.assertTrue(rm.remote_control_locked())         # None = not known: locked
        with patch('UserDB.rights_manager.is_remote_locked', return_value=False):
            self.assertFalse(rm.remote_control_locked())

    def test_default_db_follows_userdbmain(self):
        from UserDB import UserDBmain
        sentinel, made = object(), object()
        with patch('UserDB.UserDBmain.USER_DB', sentinel):
            self.assertIs(rm._default_db(), sentinel)           # a patch wins
        with patch.object(UserDBmain, 'get_user_db', return_value=made):
            self.assertNotIn('USER_DB', vars(UserDBmain))
            self.assertIs(rm._default_db(), made)               # else the DB made at its first use


class TestRemoteLockFailClosed(unittest.TestCase):
    """ R59 SOLL SECURITY-295: the late import of the remote lock fails -> locked; a failing report never
    stops the refusal; refuse first, then report """
    def setUp(self):
        from tests.test_rights_hunt_r42 import LEVELS, _FakeDB, _entry
        p = patch('UserDB.rights_manager.POPT_CFG')
        self.cfg = p.start()
        self.addCleanup(p.stop)
        self.cfg.right_level_tab = {k: dict(v) for k, v in LEVELS.items()}
        self.cfg.global_rights = {'default_level': 'basic', 'remote_access_allowed': True, 'block_list': []}
        prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda _c: True), connection=None)
        self.rm = rm.PRPRightsManager(SimpleNamespace(userDB=_FakeDB({'MD2XYZ': _entry(rights='admin')})), prp_root)

    def _broken_import(self):
        def boom():
            raise ImportError('no module core.security')
        return patch.dict(rm._LATE, {'is_remote_locked': boom})

    def test_import_error_counts_as_locked(self):
        with self._broken_import(), patch.object(rm, 'log_throttled') as log:
            self.assertTrue(rm.remote_control_locked())
        self.assertIn('ImportError', log.call_args[0][3])
        self.assertNotIn('core.security', log.call_args[0][3])       # only the type name

    def test_checks_do_not_raise_and_refuse(self):
        with patch('UserDB.rights_manager.is_remote_locked', return_value=False):
            unlocked = self.rm.get_allowed_cli_commands('MD2XYZ', 'NODE', True)
            self.assertTrue(self.rm.is_function_allowed('MD2XYZ', 'prp_admin'))
        with self._broken_import(), patch.object(self.rm, '_send_denied_response'), \
                patch('UserDB.rights_manager.remote_lock_refused'):
            self.assertFalse(self.rm.is_function_allowed('MD2XYZ', 'prp_admin'))
            locked = self.rm.get_allowed_cli_commands('MD2XYZ', 'NODE', True)
        with patch('UserDB.rights_manager.is_remote_locked', return_value=True):
            self.assertEqual(locked, self.rm.get_allowed_cli_commands('MD2XYZ', 'NODE', True))
        self.assertLess(len(locked), len(unlocked))         # the login did not count

    def test_failing_report_keeps_the_refusal(self):
        order = []
        with patch('UserDB.rights_manager.is_remote_locked', return_value=True), \
                patch.object(self.rm, '_send_denied_response', side_effect=lambda *_a: order.append('refused')), \
                patch('UserDB.rights_manager.remote_lock_refused',
                      side_effect=lambda *_a: (order.append('report'), 1 / 0)):
            self.assertFalse(self.rm.is_function_allowed('MD2XYZ', 'prp_admin'))
        self.assertEqual(order, ['refused', 'report'])


if __name__ == '__main__':
    unittest.main()
