"""
R73, SECURITY>KOORDINATION-581 (KANN): wizard.setup_check asks other queries with _peer_query, which runs their
function directly - past their role and local_only check. Only a fixed list may be asked: udbsync.partners,
prp.ui_keys, rights.function_right; any other name, and any name of CORE_ONLY / REMOTE_SYSTEM, is refused
without running it.
"""
import ast
import inspect
import unittest
from unittest import mock

from core.ui_port import queries
from core.wizard import wizard_ui_port as w

ALLOWED = {'udbsync.partners', 'prp.ui_keys', 'rights.function_right'}


def _fake(name):
    return mock.Mock(fnc=mock.Mock(return_value=f'answer of {name}'))


class TestPeerQueries(unittest.TestCase):
    def test_the_list_is_exactly_these(self):
        self.assertEqual(set(w.PEER_QUERIES), ALLOWED)
        self.assertIsInstance(w.PEER_QUERIES, frozenset)

    def test_allowed_run(self):
        fakes = {n: _fake(n) for n in ALLOWED}
        with mock.patch.dict(queries.QUERIES, fakes):
            for name in sorted(ALLOWED):
                self.assertEqual(w._peer_query('core', name, call='MD1ABC'), f'answer of {name}')
                fakes[name].fnc.assert_called_once_with('core', call='MD1ABC')

    def test_others_refused_without_running(self):
        from core.ui_port.net_admin import CORE_ONLY, REMOTE_SYSTEM
        names = {'prp.shell_state', 'prp.gpio_client', 'pipe.cfgs', 'ft.paths', 'ext.dw_conf', 'wizard.port_cfgs',
                 'wizard.setup_check', 'cfg.get', 'no.such.query', ''}
        names |= set(sorted(CORE_ONLY)[:5]) | set(sorted(REMOTE_SYSTEM)[:5])
        fakes = {n: _fake(n) for n in names}
        with mock.patch.dict(queries.QUERIES, fakes):
            for name in sorted(names):
                self.assertIsNone(w._peer_query('core', name), name)
                fakes[name].fnc.assert_not_called()

    def test_core_only_wins_over_the_list(self):
        """ counter-check: a listed name that becomes core only (or remote system) is refused """
        fake = _fake('prp.ui_keys')
        with mock.patch.dict(queries.QUERIES, {'prp.ui_keys': fake}):
            with mock.patch('core.ui_port.net_admin.CORE_ONLY', frozenset({'prp.ui_keys'})):
                self.assertIsNone(w._peer_query('core', 'prp.ui_keys'))
            with mock.patch('core.ui_port.net_admin.REMOTE_SYSTEM', frozenset({'prp.ui_keys'})):
                self.assertIsNone(w._peer_query('core', 'prp.ui_keys'))
            fake.fnc.assert_not_called()
            self.assertEqual(w._peer_query('core', 'prp.ui_keys'), 'answer of prp.ui_keys')

    def test_none_listed_is_core_only_today(self):
        from core.ui_port.net_admin import CORE_ONLY, REMOTE_SYSTEM
        self.assertEqual(ALLOWED & (set(CORE_ONLY) | set(REMOTE_SYSTEM)), set())

    def test_decision_error_refuses(self):
        with mock.patch.dict('sys.modules', {'core.ui_port.net_admin': None}):
            self.assertTrue(w._peer_refused('prp.ui_keys'))

    def test_setup_check_asks_only_listed_names(self):
        """ every literal name the module passes to _peer_query is on the list """
        tree = ast.parse(inspect.getsource(w))
        asked = {n.args[1].value for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and getattr(n.func, 'id', '') == '_peer_query'
                 and len(n.args) > 1 and isinstance(n.args[1], ast.Constant)}
        self.assertTrue(asked)
        self.assertLessEqual(asked, ALLOWED)

    def test_listed_queries_are_registered(self):
        import UserDB.rights_ui_port  # noqa: F401
        import UserDB.userdb_sync_ui_port  # noqa: F401
        try:
            import prp.prp_ui_port_keys  # noqa: F401
        except ImportError:
            pass
        missing = [n for n in sorted(ALLOWED) if n not in queries.QUERIES]
        self.assertEqual(missing, [])


if __name__ == '__main__':
    unittest.main()
