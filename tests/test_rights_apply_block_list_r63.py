""" R63 (KOORDINATION>RECHTE-44, CONFIG>KOORDINATION-190): apply_block_list - the core function behind
rights.block_list_set, also for the config import. Same check, saved before it returns, the old list on a failed
save, exactly one audit entry; audit_calls=False names only origin, n_added and n_removed (no call). The command
uses the same function, unchanged (tests/test_rights_block_list_set_r62b.py stays as it was). """
import unittest
from unittest import mock

import UserDB.rights_ui_port as rup
from core.ui_port import COMMANDS
from core.ui_port.jobs import JobFailed
from test_rights_block_list_set_r62b import Base


class TestApply(Base):
    def apply(self, calls, store=None, **kw):
        kw.setdefault('origin', 'cfg_import')
        kw.setdefault('core', self.core)
        with mock.patch.object(rup, '_store_glb', side_effect=store or self.store_ok):
            return rup.apply_block_list(calls, **kw)

    def test_calls_audit(self):
        got = self.apply(['MD6BBB'], audit_calls=True)
        self.assertEqual(got, {'calls': ['MD6BBB'], 'added': ['MD6BBB'], 'removed': ['MD5AAA']})
        self.assertEqual(self.sec.audits, [(('rights', 'block_list_set'), {'added': ['MD6BBB'], 'removed': ['MD5AAA']})])

    def test_counts_only_audit(self):
        got = self.apply(['MD5AAA', 'MD6BBB', 'MD7CCC'], audit_calls=False)
        self.assertEqual(got['added'], ['MD6BBB', 'MD7CCC'])
        (args, kw), = self.sec.audits
        self.assertEqual((args, kw), (('rights', 'block_list_set'), {'origin': 'cfg_import', 'n_added': 2,
                                                                      'n_removed': 0}))
        self.assertNotIn('MD6BBB', repr(self.sec.audits))                       # counter-check: no call

    def test_default_names_calls(self):
        self.apply(['MD6BBB'])
        self.assertIn('added', self.sec.audits[0][1])

    def test_unchanged_nothing(self):
        self.assertEqual(self.apply(['md5aaa'], audit_calls=False), {'calls': ['MD5AAA'], 'added': [], 'removed': []})
        self.assertEqual((self.stored, self.sec.audits), ([], []))

    def test_same_check(self):
        for calls, reason in ((['MD6BBB', 'MD1OWN-3'], 'entry 2: an own call'), ([5], 'entry 1: not a text'),
                              (['X<B>Y'], 'entry 1: no valid call'), (['MD6BBB'] * (rup.BLOCK_LIST_MAX + 1), 'at most')):
            with self.subTest(reason=reason):
                with self.assertRaises(JobFailed) as cm:
                    self.apply(calls, audit_calls=False)
                self.assertIn(reason, str(cm.exception))
                self.assertNotIn('X<B>Y', str(cm.exception))
        self.assertEqual((self.stored, self.cfg.glb['block_list']), ([], ['MD5AAA']))
        with self.assertRaises(JobFailed):
            self.apply('MD6BBB')                                                # a text is no list

    def test_failed_save_old_list(self):
        def store(cfg, glb):
            cfg.set_global_rights(glb)
            raise PermissionError('read-only')    # not OSError: the throttle key of the R62b test stays fresh
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed):
            self.apply(['MD6BBB'], store=store, audit_calls=False)
        self.assertEqual((self.cfg.glb['block_list'], self.sec.audits), (['MD5AAA'], []))

    def test_origin_checked(self):
        for bad in ('', 'x' * 17, 'a b', None, 3):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.apply(['MD6BBB'], origin=bad)
        self.assertEqual(self.stored, [])

    def test_keyword_only(self):
        with self.assertRaises(TypeError):
            rup.apply_block_list(['MD6BBB'], 'cfg_import')       # noqa - origin must be named

    def test_without_core_uses_core_security(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            self.apply(['MD6BBB'], core=None, audit_calls=False)
        sec.audit.assert_called_once_with('rights', 'block_list_set', origin='cfg_import', n_added=1, n_removed=1)


class TestCommandUsesIt(Base):
    def test_command_goes_through_apply(self):
        with mock.patch.object(rup, 'apply_block_list', return_value={'calls': [], 'added': [], 'removed': []}) as ap:
            COMMANDS['rights.block_list_set'].fnc(self.core, calls=['MD6BBB'])
        ap.assert_called_once_with(['MD6BBB'], origin='gui', audit_calls=True, core=self.core)


if __name__ == '__main__':
    unittest.main()
