"""
PRIO 166 (B3/B4): install_popt.sh - dry run of every variant and service way changes nothing, .popt_install is
never run as code (SECURITY>PLAN-HEADLESS-24 MUSS 3), only fixed values are taken, the German copy differs in
INST_LANG only, the units have the read-only layout.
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


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


@unittest.skipIf(sys.platform.startswith('win') or not shutil.which('bash'), 'bash script')
class TestDryRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj = os.path.join(self.tmp, 'AX25_PoPT')
        os.makedirs(os.path.join(self.proj, 'doc', 'Scripts'))
        for name in ('PoPT.py', 'requirements.txt', 'requirements-core.txt', 'requirements-gui.txt'):
            open(os.path.join(self.proj, name), 'w').close()
        self.marker = os.path.join(self.tmp, 'MARKER')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, **env):
        e = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': self.tmp, 'LANG': 'C.UTF-8'}
        e.update(env)
        cmd = ['bash', INSTALL, '--dry-run']
        if shutil.which('setsid'):
            cmd = ['setsid', '-w'] + cmd         # no controlling terminal: no question can be asked
        before = sorted(os.listdir(self.proj))
        res = subprocess.run(cmd, cwd=self.proj, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=60)
        out = res.stdout.decode('utf-8', 'replace')
        self.assertEqual(sorted(os.listdir(self.proj)), before, out)     # the dry run wrote nothing
        return res.returncode, out

    def test_variants(self):
        for variant, req in (('full', 'requirements.txt'), ('core', 'requirements-core.txt'),
                             ('gui', 'requirements-gui.txt')):
            rc, out = self._run(POPT_VARIANT=variant, POPT_BRANCH='master', POPT_SERVICE='N')
            self.assertEqual(rc, 0, out)
            self.assertIn(f'pip install -r {req}', out)
            if variant == 'core':
                self.assertNotIn('python3-tk', out)
            else:
                self.assertIn('python3-tk', out)

    def test_service_ways(self):
        rc, out = self._run(POPT_VARIANT='core', POPT_BRANCH='ai-dev', POPT_SERVICE='A')
        self.assertEqual(rc, 0, out)
        self.assertIn('/usr/sbin/nologin', out)
        self.assertIn('requirements-core.txt', out)
        self.assertIn('[dry-run] sudo', out)
        self.assertNotIn('sudoers', out)
        # SECURITY>PLAN-HEADLESS-25: the installing user must be able to enter /opt/popt (o+x)
        self.assertIn('install -d -o root -g root -m 0755 /opt/popt', out)
        self.assertIn('-g popt -m 0750 /opt/popt/app', out)
        self.assertIn('-o popt -g popt -m 0700 /opt/popt/run', out)
        rc, out = self._run(POPT_VARIANT='core', POPT_BRANCH='master', POPT_SERVICE='B')
        self.assertEqual(rc, 0, out)
        self.assertIn('systemctl --user', out)

    def test_bad_values_refused(self):
        for env in ({'POPT_VARIANT': 'full;touch ' + self.marker}, {'POPT_BRANCH': '$(touch ' + self.marker + ')'},
                    {'POPT_VARIANT': 'core', 'POPT_SERVICE': 'X'}):
            env.setdefault('POPT_BRANCH', 'master')
            rc, out = self._run(**env)
            self.assertEqual(rc, 2, out)
        self.assertFalse(os.path.exists(self.marker))

    def test_install_file_never_sourced(self):
        with open(os.path.join(self.proj, '.popt_install'), 'w') as f:
            f.write(f'POPT_VARIANT=$(touch {self.marker})\nx;touch {self.marker}\n'
                    f'`touch {self.marker}`\nPOPT_BRANCH=ai-dev\nPOPT_VARIANT=core\n')
        rc, out = self._run(POPT_SERVICE='N')
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(self.marker))
        self.assertIn('.popt_install', out)                     # the ignored lines are reported
        self.assertIn('core, ai-dev', out)                      # only the two good values taken
        self.assertIn('requirements-core.txt', out)

    def test_hint_relative_paths_on_copy(self):
        script = _read(INSTALL)
        copy = script.index('cp -R --no-preserve')
        self.assertIn('direwolf.conf', script[copy:copy + 1200])
        self.assertIn('ft_downloads', script[copy:copy + 1600])

    def test_no_sudo_without_terminal(self):
        script = _read(INSTALL)
        self.assertIn('POPT_SUDO', script)
        self.assertNotIn('sudo -S', script)
        self.assertNotIn('source .popt_install', script)
        self.assertNotIn('eval ', script)


class TestFiles(unittest.TestCase):
    def test_de_copy(self):
        en = _read(INSTALL)
        de = _read(os.path.join(SCRIPTS, 'install_popt_de.sh'))
        self.assertEqual(de, en.replace('\nINST_LANG=en\n', '\nINST_LANG=de\n'))

    def test_system_unit_read_only_code(self):
        unit = _read(os.path.join(SCRIPTS, 'popt.service'))
        self.assertIn('\nReadWritePaths=/opt/popt/run\n', unit)
        self.assertIn('\nWorkingDirectory=/opt/popt/run\n', unit)
        self.assertIn('\nEnvironment=PYTHONDONTWRITEBYTECODE=1\n', unit)
        self.assertIn('\nCapabilityBoundingSet=\n', unit)
        self.assertNotIn('CAP_NET_BIND_SERVICE\n', unit.split('[Service]')[1].split('#')[0])

    def test_user_unit(self):
        unit = _read(os.path.join(SCRIPTS, 'popt-user.service'))
        self.assertIn('\nUMask=0077\n', unit)
        self.assertIn('--no-prompt', unit)
        self.assertNotIn('\nUser=', unit)

    def test_update_reads_install_file_safely(self):
        upd = _read(os.path.join(SCRIPTS, 'update_popt.sh'))
        self.assertNotIn('source .popt_install', upd)
        self.assertNotIn('. ./.popt_install', upd)
        self.assertIn('requirements-core.txt', upd)
        self.assertIn('(3, 8)', upd)
        self.assertNotIn('git fetch origin', upd)              # the fixed REPO_URL, as the installer
        self.assertIn('REPO_URL="https://github.com/DerHirschi/AX25_POPT.git"', upd)


if __name__ == '__main__':
    unittest.main()
