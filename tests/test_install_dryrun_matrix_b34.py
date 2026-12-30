"""
B34 T3 (lücken-audit group B, PRIO 166 sketch T3, user 29.12.: before the release): the dry run of
doc/Scripts/install_popt.sh for every variant x branch x service way x Meshtastic add-on, and its full list of
commands ('[dry-run] ...' lines and the steps it names) compared with tests/install_dryrun_b34.json. A change of the
installer shows here as a diff of commands - update the JSON in the same commit (POPT_FUNK_INSTALL_GOLDEN=1
prints the new JSON). The German copy gives the same command list. shellcheck, where installed, finds no error.

Without a terminal (setsid), HOME and the project in a temporary folder: nothing is installed, nothing written.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, 'doc', 'Scripts')
GOLDEN = os.path.join(ROOT, 'tests', 'install_dryrun_b34.json')
# where: 'fresh' - an empty folder, the script clones the branch; 'existing' - inside a PoPT folder (no clone, the
# branch does not matter there)
COMBOS = [(w, v, b, s, m) for w in ('fresh', 'existing') for v in ('full', 'core', 'gui') for b in ('master', 'ai-dev')
          for s in (('N', 'A', 'B') if v == 'core' else ('N',)) for m in (('0', '1') if v != 'gui' else ('0',))]


def _commands(out: str, tmp: str) -> list:
    """ the command lines of a dry run, the temporary folder and user names made neutral """
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith('[dry-run]'):
            continue
        line = line.replace(tmp, '<TMP>')
        line = re.sub(r'/tmp/tmp\.\w+', '<MKTEMP>', line)
        # the one translated note of a dry run (the German copy says it in German)
        line = re.sub(r'^\[dry-run\] (?:the following steps work in|die folgenden Schritte arbeiten in) ',
                      '[dry-run] (steps in) ', line)
        line = re.sub(r'\b(?:python3?\.\d+|python3)\b', 'python3', line)
        line = re.sub(r'(?<=[ =])' + re.escape(os.environ.get('USER', 'nobody')) + r'\b', '<USER>', line)
        rows.append(line)
    return rows


@unittest.skipIf(sys.platform.startswith('win') or not shutil.which('bash'), 'bash script')
class TestDryRunMatrix(unittest.TestCase):
    def _run(self, script: str, where, variant, branch, service, mesh) -> list:
        tmp = tempfile.mkdtemp()
        try:
            proj = os.path.join(tmp, 'AX25_PoPT' if where == 'existing' else 'empty')
            os.makedirs(os.path.join(proj, 'doc', 'Scripts') if where == 'existing' else proj)
            for name in ('PoPT.py', 'requirements.txt', 'requirements-core.txt', 'requirements-gui.txt',
                         'requirements-meshtastic.txt') if where == 'existing' else ():
                open(os.path.join(proj, name), 'w').close()
            env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': tmp, 'LANG': 'C.UTF-8',
                   'USER': os.environ.get('USER', 'nobody'), 'POPT_VARIANT': variant, 'POPT_BRANCH': branch,
                   'POPT_SERVICE': service, 'POPT_MESHTASTIC': mesh}
            # the script finds an existing PoPT also next to itself (../../PoPT.py): run a copy - from the
            # project's doc/Scripts (existing) or from a download folder of its own (fresh, as a new user does)
            home = os.path.join(proj, 'doc', 'Scripts') if where == 'existing' else os.path.join(tmp, 'download')
            os.makedirs(home, exist_ok=True)
            for name in os.listdir(SCRIPTS):
                if name.endswith('.sh'):
                    shutil.copy(os.path.join(SCRIPTS, name), home)
            cmd = ['bash', os.path.join(home, script), '--dry-run']
            if shutil.which('setsid'):
                cmd = ['setsid', '-w'] + cmd
            before = sorted(os.listdir(proj))     # (after the copy into doc/Scripts)
            res = subprocess.run(cmd, cwd=proj, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=60)
            out = res.stdout.decode('utf-8', 'replace')
            self.assertEqual(0, res.returncode, out[-3000:])
            self.assertEqual(before, sorted(os.listdir(proj)), 'the dry run wrote into the project')
            return _commands(out, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_every_combination_against_the_list(self):
        got = {'/'.join(c): self._run('install_popt.sh', *c) for c in COMBOS}
        if os.environ.get('POPT_FUNK_INSTALL_GOLDEN') == '1':
            print('\n' + json.dumps(got, indent=1, ensure_ascii=False), file=sys.stderr)
        with open(GOLDEN, encoding='utf-8') as fh:
            want = json.load(fh)
        self.assertEqual(sorted(want), sorted(got), 'combinations')
        for key in sorted(got):
            with self.subTest(combo=key):
                self.assertEqual(want[key], got[key])

    def test_the_lists_differ_where_the_choice_does(self):
        """ counter check: the list is no constant - variant, branch and service way change it """
        a = self._run('install_popt.sh', 'fresh', 'core', 'master', 'N', '0')
        self.assertNotEqual(a, self._run('install_popt.sh', 'fresh', 'gui', 'master', 'N', '0'))
        self.assertNotEqual(a, self._run('install_popt.sh', 'fresh', 'core', 'ai-dev', 'N', '0'))
        self.assertNotEqual(a, self._run('install_popt.sh', 'fresh', 'core', 'master', 'A', '0'))
        self.assertNotEqual(a, self._run('install_popt.sh', 'fresh', 'core', 'master', 'N', '1'))
        self.assertTrue(any('git clone' in line for line in a), a)
        self.assertFalse(any('git clone' in line for line in
                             self._run('install_popt.sh', 'existing', 'core', 'master', 'N', '0')))

    def test_german_copy_same_commands(self):
        for combo in (('fresh', 'full', 'master', 'N', '0'), ('existing', 'core', 'ai-dev', 'A', '1'),
                      ('fresh', 'gui', 'ai-dev', 'N', '0')):
            with self.subTest(combo=combo):
                self.assertEqual(self._run('install_popt.sh', *combo), self._run('install_popt_de.sh', *combo))

    @unittest.skipUnless(shutil.which('shellcheck'), 'shellcheck not installed on this host')
    def test_shellcheck_no_error(self):
        for script in ('install_popt.sh', 'install_popt_de.sh', 'update_popt.sh'):
            path = os.path.join(SCRIPTS, script)
            if not os.path.exists(path):
                continue
            with self.subTest(script=script):
                res = subprocess.run(['shellcheck', '-S', 'error', path], stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, timeout=120)
                self.assertEqual(0, res.returncode, res.stdout.decode('utf-8', 'replace')[-3000:])


if __name__ == '__main__':
    unittest.main()
