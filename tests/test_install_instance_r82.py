"""
PRIO 194 (R82): install_popt.sh POPT_INSTANCE - a second PoPT on one computer. Dry runs only (nothing changed):
empty = today's names (popt, /opt/popt, popt.service, ax25-popt.desktop, migration 0); a name gives
popt-<name>, /opt/popt-<name>, popt-<name>.service, ax25-popt-<name>.desktop; two names share no file; a bad name
is refused before anything runs; the value in .popt_install is read line by line, never sourced; update_popt.sh
takes the instance for its unit and menu entry. The installer suggests other ports for the instance.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), 'doc', 'Scripts')
INSTALL = os.path.join(SCRIPTS, 'install_popt.sh')
UPDATE = os.path.join(SCRIPTS, 'update_popt.sh')

# install_popt.sh / update_popt.sh are Linux scripts (apt, systemd units, XDG desktop entries): on macOS or
# Windows their dry run takes other ways and the expected names do not come (KOORDINATION>CORE-253, Mac test host)
LINUX_ONLY = unittest.skipUnless(sys.platform.startswith('linux'), 'install_popt.sh is Linux only (systemd, apt)')

NAMES = re.compile(r'(/opt/popt[\w-]*|/etc/systemd/system/[\w.-]+|systemd/user/[\w.-]+|[\w-]+\.desktop)')


@LINUX_ONLY
class TestInstance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj = os.path.join(self.tmp, 'AX25_PoPT')
        os.makedirs(os.path.join(self.proj, 'doc', 'Scripts'))
        for name in ('PoPT.py', 'requirements.txt', 'requirements-core.txt', 'requirements-gui.txt'):
            open(os.path.join(self.proj, name), 'w').close()
        shutil.copy(os.path.join(SCRIPTS, 'popt.service'), os.path.join(self.proj, 'doc', 'Scripts'))
        os.makedirs(os.path.join(self.tmp, 'Desktop'))
        self.marker = os.path.join(self.tmp, 'MARKER')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, **env):
        e = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': self.tmp, 'LANG': 'C.UTF-8',
             'POPT_BRANCH': 'master', 'POPT_SERVICE': 'N', 'DISPLAY': ':99'}
        e.update(env)
        cmd = ['bash', INSTALL, '--dry-run']
        if shutil.which('setsid'):
            cmd = ['setsid', '-w'] + cmd
        res = subprocess.run(cmd, cwd=self.proj, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=60)
        return res.returncode, res.stdout.decode('utf-8', 'replace')

    def _names(self, out):
        return {n for n in NAMES.findall(out) if 'popt' in n.lower()}

    def test_default_names_unchanged(self):
        rc, out = self._run(POPT_VARIANT='core', POPT_SERVICE='A')
        self.assertEqual(rc, 0, out)
        self.assertIn('/opt/popt/app', out)
        self.assertIn('/etc/systemd/system/popt.service', out)
        self.assertIn('useradd', out)
        self.assertNotIn('/opt/popt-', out)
        self.assertNotIn('Instance', out)
        rc, out = self._run(POPT_VARIANT='full')
        self.assertEqual(rc, 0, out)
        self.assertIn('ax25-popt.desktop', out)
        self.assertIn('AX25_PoPT.desktop', out)

    def test_named_service_a(self):
        rc, out = self._run(POPT_VARIANT='core', POPT_SERVICE='A', POPT_INSTANCE='cb')
        self.assertEqual(rc, 0, out)
        self.assertIn('/opt/popt-cb/app', out)
        self.assertIn('/etc/systemd/system/popt-cb.service', out)
        self.assertIn('nologin popt-cb', out)
        self.assertIn('enable --now popt-cb', out)
        self.assertNotIn('/opt/popt/', out)
        self.assertNotIn('/etc/systemd/system/popt.service', out)
        self.assertIn('4819', out)      # other ports suggested

    def test_named_user_service_and_desktop(self):
        rc, out = self._run(POPT_VARIANT='core', POPT_SERVICE='B', POPT_INSTANCE='cb')
        self.assertEqual(rc, 0, out)
        self.assertIn('systemd/user/popt-cb.service', out)
        self.assertIn('--user enable popt-cb', out)
        rc, out = self._run(POPT_VARIANT='full', POPT_INSTANCE='cb')
        self.assertEqual(rc, 0, out)
        self.assertIn('ax25-popt-cb.desktop', out)
        self.assertIn('AX25_PoPT-cb.desktop', out)
        self.assertNotIn('ax25-popt.desktop', out)

    def test_two_names_share_no_file(self):
        outs = []
        for name in ('afu', 'cb'):
            for variant, service in (('core', 'A'), ('core', 'B'), ('full', 'N')):
                rc, out = self._run(POPT_VARIANT=variant, POPT_SERVICE=service, POPT_INSTANCE=name)
                self.assertEqual(rc, 0, out)
                outs.append((name, self._names(out)))
        afu = set().union(*[n for k, n in outs if k == 'afu'])
        cb = set().union(*[n for k, n in outs if k == 'cb'])
        self.assertTrue(afu and cb)
        self.assertEqual(afu & cb, set(), (afu, cb))

    def test_bad_names_refused(self):
        for bad in ('CB', '-cb', 'a' * 17, 'c b', '../x', '$(touch ' + self.marker + ')'):
            rc, out = self._run(POPT_VARIANT='core', POPT_INSTANCE=bad)
            self.assertEqual(rc, 2, (bad, out))
            self.assertNotIn('pip install', out)
        self.assertFalse(os.path.exists(self.marker))

    def test_helper_unit_names_refused(self):
        # SECURITY>PLAN-HEADLESS-31: popt-tun/-xvfb/-user.service and popt-gui.conf are helper units
        for bad in ('tun', 'xvfb', 'user', 'gui'):
            rc, out = self._run(POPT_VARIANT='core', POPT_SERVICE='A', POPT_INSTANCE=bad)
            self.assertEqual(rc, 2, (bad, out))
            self.assertNotIn('useradd', out)
        rc, out = self._run(POPT_VARIANT='core', POPT_INSTANCE='tun2')
        self.assertEqual(rc, 0, out)

    def test_blocklist_covers_every_helper_unit(self):
        # every popt-<x>.service / .conf shipped in doc/Scripts must be refused as instance name x
        text = open(INSTALL, encoding='utf-8').read()
        m = re.search(r'case "\$1" in ([a-z|]+)\) return 1 ;; esac', text)
        self.assertTrue(m)
        blocked = set(m.group(1).split('|'))
        helpers = {re.match(r'popt-([a-z0-9-]+)\.', n).group(1) for n in os.listdir(SCRIPTS)
                   if re.match(r'popt-[a-z0-9-]+\.(service|conf)$', n)}
        self.assertTrue(helpers)
        self.assertLessEqual(helpers, blocked, helpers - blocked)
        upd = re.search(r'case "\$inst" in ([a-z|]+)\) inst=""', open(UPDATE, encoding='utf-8').read())
        self.assertTrue(upd)
        self.assertEqual(set(upd.group(1).split('|')), blocked)

    def test_foreign_user_unit_stops(self):
        unit_dir = os.path.join(self.tmp, '.config', 'systemd', 'user')
        os.makedirs(unit_dir)
        with open(os.path.join(unit_dir, 'popt-cb.service'), 'w') as f:
            f.write('ExecStart=/elsewhere/PoPT.py\n')
        rc, out = self._run(POPT_VARIANT='core', POPT_SERVICE='B', POPT_INSTANCE='cb')
        self.assertEqual(rc, 1, out)
        self.assertNotIn('--user enable', out)
        with open(os.path.join(unit_dir, 'popt-cb.service'), 'w') as f:
            f.write('ExecStart=' + self.proj + '/venv/bin/python ' + self.proj + '/PoPT.py\n')
        rc, out = self._run(POPT_VARIANT='core', POPT_SERVICE='B', POPT_INSTANCE='cb')
        self.assertEqual(rc, 0, out)

    def test_foreign_system_unit_check_present(self):
        text = open(INSTALL, encoding='utf-8').read()
        self.assertIn('foreign_unit "/etc/systemd/system/$SVC.service" "$SYS_DIR/"', text)
        self.assertLess(text.index('foreign_unit "/etc/systemd/system/'), text.index('useradd --system'))

    def test_empty_env_is_default(self):
        with open(os.path.join(self.proj, '.popt_install'), 'w') as f:
            f.write('POPT_VARIANT=core\nPOPT_INSTANCE=cb\n')
        rc, out = self._run(POPT_SERVICE='A', POPT_INSTANCE='')
        self.assertEqual(rc, 0, out)
        self.assertIn('/etc/systemd/system/popt.service', out)

    def test_saved_value_from_file(self):
        path = os.path.join(self.proj, '.popt_install')
        with open(path, 'w') as f:
            f.write('POPT_VARIANT=core\nPOPT_INSTANCE=cb\n')
        rc, out = self._run(POPT_SERVICE='A')
        self.assertEqual(rc, 0, out)
        self.assertIn('/etc/systemd/system/popt-cb.service', out)
        with open(path, 'w') as f:
            f.write('POPT_VARIANT=core\nPOPT_INSTANCE=$(touch ' + self.marker + ')\n')
        rc, out = self._run(POPT_SERVICE='A')
        self.assertEqual(rc, 0, out)
        self.assertIn('/etc/systemd/system/popt.service', out)
        self.assertFalse(os.path.exists(self.marker))

    def test_both_languages_identical(self):
        en = open(INSTALL, encoding='utf-8').read()
        de = open(os.path.join(SCRIPTS, 'install_popt_de.sh'), encoding='utf-8').read()
        self.assertEqual(en.replace('INST_LANG=en', 'INST_LANG=de', 1), de)


@LINUX_ONLY
class TestUpdateInstance(unittest.TestCase):
    def setUp(self):
        self.text = open(UPDATE, encoding='utf-8').read()

    def _inst(self, content):
        m = re.search(r'inst="\$\(sed -n (\'[^\']*\') \.popt_install \| tail -n 1\)"', self.text)
        self.assertTrue(m)
        tmp = tempfile.mkdtemp()
        try:
            with open(os.path.join(tmp, '.popt_install'), 'w') as f:
                f.write(content)
            res = subprocess.run(['bash', '-c', 'sed -n ' + m.group(1) + ' .popt_install | tail -n 1'], cwd=tmp,
                                 stdout=subprocess.PIPE, timeout=30)
            return res.stdout.decode().strip()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_reads_only_valid_name(self):
        self.assertEqual(self._inst('POPT_VARIANT=core\nPOPT_INSTANCE=cb\n'), 'cb')
        self.assertEqual(self._inst('POPT_INSTANCE=$(id)\n'), '')
        self.assertEqual(self._inst('POPT_INSTANCE=CB\n'), '')
        self.assertEqual(self._inst('POPT_VARIANT=core\n'), '')
        self.assertIn('case "$inst" in tun|xvfb|user|gui) inst="" ;; esac', self.text)

    def test_unit_and_menu_entry_follow_instance(self):
        self.assertIn('[ -n "$inst" ] && unit="popt-$inst"', self.text)
        self.assertIn('popt_running_here "$(pwd -P)" "$unit"', self.text)
        self.assertIn('/applications/ax25-popt${inst:+-$inst}.desktop"', self.text)


if __name__ == '__main__':
    unittest.main()
