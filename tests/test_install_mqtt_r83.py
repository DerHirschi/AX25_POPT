"""
R83 (KOORDINATION, user decision: paho-mqtt stays optional, the installer offers it):
- install_popt.sh: the question 'MQTT / Home Assistant?' (POPT_MQTT=0|1 without a terminal), full and core only; yes
  installs "paho-mqtt>=2.1,<2.2" into the venv (service way A: into /opt/popt/app/venv) and keeps POPT_MQTT=1 in
  .popt_install (read line by line, never sourced). Dry runs only - nothing is installed.
- update_popt.sh: POPT_MQTT=1 -> paho kept; without it nothing is installed - missing paho with MQTT on in the
  configuration gives a clear note with the pip command. The configuration is read with a restricted unpickler: no
  class of the file is built (a pickle that would run a program does nothing).
pip never runs: a stand-in python logs what it was asked.
"""
import os
import pickle
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), 'doc', 'Scripts')
INSTALL = os.path.join(SCRIPTS, 'install_popt.sh')
INSTALL_DE = os.path.join(SCRIPTS, 'install_popt_de.sh')
UPDATE = os.path.join(SCRIPTS, 'update_popt.sh')
PAHO = 'paho-mqtt>=2.1,<2.2'
LINUX_ONLY = unittest.skipUnless(sys.platform.startswith('linux'), 'install_popt.sh is Linux only (systemd, apt)')


@LINUX_ONLY
class TestInstaller(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj = os.path.join(self.tmp, 'AX25_PoPT')
        os.makedirs(os.path.join(self.proj, 'doc', 'Scripts'))
        for name in ('PoPT.py', 'requirements.txt', 'requirements-core.txt', 'requirements-gui.txt'):
            open(os.path.join(self.proj, name), 'w').close()
        shutil.copy(os.path.join(SCRIPTS, 'popt.service'), os.path.join(self.proj, 'doc', 'Scripts'))
        os.makedirs(os.path.join(self.tmp, 'Desktop'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, script=INSTALL, **env):
        e = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': self.tmp, 'LANG': 'C.UTF-8',
             'POPT_BRANCH': 'master', 'POPT_SERVICE': 'N', 'DISPLAY': ':99'}
        e.update(env)
        cmd = ['bash', script, '--dry-run']
        if shutil.which('setsid'):
            cmd = ['setsid', '-w'] + cmd            # no terminal: the questions take the variables / the file
        res = subprocess.run(cmd, cwd=self.proj, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=60)
        return res.returncode, res.stdout.decode('utf-8', 'replace')

    @staticmethod
    def _install_file_lines(out):
        m = re.search(r'write \.popt_install \(mode 600, (\d+) lines\)', out)
        return int(m.group(1)) if m else None

    def test_yes_installs_paho_and_keeps_it(self):
        for variant in ('full', 'core'):
            with self.subTest(variant=variant):
                rc, out = self._run(POPT_VARIANT=variant, POPT_MQTT='1')
                self.assertEqual(rc, 0, out)
                self.assertIn('[dry-run] venv/bin/python -m pip install paho-mqtt\\>=2.1\\,\\<2.2', out)
                self.assertIn('+ MQTT', out)
                self.assertEqual(self._install_file_lines(out), 3)          # variant, branch, POPT_MQTT=1

    def test_counter_no_is_no_paho(self):
        rc, out = self._run(POPT_VARIANT='full', POPT_MQTT='0')
        self.assertEqual(rc, 0, out)
        self.assertNotIn('paho', out)
        self.assertEqual(self._install_file_lines(out), 2)
        rc, out = self._run(POPT_VARIANT='full')                            # no terminal, no file: no
        self.assertNotIn('paho', out)

    def test_gui_only_never(self):
        rc, out = self._run(POPT_VARIANT='gui', POPT_MQTT='1')
        self.assertEqual(rc, 0, out)
        self.assertNotIn('paho', out)

    def test_service_way_a_into_its_venv(self):
        rc, out = self._run(POPT_VARIANT='core', POPT_SERVICE='A', POPT_MQTT='1')
        self.assertEqual(rc, 0, out)
        self.assertIn('/opt/popt/app/venv/bin/python -m pip install paho-mqtt\\>=2.1\\,\\<2.2', out)

    def test_bad_value_stops_before_anything(self):
        for value in ('2', 'yes', 'y'):
            with self.subTest(value=value):
                rc, out = self._run(POPT_VARIANT='full', POPT_MQTT=value)
                self.assertEqual(rc, 2, out)
                self.assertIn('POPT_MQTT', out)
                self.assertNotIn('[dry-run]', out)

    def test_the_kept_choice_is_the_default(self):
        with open(os.path.join(self.proj, '.popt_install'), 'w') as f:
            f.write('POPT_VARIANT=core\nPOPT_BRANCH=master\nPOPT_MQTT=1\n')
        rc, out = self._run()
        self.assertEqual(rc, 0, out)
        self.assertIn('paho-mqtt', out)
        with open(os.path.join(self.proj, '.popt_install'), 'w') as f:
            f.write('POPT_VARIANT=core\nPOPT_MQTT=$(touch MARKER)\n')     # never sourced: ignored with a note
        rc, out = self._run()
        self.assertEqual(rc, 0, out)
        self.assertNotIn('paho-mqtt', out)
        self.assertIn('POPT_MQTT=1', out)                                   # the note names the allowed value
        self.assertFalse(os.path.exists(os.path.join(self.proj, 'MARKER')))

    def test_german_copy_the_same(self):
        rc, out = self._run(INSTALL_DE, POPT_VARIANT='full', POPT_MQTT='1')
        self.assertEqual(rc, 0, out)
        self.assertIn('paho-mqtt', out)
        with open(INSTALL, encoding='utf-8') as a, open(INSTALL_DE, encoding='utf-8') as b:
            diff = [(x, y) for x, y in zip(a.read().splitlines(), b.read().splitlines()) if x != y]
        self.assertEqual(diff, [('INST_LANG=en', 'INST_LANG=de')])


def _functions():
    text = open(UPDATE, encoding='utf-8').read()
    req = re.search(r"^PAHO_REQ=.*$", text, re.M).group(0)
    out = [req]
    for name in ('mqtt_on_in_cfg', 'mqtt_paho'):
        m = re.search(r'^%s\(\) \{.*?^\}' % name, text, re.S | re.M)
        assert m, name + '() missing in update_popt.sh'
        out.append(m.group(0))
    return '\n'.join(out)


class _Evil:
    """ a pickle that would run a program when built """
    def __init__(self, marker):
        self.marker = marker

    def __reduce__(self):
        return os.system, ('touch ' + self.marker,)


@LINUX_ONLY
class TestUpdater(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, 'data'))
        self.log = os.path.join(self.tmp, 'pip.log')
        self.py = os.path.join(self.tmp, 'python')
        # the stand-in: pip is only logged; 'import paho' answers as PAHO_THERE says; anything else: the real Python
        with open(self.py, 'w') as f:
            f.write('#!/bin/bash\n'
                    'if [ "$1" = -m ] && [ "$2" = pip ]; then echo "$*" >> "%s"; exit 0; fi\n'
                    'if [ "$1" = -I ] && [ "$2" = -c ] && [ "$3" = "import paho.mqtt.client" ]; then\n'
                    '    [ "${PAHO_THERE:-0}" = 1 ]; exit $?; fi\n'
                    'exec "%s" "$@"\n' % (self.log, sys.executable))
        os.chmod(self.py, 0o755)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cfg(self, value):
        with open(os.path.join(self.tmp, 'data', 'popt_cfg.popt'), 'wb') as f:
            pickle.dump(value, f, 2)

    def run_step(self, want, paho_there=False):
        script = ('t() { printf "%s\\n" "$1"; }\n' + _functions() + '\nmqtt_paho "$1" "$2"\n')
        env = dict(os.environ, PAHO_THERE='1' if paho_there else '0')
        res = subprocess.run(['bash', '-c', script, 'x', self.py, want], cwd=self.tmp, env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        pip = open(self.log).read() if os.path.exists(self.log) else ''
        return res.returncode, res.stdout.decode('utf-8', 'replace'), pip

    def test_kept_when_noted(self):
        rc, out, pip = self.run_step('1')
        self.assertEqual(rc, 0, out)
        self.assertIn('-m pip install --upgrade ' + PAHO, pip)

    def test_missing_and_on_a_clear_note_no_install(self):
        self.cfg({'mqtt_cfg': {'enabled': True, 'host': 'broker.example'}, 'other': {1, 2}})
        rc, out, pip = self.run_step('0')
        self.assertEqual((rc, pip), (0, ''))
        self.assertIn('MQTT will NOT start', out)
        self.assertIn(f"{self.py} -m pip install '{PAHO}'", out)

    def test_counter_off_missing_or_there_no_note(self):
        for cfg, there in (({'mqtt_cfg': {'enabled': False}}, False), (None, False),
                           ({'mqtt_cfg': {'enabled': True}}, True), ({'mqtt_cfg': 'x'}, False)):
            with self.subTest(cfg=cfg, there=there):
                path = os.path.join(self.tmp, 'data', 'popt_cfg.popt')
                if cfg is None:
                    if os.path.exists(path):
                        os.remove(path)
                else:
                    self.cfg(cfg)
                rc, out, pip = self.run_step('0', paho_there=there)
                self.assertEqual((rc, out.strip(), pip), (0, '', ''))

    def test_a_pickle_that_would_run_something_is_not_built(self):
        marker = os.path.join(self.tmp, 'MARKER')
        self.cfg({'mqtt_cfg': {'enabled': True}, 'x': _Evil(marker)})
        rc, out, pip = self.run_step('0')
        self.assertFalse(os.path.exists(marker))
        self.assertEqual((rc, pip), (0, ''))
        self.assertIn('could not be read here', out)                  # not known: the note, softer
        self.assertIn('-m pip install', out)

    def test_main_reads_the_line_and_calls_the_step(self):
        text = open(UPDATE, encoding='utf-8').read()
        self.assertIn('POPT_MQTT=1) mqtt=1 ;;', text)
        self.assertIn('[ "$variant" = gui ] || mqtt_paho "$dir/venv/bin/python" "$mqtt"', text)
        self.assertNotIn('import paho', text.split('mqtt_paho() {')[0].split('mqtt_on_in_cfg() {')[0])


class TestRequirements(unittest.TestCase):
    def test_comment_names_the_question_package_stays_off(self):
        for name in ('requirements.txt', 'requirements-core.txt'):
            with open(os.path.join(os.path.dirname(HERE), name), encoding='utf-8') as f:
                text = f.read()
            with self.subTest(name=name):
                self.assertIn('MQTT / Home Assistant?', text)
                self.assertIn('POPT_MQTT=1', text)
                self.assertFalse(any(line.strip().startswith('paho') for line in text.splitlines()))


if __name__ == '__main__':
    unittest.main()
