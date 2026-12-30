"""KOORDINATION>GUI-315 over the real way: real core with listener and slow line (process A,
gui_compare/qso_station.py), the real remote GUI (process B, gui_compare/qso_remote.py) as admin, operator and viewer.
Two own stations with their own QSO colours, a QSO running on channel 1 and 2 (built by the remote account). The
remote QSO window must colour the lines as the station is set: TX-/RX-<station> with its colours, no QSO line
without such a tag, also after a channel switch. The viewer reads no QSO (role) but gets the colour tags.
R81 / before GUI-315: admin green, operator and viewer without station tags. Invented calls (MD<n>xxx) only."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from tests.display_ok import display_ok

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WANT = {'TX-MD5ABC': ['#ff0000', '#000080'], 'RX-MD5ABC': ['#00ff00', '#000080'],
        'TX-MD6ABC': ['#ffff00', '#400040'], 'RX-MD6ABC': ['#00ffff', '#400040']}


def _work(base, name):
    w = os.path.join(base, name)
    os.makedirs(os.path.join(w, 'data'))
    for e in os.listdir(ROOT):
        if e not in ('data', '.git') and not e.startswith('.'):
            os.symlink(os.path.join(ROOT, e), os.path.join(w, e))
    for s in ('help', 'image', 'sound'):
        if os.path.isdir(os.path.join(ROOT, 'data', s)):
            os.symlink(os.path.join(ROOT, 'data', s), os.path.join(w, 'data', s))
    return w


def run(role: str, line_s: float = 0.1):
    base = tempfile.mkdtemp(prefix='gc315_')
    out = os.path.join(base, 'out')
    os.makedirs(out)
    env = dict(os.environ, GC_ROOT=ROOT, GC_OUT=out, GC_LINE_S=str(line_s), GC_ROLE=role,
               PYTHONDONTWRITEBYTECODE='1')
    logs = {}
    try:
        a = subprocess.Popen([sys.executable, os.path.join(HERE, 'gui_compare', 'qso_station.py')],
                             cwd=_work(base, 'a'), env=env, stdout=open(os.path.join(out, 'station.log'), 'w'),
                             stderr=subprocess.STDOUT)
        end = time.monotonic() + 120
        while not os.path.exists(os.path.join(out, 'port')) and time.monotonic() < end and a.poll() is None:
            time.sleep(0.3)
        subprocess.run([sys.executable, os.path.join(HERE, 'gui_compare', 'qso_remote.py')], cwd=_work(base, 'b'),
                       env=env, stdout=open(os.path.join(out, 'remote.log'), 'w'), stderr=subprocess.STDOUT,
                       timeout=180)
        try:
            a.wait(30)
        except subprocess.TimeoutExpired:
            a.kill()
        res = None
        if os.path.exists(os.path.join(out, 'remote_qso.json')):
            with open(os.path.join(out, 'remote_qso.json'), encoding='utf-8') as fh:
                res = json.load(fh)
        for name in ('station.log', 'remote.log'):
            with open(os.path.join(out, name), errors='replace') as fh:
                logs[name] = fh.read()[-4000:]
        return res, logs
    finally:
        shutil.rmtree(base, ignore_errors=True)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb)')
class TestRemoteQsoColours(unittest.TestCase):
    def check(self, role, read_qso=True, line_s=0.1):
        res, logs = run(role, line_s)
        self.assertIsNotNone(res, f'no result\n{logs}')
        errors = {k: v for k, v in res.items() if k.startswith('error')}
        self.assertEqual(errors, {}, logs)
        for name, (ch, own) in (('ch1', (1, 'MD5ABC')), ('ch2', (2, 'MD6ABC')), ('ch1_back', (1, 'MD5ABC'))):
            got = res[name]
            self.assertEqual(got['channel'], ch, name)
            tags = {k: v[:2] for k, v in got['tags'].items()}
            self.assertEqual({k: tags.get(k) for k in WANT}, WANT, f'{role} {name}: {got}')
            if read_qso:
                self.assertEqual(got['plain'], [], f'{role} {name}: QSO lines without the station colour')
                self.assertTrue(got['tags'][f'TX-{own}'][2] and got['tags'][f'RX-{own}'][2],
                                f'{role} {name}: no TX/RX line of {own} coloured: {got}')

    def test_admin(self):
        self.check('admin')

    def test_operator(self):
        self.check('operator')

    def test_viewer(self):
        self.check('viewer', read_qso=False)


if __name__ == '__main__':
    unittest.main()
