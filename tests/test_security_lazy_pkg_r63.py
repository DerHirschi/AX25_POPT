""" R63 (KOORDINATION>SECURITY, Fern-GUI S2 step A): the package core.security loads no runtime at import.

- importing core.security (or a pure submodule) loads neither api nor engine nor admin - counter-check: the first
  get_security() loads api;
- the old names stay: NullSecurity, SecurityAPI, _NULL as the same objects of api;
- before install get_security() is the NullSecurity (the same object every time), after install the API, after
  uninstall the NullSecurity again (fail closed as before);
- the core start installs the security system at the same point and in the same order as before.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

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


class TestOldInstanceAttribute(unittest.TestCase):
    """ KOORDINATION>SECURITY-149: tests (test_routing_l4_allowlist) patch core.security._instance """

    def test_patch_object_instance(self):
        from unittest import mock
        import core.security as security
        self.assertIs(security._instance, security.get_security())
        marker = mock.Mock()
        with mock.patch.object(security, '_instance', marker):
            self.assertIs(security.get_security(), marker)
            security.report_conn(mock.Mock(axip_add=('192.0.2.1', 10093), via_calls=[], port_id=1,
                                           to_call_str='MD1XYZ'), 'axip', 'login_fail')
        marker.report.assert_called_once()
        self.assertNotIn('_instance', vars(security))          # the patch's end takes it away again
        self.assertIsNot(security.get_security(), marker)


class TestCreateSecurityReal(unittest.TestCase):
    """ the core start's path (popt_core: create_security + install) with a real Main_CFG - the R63 revert:
        create_security named SecurityAPI, which the lazy package no longer had """

    def test_create_install_uninstall(self):
        from cfg_tmpdir import TmpDataDirMixin

        class Case(TmpDataDirMixin, unittest.TestCase):
            def runTest(self):
                from cfg.popt_config import Main_CFG
                import core.security as security
                from core.security.api import SecurityAPI
                cfg = Main_CFG()
                cfg.request_save = lambda *a, **k: None
                cfg.save_MAIN_CFG_to_file = lambda *a, **k: None
                os.makedirs('data/security', exist_ok=True)
                api = security.create_security(cfg, 'data/security', user_db=None, port_ids=lambda: [])
                self.assertIsInstance(api, SecurityAPI)
                security.install(api)
                try:
                    self.assertIs(security.get_security(), api)
                    self.assertIs(security._instance, api)
                finally:
                    security.uninstall()
                self.assertIsInstance(security.get_security(), security.NullSecurity)

        result = unittest.TestResult()
        Case().run(result)
        self.assertEqual((result.errors, result.failures), ([], []))


CORE_START = r"""
import json, os, sys, time
sys.path.insert(0, os.getcwd())
from cfg.cfg_fnc import init_dir_struct
init_dir_struct()
from core.popt_core import PoPTCore
core = PoPTCore(gui_app=False)
out = {}
try:
    end = time.monotonic() + 30
    while time.monotonic() < end and not core.is_running:
        time.sleep(0.1)
    import core.security as security
    from core.security.api import SecurityAPI
    sec = security.get_security()
    out = {'running': bool(core.is_running), 'api': isinstance(sec, SecurityAPI),
           'same': sec is getattr(core, '_security', None), 'attr': security._instance is sec,
           'active': bool(sec.is_active())}
finally:
    core.close_popt()
print('RESULT ' + json.dumps(out))
"""


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux only (symlinked installation)')
class TestRealCoreStart(unittest.TestCase):
    """ KOORDINATION>SECURITY-149: PoPTCore(gui_app=False) really starts (own process, fresh data/) and
        get_security() is the core's SecurityAPI - the revert of R63 A broke exactly this """

    def test_core_start_installs_the_api(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory(prefix='popt-sec-r63-start-') as tmp:
            for name in os.listdir(ROOT):
                if name in ('data',) or name.startswith('.'):
                    continue
                os.symlink(os.path.join(ROOT, name), os.path.join(tmp, name))
            os.makedirs(os.path.join(tmp, 'data'))
            env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
            env.pop('DISPLAY', None)
            res = subprocess.run([sys.executable, '-c', CORE_START], cwd=tmp, env=env, capture_output=True,
                                 text=True, timeout=180)
            line = [ln for ln in res.stdout.splitlines() if ln.startswith('RESULT ')]
            self.assertTrue(line, f'rc={res.returncode}: {res.stderr[-3000:]}')
            self.assertEqual(json.loads(line[-1][7:]),
                             {'running': True, 'api': True, 'same': True, 'attr': True, 'active': True})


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
