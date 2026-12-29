"""H3 (Lücken-Audit R42 Teil 4, CORE>USERDB-8, SECURITY>KOORDINATION-119 C): rights_manager.set_rights_level -
one setter for the rights level of a call (GUI rights tab, console --set-level of DEV-Core). Only known levels,
only the level (no single rights, no TYP), exactly this call, saved, logged and audited. Only local callers.
Calls invented (MD<n>xxx)."""
import os
import re
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB import rights_manager as rm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# who may call the setter: the user DB window (rights tab) and the local console tools (never over a link)
# core/wizard/access_wizard.py: the local access wizard (SECURITY>USERDB-22); core.wizard is local only, see
# WizardOnlyLocalTest
ALLOWED_CALLERS = ('UserDB/rights_manager.py', 'core/console_access.py', 'core/wizard/access_wizard.py')
ALLOWED_DIRS = ('gui/UserDB/',)


class _Sec:
    def __init__(self):
        self.lines = []

    def audit(self, *args, **kw):
        self.lines.append((args, kw))


class SetLevelTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.sec = _Sec()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def test_levels_constant(self):
        self.assertIn('admin', rm.RIGHTS_LEVELS)
        self.assertIn('basic', rm.RIGHTS_LEVELS)
        self.assertNotIn(rm.TELNET_GUEST_LEVEL, rm.RIGHTS_LEVELS)
        self.assertNotIn(rm.TELNET_GUEST_LEVEL, rm.known_rights_levels())

    def test_sets_only_the_level_saves_and_audits(self):
        ent = self.db.get_entry('MD1ABC', add_new=True)
        ent.TYP, ent.rights = 'NODE', {'no_login': ['quit'], 'with_login': []}
        with mock.patch.object(self.db, 'save_data') as save:
            self.assertEqual('', rm.set_rights_level('md1abc', 'admin', self.db, by='console'))
        save.assert_called_once_with()      # from an own table ('custom', no rank): counts as lowered, at once
        self.assertEqual(('admin', 'NODE'), (ent.rights, ent.TYP))
        (args, kw), = self.sec.lines
        self.assertEqual(('rights', 'level_set'), args)
        self.assertEqual(dict(call='MD1ABC', by='console', level='admin', old='custom'), kw)

    def test_exact_call_new_ssid_entry(self):
        base = self.db.get_entry('MD1ABC', add_new=True)
        self.assertEqual('', rm.set_rights_level('MD1ABC-7', 'basic', self.db))
        self.assertEqual('basic', self.db.get_entry('MD1ABC-7', add_new=False, with_ssid=True).rights)
        self.assertIn(getattr(base, 'rights', None), (None, '', {}))      # base call unchanged

    def test_refused(self):
        self.db.get_entry('MD1ABC', add_new=True)
        for level in ('', 'root', rm.TELNET_GUEST_LEVEL, 'custom', None):
            self.assertEqual('rights_err_level', rm.set_rights_level('MD1ABC', level, self.db), level)
        for call in ('', 'NOT A CALL', None):
            self.assertEqual('rights_err_call', rm.set_rights_level(call, 'basic', self.db), call)
        with mock.patch.object(self.db, '_is_held', return_value=True):
            self.assertEqual('rights_err_call', rm.set_rights_level('MD5NEW', 'basic', self.db))
        self.assertEqual([], self.sec.lines)

    def test_own_level_of_the_sysop_and_audit_error(self):
        with mock.patch.object(type(rm.POPT_CFG), 'right_level_tab', new_callable=mock.PropertyMock,
                               return_value={'basic': {}, 'friends': {}}):
            self.assertEqual('', rm.set_rights_level('MD2XYZ', 'friends', self.db))
            self.assertEqual('rights_err_level', rm.set_rights_level('MD2XYZ', 'admin', self.db))
        with mock.patch('core.security.get_security', side_effect=RuntimeError('x')):
            self.assertEqual('', rm.set_rights_level('MD2XYZ', 'basic', self.db))
        self.assertEqual('basic', self.db.get_entry('MD2XYZ', add_new=False).rights)


class GuiAccessByTest(TmpDataDirMixin, unittest.TestCase):
    def test_console_caller_is_named_in_the_audit(self):
        """ CORE>USERDB-7/8 rule 6: the console tool audits by='console', the window stays 'local' """
        from UserDB.UserDBmain import UserDB
        db, sec = UserDB(), _Sec()
        with mock.patch('core.security.get_security', return_value=sec), mock.patch.object(db, 'save_data_soon'):
            self.assertEqual('', rm.set_gui_access('MD1ABC', 'viewer', user_db=db, by='console'))
            self.assertEqual('', rm.set_gui_access('MD1ABC', 'viewer', user_db=db))
        self.assertEqual(['console', 'local'], [kw['by'] for _a, kw in sec.lines])


class OnlyLocalCallersTest(unittest.TestCase):
    def test_callers(self):
        found = []
        for top in ('ax25', 'bbs', 'cfg', 'cli', 'core', 'fnc', 'gui', 'prp', 'UserDB', 'web', 'automation',
                    'sql_db', 'aprs', 'PoPT.py'):
            path = os.path.join(ROOT, top)
            files = [path] if os.path.isfile(path) else [
                os.path.join(d, f) for d, _s, fs in os.walk(path) for f in fs if f.endswith('.py')]
            for name in files:
                with open(name, encoding='utf-8', errors='replace') as f:
                    if re.search(r'\bset_rights_level\b', f.read()):
                        found.append(os.path.relpath(name, ROOT).replace(os.sep, '/'))
        bad = [f for f in found if f not in ALLOWED_CALLERS and not f.startswith(ALLOWED_DIRS)]
        self.assertEqual([], bad)


class WizardOnlyLocalTest(unittest.TestCase):
    """ SECURITY>USERDB-22: core.wizard (access_wizard sets rights levels) is imported only by the local GUI,
        PoPT.py and core.wizard itself - never from remote paths. The console wizard (H21) is added here when it
        comes. """
    ALLOWED = ('gui/', 'core/wizard/', 'PoPT.py')

    # SECURITY>CORE-173 (4): net_admin decides wizard.apply from the net with the dry run of wizard_ui_port
    # (never access_wizard: dry_run_areas refuses it) - that one import line and nothing else of core.wizard
    NET_ADMIN = 'core/ui_port/net_admin.py'
    NET_ADMIN_LINE = r'^\s*from\s+core\.wizard\.wizard_ui_port\s+import\s+dry_run_areas\s*$'

    @staticmethod
    def _only_checks(rel, text, pat):
        """ Console tools (started by PoPT.py only) may use the pure address check
            core.wizard.checks; access_wizard and everything else stays off limits. """
        if rel == WizardOnlyLocalTest.NET_ADMIN:
            lines = [m.group(0) for m in re.finditer(r'^.*(core\.wizard|core\s+import[^#\n]*\bwizard\b).*$', text,
                                                     re.M) if not m.group(0).lstrip().startswith('#')]
            return bool(lines) and all(re.match(WizardOnlyLocalTest.NET_ADMIN_LINE, line) for line in lines)
        if not (rel.startswith('core/console_') and rel.endswith('.py')):
            return False
        lines = [m.group(0) for m in re.finditer(r'^.*(core\.wizard|core\s+import[^#\n]*\bwizard\b).*$', text, re.M)]
        return bool(lines) and all(re.match(r'^\s*from\s+core\.wizard\.checks\s+import\s', l) for l in lines)

    def test_importers(self):
        pat = re.compile(r'^\s*(from\s+core\.wizard\b|from\s+core\s+import\s+[^#\n]*\bwizard\b|'
                         r'import\s+core\.wizard\b)', re.M)
        found = []
        for d, subdirs, fs in os.walk(ROOT):
            rel_d = os.path.relpath(d, ROOT).replace(os.sep, '/')
            subdirs[:] = [s for s in subdirs if not s.startswith('.') and s not in ('tests', 'data', 'venv', '.venv')]
            for f in fs:
                if not f.endswith('.py'):
                    continue
                rel = (f if rel_d == '.' else rel_d + '/' + f)
                with open(os.path.join(d, f), encoding='utf-8', errors='replace') as fh:
                    text = fh.read()
                if self._only_checks(rel, text, pat):
                    continue
                if pat.search(text):
                    found.append(rel)
        bad = [f for f in found if not f.startswith(self.ALLOWED)]
        self.assertEqual([], bad)
        remote = [f for f in found if f.startswith(('cli/', 'web/', 'prp/', 'mqtt/'))]
        self.assertEqual([], remote)


if __name__ == '__main__':
    unittest.main()
