""" R63 (KOORDINATION>SECURITY, Fern-GUI S2 step A): the package core.security loads no runtime at import.

- importing core.security (or a pure submodule) loads neither api nor engine nor admin - counter-check: the first
  get_security() loads api;
- the old names stay: NullSecurity, SecurityAPI, _NULL as the same objects of api;
- before install get_security() is the NullSecurity (the same object every time), after install the API, after
  uninstall the NullSecurity again (fail closed as before);
- the core start installs the security system at the same point and in the same order as before.
"""
import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RUNTIME = ('core.security.api', 'core.security.engine', 'core.security.admin')


def loaded_after(code: str) -> list:
    probe = (f"import sys\n{code}\n"
             f"print(sorted(m for m in sys.modules if m in {RUNTIME!r}))")
    out = subprocess.run([sys.executable, '-c', probe], cwd=ROOT, capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr[-2000:])
    return eval(out.stdout.strip().splitlines()[-1])        # noqa: S307 - our own print of a list


class TestNoRuntimeAtImport(unittest.TestCase):
    def test_package_and_submodules(self):
        for module in ('core.security', 'core.security.rules', 'core.security.lines', 'core.security.stats',
                       'core.security.cli_view', 'core.security.port_allow', 'core.security.config',
                       'core.security.calls', 'core.security.own_calls', 'core.security.incoming'):
            self.assertEqual(loaded_after(f'import {module}'), [], module)

    def test_counter_check_first_use_loads_api(self):
        self.assertIn('core.security.api',
                      loaded_after('import core.security\ncore.security.get_security()'))


class TestOldNamesAndNull(unittest.TestCase):
    def setUp(self):
        import core.security as security
        self.security = security
        self._before = dict(security._HOLD)
        self.addCleanup(self._restore)

    def _restore(self):
        self.security._HOLD.clear()
        self.security._HOLD.update(self._before)

    def test_names_same_objects(self):
        from core.security import api
        import core.security as security
        self.assertIs(security.NullSecurity, api.NullSecurity)
        self.assertIs(security.SecurityAPI, api.SecurityAPI)
        from core.security import NullSecurity, SecurityAPI     # from-import goes through __getattr__ too
        self.assertIs(NullSecurity, api.NullSecurity)
        self.assertIs(SecurityAPI, api.SecurityAPI)
        self.assertIsInstance(security._NULL, api.NullSecurity)
        self.assertIs(security._NULL, security._NULL)
        with self.assertRaises(AttributeError):
            security.NO_SUCH_NAME     # noqa: B018

    def test_null_before_install_and_after_uninstall(self):
        from core.security import api
        sec = self.security
        sec.uninstall()
        null = sec.get_security()
        self.assertIsInstance(null, api.NullSecurity)
        self.assertIs(sec.get_security(), null)                 # one object
        self.assertIs(null, sec._NULL)
        marker = object()
        sec.install(marker)
        self.assertIs(sec.get_security(), marker)
        sec.install(None)                                       # None: the NullSecurity again
        self.assertIs(sec.get_security(), null)
        sec.install(marker)
        sec.uninstall()
        self.assertIs(sec.get_security(), null)


class TestCoreStartOrder(unittest.TestCase):
    def test_same_point_and_order(self):
        """ core/popt_core.py: create, install, sessions, start, remote lock - after the multicast/converse objects
            and before notify and the external programs (and so before the ports) """
        with open(os.path.join(ROOT, 'core', 'popt_core.py'), encoding='utf-8') as f:
            src = f.read()
        marks = ['self._local_conv_obj    = LocalConverse(self)',
                 "self._security = create_security(POPT_CFG, CFG_data_path + 'security', user_db=USER_DB)",
                 'install_security(self._security)',
                 'self._security.own_calls.register_sessions(',
                 'self._security.start()',
                 'load_remote_lock()',
                 'self._notify = create_notify(',
                 'self._ext_process = create_ext_process(']
        pos = [src.find(m) for m in marks]
        self.assertNotIn(-1, pos, dict(zip(marks, pos)))
        self.assertEqual(pos, sorted(pos))
        self.assertEqual(src.count('install_security('), 1)


if __name__ == '__main__':
    unittest.main()
