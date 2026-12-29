"""
PRIO 176 (user 29.12., KOORDINATION>TESTWACHE-125): "it only needs a comparison of the windows of both stations
(remote and local)". Each window of gui_compare.windows once in the local GUI of a test core (process A) and once in
the real remote GUI over a NetClient as admin through a 100 ms line (process B); the contents (gui_compare/snap.py,
times masked) compared, and per window Tk callback errors, WARNING/ERROR log lines, Tk rounds over 0.5 s.

Result: the table window x {same, diff, error, slow} (printed, and <GC_OUT>/table.md with GC_OUT set).
RATCHET: ALLOWED holds the known open findings (key, what) -> reason (PRIO 172 until the rebuild); a new finding
fails, an allowed one that is gone fails too - take it out (the list only shrinks).
Needs a display (xvfb-run, suite.sh); 2-4 min. GC_WINDOWS=key,key narrows it, GC_OUT keeps the takes.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from gui_compare import snap  # noqa: E402
from gui_compare.windows import FRAME, VOLATILE  # noqa: E402

RUN_S = 600
PORT_S = 120
SHOWN = 6           # differences shown per window

# (window key, 'diff' | 'error' | 'empty') -> reason; only shrinks. 'log' and 'slow' are in the table and the GC176
# lines only (they follow the host's load: a loaded slot has 'GUI-Tasker: overload' locally too)
RATCHET = ('diff', 'error', 'empty')
ALLOWED = {
    # PRIO 172 (until the rebuild): the remote GUI shows the config of its own computer, not the station's
    ('settings:port', 'diff'): 'PRIO 172: port settings page empty (own config of the remote computer)',
    ('routing', 'diff'): 'PRIO 172 family: routing config tab - no NODE station, node call empty (own config)',
    ('mh', 'diff'): 'PRIO 172 family: MH DX alarm port row missing (CfgMirror.get_port_CFGs of the remote side)',
}


def _work_dir(base: str, name: str) -> str:
    """ a fresh PoPT folder: the code by link, data/ new with help, image and sound only (no real data) """
    work = os.path.join(base, name)
    os.makedirs(os.path.join(work, 'data'))
    for entry in os.listdir(ROOT):
        if entry not in ('data', '.git') and not entry.startswith('.'):
            os.symlink(os.path.join(ROOT, entry), os.path.join(work, entry))
    for sub in ('help', 'image', 'sound'):
        if os.path.isdir(os.path.join(ROOT, 'data', sub)):
            os.symlink(os.path.join(ROOT, 'data', sub), os.path.join(work, 'data', sub))
    return work


def _load(out: str, side: str, key: str) -> dict:
    path = os.path.join(out, side, key.replace(':', '_') + '.json')
    if not os.path.exists(path):
        return {'rows': [], 'missing': True}
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def classify(key: str, local: dict, remote: dict) -> dict:
    """ {'diff': [...], 'error': [...], 'log': [...], 'slow': [...], 'empty': [...]} - empty lists are left out """
    found = {}
    if local.get('missing') or remote.get('missing'):
        found['error'] = [f"no take of the {'local' if local.get('missing') else 'remote'} side"]
    volatile = VOLATILE.get(key, ())
    d = snap.diff(snap.drop_volatile(local.get('rows', []), volatile), snap.drop_volatile(remote.get('rows', []),
                                                                                          volatile))
    if d:
        found['diff'] = [snap.explain(item) for item in d]
    errors = [f'{side}: {e}' for side, take in (('local', local), ('remote', remote)) for e in take.get('errors', [])]
    if errors:
        found['error'] = found.get('error', []) + errors
    logs = [f'{side}: {e}' for side, take in (('local', local), ('remote', remote)) for e in take.get('logs', [])]
    if logs:
        found['log'] = logs
    slow = [f'{side}: {s} s' for side, take in (('local', local), ('remote', remote)) for s in take.get('slow', [])]
    if slow:
        found['slow'] = slow
    if not snap.filled(local.get('rows', [])):
        found['empty'] = ['the local window shows nothing - no comparison']
    return found


def table(results: dict) -> str:
    lines = ['| Fenster | gleich | Unterschied | Fehler | Log | langsam |', '|---|---|---|---|---|---|']
    for key, found in results.items():
        lines.append(f"| {key} | {'ja' if not found.get('diff') and not found.get('empty') else '-'} | "
                     f"{len(found.get('diff', []))} | {len(found.get('error', []))} | {len(found.get('log', []))} | "
                     f"{max([float(s.split(': ')[1][:-2]) for s in found.get('slow', [])] or [0])} |")
    return '\n'.join(lines)


class TestClassify(unittest.TestCase):
    """ counter-check of the comparer without Tk: an empty remote list is a difference, masked times are not """

    def test_empty_remote_side_differs(self):
        local = {'rows': [['.!tree', 'tree', {'heads': ['Call'], 'rows': [[0, '', ['MD2AAA']]]}]]}
        remote = {'rows': [['.!tree', 'tree', {'heads': ['Call'], 'rows': []}]]}
        got = classify('converse', local, remote)
        self.assertEqual(['diff'], list(got))
        self.assertIn("only local [[0, '', ['MD2AAA']]] (1)", got['diff'][0])

    def test_masked_times_are_equal(self):
        self.assertEqual(snap.mask('seen 12:01:07, 3 min'), snap.mask('seen 12:02:59, 7 min'))
        self.assertEqual(snap.mask('2026-12-29 01:02'), snap.mask('2026-12-30 23:59'))
        self.assertNotEqual(snap.mask('MD2AAA'), snap.mask('MD2BBB'))
        self.assertEqual('127.0.0.1', snap.mask('127.0.0.1'))         # an address is no date
        self.assertEqual(snap.mask('CPU 66.0 °C'), snap.mask('CPU 65.0 °C'))

    def test_errors_logs_slow_and_missing(self):
        took = {'rows': [['.!e', 'entry', 'x']]}
        got = classify('w', dict(took, errors=['Traceback'], slow=[0.8]), dict(took, logs=['ERROR x: y']))
        self.assertEqual({'error', 'log', 'slow'}, set(got))
        self.assertIn('error', classify('w', took, {'rows': [], 'missing': True}))


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestLocalVsRemote(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = [k for k in os.environ.get('GC_WINDOWS', ','.join(FRAME)).split(',') if k]
        cls.base = tempfile.mkdtemp(prefix='gc176_')
        keep = os.environ.get('GC_OUT')
        cls.out = keep or os.path.join(cls.base, 'out')
        os.makedirs(cls.out, exist_ok=True)
        env = dict(os.environ, GC_ROOT=ROOT, GC_OUT=cls.out, GC_WINDOWS=','.join(cls.keys),
                   PYTHONDONTWRITEBYTECODE='1')
        procs = []
        try:
            a_log = open(os.path.join(cls.out, 'station.log'), 'w')
            a = subprocess.Popen([sys.executable, os.path.join(HERE, 'gui_compare', 'station.py')],
                                 cwd=_work_dir(cls.base, 'a'), env=env, stdout=a_log, stderr=subprocess.STDOUT)
            procs.append(a)
            end = time.monotonic() + PORT_S
            while not os.path.exists(os.path.join(cls.out, 'port')):
                if a.poll() is not None or time.monotonic() > end:
                    raise AssertionError(f'station did not come up (rc {a.poll()}), see station.log:\n'
                                         + open(os.path.join(cls.out, 'station.log')).read()[-3000:])
                time.sleep(0.2)
            b_log = open(os.path.join(cls.out, 'remote.log'), 'w')
            b = subprocess.Popen([sys.executable, os.path.join(HERE, 'gui_compare', 'remote.py')],
                                 cwd=_work_dir(cls.base, 'b'), env=env, stdout=b_log, stderr=subprocess.STDOUT)
            procs.append(b)
            cls.rc_remote = b.wait(RUN_S)
            if not os.path.exists(os.path.join(cls.out, 'remote.done')):
                open(os.path.join(cls.out, 'remote.done'), 'w').close()     # let the station go
            cls.rc_station = a.wait(RUN_S)
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.wait(10)
        cls.results = {k: classify(k, _load(cls.out, 'local', k), _load(cls.out, 'remote', k)) for k in cls.keys}
        cls.table = table(cls.results)
        print('\nPRIO 176 local <-> remote\n' + cls.table, file=sys.stderr)
        for key, found in cls.results.items():
            for what, items in found.items():
                for item in items[:int(os.environ.get('POPT_FUNK_GC_SHOW', SHOWN))]:
                    print(f'GC176 {key} {what}: {str(item)[:600]}', file=sys.stderr)
        with open(os.path.join(cls.out, 'table.md'), 'w') as fh:
            fh.write(cls.table + '\n')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def test_both_sides_ran(self):
        self.assertEqual((0, 0), (self.rc_station, self.rc_remote),
                         open(os.path.join(self.out, 'remote.log')).read()[-3000:])

    def test_no_new_finding(self):
        new = {}
        for key, found in self.results.items():
            for what, items in found.items():
                if what in RATCHET and (key, what) not in ALLOWED:
                    new[f'{key} {what}'] = items[:SHOWN]
        self.assertEqual({}, new, 'local and remote window differ (PRIO 176)\n' + self.table)

    def test_allowed_only_shrinks(self):
        gone = sorted(k for k in ALLOWED if k[0] in self.results and k[1] not in self.results[k[0]])
        self.assertEqual([], gone, 'fixed - take these out of ALLOWED (the list only shrinks)')


if __name__ == '__main__':
    unittest.main()
