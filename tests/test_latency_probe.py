"""
S3.3 (DEV-GUI, KOORDINATION R65): the latency probe of tests/latency_probe.py - test tool, here in a process of
its own (install() wraps the client classes for the whole process).
"""
import os
import subprocess
import sys
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCRIPT = textwrap.dedent('''
    import sys, time
    from types import SimpleNamespace
    from tests import latency_probe as lp
    assert lp._state['installed'], 'tests/__init__ did not install the probe'
    from tests.gui_fake_client import FakeUiClient
    from gui.guiMain import ui_access
    client = FakeUiClient(channels={1: {}})
    owner = SimpleNamespace(ui_client=client)
    t0 = time.monotonic()
    ui_access.snapshot(owner, 'channels')               # gui/: snapshot_version + query, delayed
    gui_s = time.monotonic() - t0
    client.query('channels')                            # the test itself: not a GUI site, not delayed
    import threading
    th = threading.Thread(target=lambda: ui_access.snapshot(owner, 'channels'))
    th.start(); th.join()                               # not the Tk thread: not counted
    print('GUI_S', round(gui_s, 3))
''')


def run(env_value):
    env = dict(os.environ, POPT_LOG_LEVEL='WARNING')
    env.pop('POPT_FUNK_LATENCY_MS', None)
    if env_value is not None:
        env['POPT_FUNK_LATENCY_MS'] = env_value
    return subprocess.run([sys.executable, '-c', SCRIPT], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)


class TestLatencyProbe(unittest.TestCase):

    def test_records_gui_sites_in_the_tk_thread_with_the_delay(self):
        res = run('100')
        self.assertEqual(res.returncode, 0, res.stdout[-2000:])
        lines = [ln.split() for ln in res.stdout.splitlines() if ln.startswith('LATENCY ')]
        head = [ln for ln in res.stdout.splitlines() if ln.startswith('LATENCY_PROBE ')]
        self.assertEqual(head, ['LATENCY_PROBE 100 2 2'])
        got = sorted((ln[3], ln[4], ln[5], ln[6].split(':')[0]) for ln in lines)
        self.assertEqual(got, [('query', 'snapshot', 'channels', 'gui/guiMain/ui_access.py'),
                               ('snapshot_version', '-', 'channels', 'gui/guiMain/ui_access.py')])
        gui_s = float([ln for ln in res.stdout.splitlines() if ln.startswith('GUI_S')][0].split()[1])
        self.assertGreaterEqual(gui_s, 0.2)                # two round trips of 100 ms

    def test_reports_when_cut_off_by_sigterm(self):
        """ the smoke test at 200/500 ms runs into 'timeout' (SIGTERM): the lines come anyway, once """
        script = SCRIPT + 'import os, signal; os.kill(os.getpid(), signal.SIGTERM); time.sleep(5)\n'
        env = dict(os.environ, POPT_LOG_LEVEL='WARNING', POPT_FUNK_LATENCY_MS='0')
        res = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)
        self.assertEqual(res.returncode, 128 + 15, res.stdout[-2000:])
        self.assertEqual(res.stdout.count('LATENCY_PROBE '), 1)

    def test_raise_mode_breaks_the_connection_for_gui_calls_only(self):
        """ POPT_FUNK_LATENCY_RAISE=1: a call from gui/ raises ConnectionError (S3.4b point 6); ui_access turns it into
        no answer, the test's own call still works """
        script = textwrap.dedent('''
            from types import SimpleNamespace
            from tests import latency_probe as lp
            from tests.gui_fake_client import FakeUiClient
            from gui.guiMain import ui_access
            assert lp.raising()
            client = FakeUiClient(channels={1: {}})
            owner = SimpleNamespace(ui_client=client)
            print('GUI', ui_access.snapshot(owner, 'channels'), ui_access.core_call(owner, 'alarm.reset', name='dx'))
            print('OWN', sorted(client.query('channels')))
        ''')
        env = dict(os.environ, POPT_LOG_LEVEL='WARNING', POPT_FUNK_LATENCY_MS='0', POPT_FUNK_LATENCY_RAISE='1')
        res = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)
        self.assertEqual(res.returncode, 0, res.stdout[-2000:])
        self.assertIn('GUI None 0', res.stdout)
        self.assertIn('OWN [1]', res.stdout)
        self.assertIn('no connection to the core', res.stdout)          # logged (throttled), not raised

    def test_off_without_the_variable(self):
        res = run(None)
        self.assertNotEqual(res.returncode, 0)             # the script asserts the probe is installed
        self.assertIn('did not install the probe', res.stdout)
        self.assertNotIn('LATENCY_PROBE', res.stdout)


if __name__ == '__main__':
    unittest.main()
