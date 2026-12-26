""" R68 (KOORDINATION, audit of the settings pages L3): rights.level_rename and rights.level_clear write one
security audit entry each (level_renamed / level_cleared) with the changed calls and who ran them (CORE-61
pattern: core.ui_port.actor, 'system' without one). Calls are invented (MD<n>xxx). """
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

import UserDB.rights_ui_port as rui
from core.ui_port.commands import CommandRefused, dispatch
from test_rights_ui_port import FakeUdb, TestRightsUiPort, make_core
from test_ui_port_s2_facade import cid


def _actor_module_present() -> bool:
    try:
        import core.ui_port.actor  # noqa: F401
    except ImportError:
        return False
    return True


class _Base(TestRightsUiPort):
    """ the job harness of test_rights_ui_port with an audit recorder on the core """
    def setUp(self):
        super().setUp()
        self.audit = mock.Mock()
        self.core.get_security = lambda: SimpleNamespace(audit=self.audit)

    def entries(self, action):
        return [c for c in self.audit.call_args_list if c.args == ('rights', action)]


class TestLevelAudit(_Base):
    def test_rename_audited_once(self):
        self.assertTrue(self.run_job('rights.level_rename', old='basic', new='user')['ok'])
        got = self.entries('level_renamed')
        self.assertEqual(len(got), 1)
        kw = got[0].kwargs
        self.assertEqual((kw['old'], kw['new'], kw['calls'], kw['n_calls']),
                         ('basic', 'user', ['MD1AAA', 'MD4DDD'], 2))
        self.assertEqual(self.audit.call_count, 1)

    def test_clear_audited_once(self):
        self.assertTrue(self.run_job('rights.level_clear', level='op')['ok'])
        got = self.entries('level_cleared')
        self.assertEqual(len(got), 1)
        kw = got[0].kwargs
        self.assertEqual((kw['level'], kw['calls'], kw['n_calls']), ('op', ['MD2BBB'], 1))

    def test_level_without_entries_still_audited(self):
        """ the command ran (the level table changes through cfg.set): the entry says no call changed """
        self.assertTrue(self.run_job('rights.level_clear', level='nobody')['ok'])
        kw = self.entries('level_cleared')[0].kwargs
        self.assertEqual((kw['calls'], kw['n_calls']), ([], 0))

    def test_by_local_gui(self):
        """ the local GUI: 'local' with the core's actor module (R68), 'system' where it is not there yet """
        self.assertTrue(self.run_job('rights.level_rename', old='basic', new='user')['ok'])
        by = self.entries('level_renamed')[0].kwargs['by']
        self.assertEqual(by, 'local' if _actor_module_present() else 'system')
        self.assertNotEqual(by, 'gui')

    def test_calls_cut(self):
        many = {f'MD{n % 10}X{n:03d}': SimpleNamespace(rights='big', blocked=False)
                for n in range(rui.AUDIT_CALLS_MAX + 7)}
        self.udb.db.update(many)
        self.assertTrue(self.run_job('rights.level_clear', level='big')['ok'])
        kw = self.entries('level_cleared')[0].kwargs
        self.assertEqual(len(kw['calls']), rui.AUDIT_CALLS_MAX)
        self.assertEqual(kw['n_calls'], rui.AUDIT_CALLS_MAX + 7)

    def test_audit_error_does_not_undo(self):
        self.audit.side_effect = RuntimeError('archive gone')
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertTrue(self.run_job('rights.level_clear', level='op')['ok'])
        self.assertIsNone(self.udb.db['MD2BBB'].rights)
        self.assertEqual(self.udb.saved, 1)
        self.assertTrue(any('audit failed' in line for line in logs.output))

    def test_refused_and_bad_name_not_audited(self):
        with self.assertRaises(CommandRefused):
            dispatch(self.core, 'local', 'operator', 'rights.level_clear', {'level': 'op'},
                     client=cid(self.core, 'local', 'operator'))
        self.assertFalse(self.run_job('rights.level_clear', level='a\nb')['ok'])
        self.assertFalse(self.run_job('rights.level_rename', old='basic', new='')['ok'])
        self.assertEqual(self.audit.call_count, 0)
        self.assertEqual(self.udb.db['MD2BBB'].rights, 'op')


class TestActorText(unittest.TestCase):
    """ _actor(): the text of core.ui_port.actor.current(), 'system' for '' and without the module """
    def _with_actor(self, value):
        fake = types.ModuleType('core.ui_port.actor')
        fake.current = (lambda: value) if not isinstance(value, Exception) else (lambda: (_ for _ in ()).throw(value))
        return mock.patch.dict(sys.modules, {'core.ui_port.actor': fake})

    def test_call_role(self):
        with self._with_actor('MD1ABC (admin)'):
            self.assertEqual(rui._actor(), 'MD1ABC (admin)')

    def test_console(self):
        with self._with_actor('console'):
            self.assertEqual(rui._actor(), 'console')

    def test_empty_is_system(self):
        with self._with_actor(''):
            self.assertEqual(rui._actor(), 'system')

    def test_error_is_system(self):
        with self._with_actor(RuntimeError('x')):
            self.assertEqual(rui._actor(), 'system')

    def test_no_module_is_system(self):
        with mock.patch.dict(sys.modules, {'core.ui_port.actor': None}):     # None: import raises ImportError
            self.assertEqual(rui._actor(), 'system')

    def test_audit_carries_actor(self):
        audit = mock.Mock()
        core = make_core(FakeUdb())
        core.get_security = lambda: SimpleNamespace(audit=audit)
        try:
            with self._with_actor('MD1ABC (admin)'):
                rui._audit_level(core, 'level_cleared', ['MD2BBB'], level='op')
        finally:
            core.ui_jobs.stop(2.0)
        audit.assert_called_once_with('rights', 'level_cleared', by='MD1ABC (admin)', n_calls=1,
                                      calls=['MD2BBB'], level='op')


# the inherited tests of TestRightsUiPort run in their own module already
for _name in [n for n in vars(TestRightsUiPort) if n.startswith('test_')]:
    setattr(_Base, _name, None)
del TestRightsUiPort

if __name__ == '__main__':
    unittest.main()
