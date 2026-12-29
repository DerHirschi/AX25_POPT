"""
R80 (KOORDINATION>PLAN-HEADLESS-38): the optional Meshtastic add-on (requirements-meshtastic.txt) in install_popt.sh
and update_popt.sh - asked for full/core only, kept as POPT_MESHTASTIC=1 in .popt_install (fixed value, never
sourced), taken along by the update (also detected in an old venv), never the branch meshtastic-dev.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, 'doc', 'Scripts')
INSTALL = os.path.join(SCRIPTS, 'install_popt.sh')
UPDATE = os.path.join(SCRIPTS, 'update_popt.sh')


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


class TestStatic(unittest.TestCase):
    def test_requirements_file(self):
        lines = [x.strip() for x in _read(os.path.join(ROOT, 'requirements-meshtastic.txt')).splitlines()]
        pkgs = [x for x in lines if x and not x.startswith('#')]
        self.assertEqual(len(pkgs), 1)
        self.assertTrue(pkgs[0].startswith('meshtastic'))
        for name in ('requirements.txt', 'requirements-core.txt', 'requirements-gui.txt'):
            active = [x for x in _read(os.path.join(ROOT, name)).splitlines() if x.strip() and not x.startswith('#')]
            self.assertFalse(any(x.startswith('meshtastic') for x in active), name)

    def test_no_meshtastic_dev_branch(self):
        for name in ('install_popt.sh', 'install_popt_de.sh', 'update_popt.sh'):
            self.assertNotIn('meshtastic-dev', _read(os.path.join(SCRIPTS, name)), name)

    def test_update_parser_fixed_value(self):
        src = _read(UPDATE)
        self.assertIn('POPT_MESHTASTIC=1) mesh=1 ;;', src)
        self.assertNotIn('source .popt_install', src)
        self.assertNotIn('. ./.popt_install', src)

    def test_update_detects_old_venv_before_rebuild(self):
        src = _read(UPDATE)
        probe = src.index("venv/bin/python -I -c 'import meshtastic'")
        self.assertLess(probe, src.index('rm -rf venv\n'))
        self.assertIn('-r requirements-meshtastic.txt', src)
        self.assertIn('+ Meshtastic', src)
        self.assertIn('requirements-meshtastic.txt fehlt', src)     # missing file: hint, no stop


@unittest.skipIf(sys.platform.startswith('win') or not shutil.which('bash'), 'bash script')
class TestInstallDryRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj = os.path.join(self.tmp, 'AX25_PoPT')
        os.makedirs(os.path.join(self.proj, 'doc', 'Scripts'))
        for name in ('PoPT.py', 'requirements.txt', 'requirements-core.txt', 'requirements-gui.txt',
                     'requirements-meshtastic.txt'):
            open(os.path.join(self.proj, name), 'w').close()
        self.marker = os.path.join(self.tmp, 'MARKER')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, **env):
        e = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': self.tmp, 'LANG': 'C.UTF-8',
             'POPT_BRANCH': 'master', 'POPT_SERVICE': 'N'}
        e.update(env)
        cmd = ['bash', INSTALL, '--dry-run']
        if shutil.which('setsid'):
            cmd = ['setsid', '-w'] + cmd
        res = subprocess.run(cmd, cwd=self.proj, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=60)
        return res.returncode, res.stdout.decode('utf-8', 'replace')

    def test_full_and_core_with_addon(self):
        for variant in ('full', 'core'):
            rc, out = self._run(POPT_VARIANT=variant, POPT_MESHTASTIC='1')
            self.assertEqual(rc, 0, out)
            self.assertIn('pip install -r requirements-meshtastic.txt', out)
            self.assertIn('+ Meshtastic', out)

    def test_default_no(self):
        rc, out = self._run(POPT_VARIANT='full')
        self.assertEqual(rc, 0, out)
        self.assertNotIn('requirements-meshtastic.txt', out)

    def test_gui_never(self):
        rc, out = self._run(POPT_VARIANT='gui', POPT_MESHTASTIC='1')
        self.assertEqual(rc, 0, out)
        self.assertNotIn('requirements-meshtastic.txt', out)

    def test_service_a(self):
        rc, out = self._run(POPT_VARIANT='core', POPT_MESHTASTIC='1', POPT_SERVICE='A')
        self.assertEqual(rc, 0, out)
        self.assertIn('/opt/popt/app/requirements-meshtastic.txt', out)

    def test_bad_value_refused(self):
        rc, out = self._run(POPT_VARIANT='core', POPT_MESHTASTIC='$(touch ' + self.marker + ')')
        self.assertEqual(rc, 2, out)
        self.assertFalse(os.path.exists(self.marker))

    def test_saved_value_from_file(self):
        with open(os.path.join(self.proj, '.popt_install'), 'w') as f:
            f.write('POPT_VARIANT=core\nPOPT_MESHTASTIC=1\n')
        rc, out = self._run()
        self.assertEqual(rc, 0, out)
        self.assertIn('pip install -r requirements-meshtastic.txt', out)
        with open(os.path.join(self.proj, '.popt_install'), 'w') as f:
            f.write('POPT_VARIANT=core\nPOPT_MESHTASTIC=$(touch ' + self.marker + ')\n')
        rc, out = self._run()
        self.assertEqual(rc, 0, out)
        self.assertNotIn('requirements-meshtastic.txt', out)
        self.assertFalse(os.path.exists(self.marker))


if __name__ == '__main__':
    unittest.main()
