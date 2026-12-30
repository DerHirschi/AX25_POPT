"""PRIO 28 (KOORDINATION 26.12., R70): runs soak/measure_side_qso_r70.py - the real core and main window in a fresh data
directory, QSO lines, MH stations, connect history, all side frame pages and channel switches round by round -
and prints its MEASURE lines (the report). POPT_FUNK_ROUNDS sets the rounds (default 300),
POPT_FUNK_LINES the lines per RX entry (default 4), POPT_FUNK_TRACE=0 measures without tracemalloc. Needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import subprocess
import sys
import tempfile
import unittest
from tests.display_ok import display_ok

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


class TestSideQsoMeasure(unittest.TestCase):
    def test_measure(self):
        if not display_ok():
            self.skipTest('no display')
        rounds = os.environ.get('POPT_FUNK_ROUNDS', '300')
        lines = os.environ.get('POPT_FUNK_LINES', '4')         # lines per RX entry
        trace = os.environ.get('POPT_FUNK_TRACE', '1')         # 0: without tracemalloc (timing)
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data'))
            for name in ('help', 'image', 'sound'):
                src = os.path.join(REPO, 'data', name)
                if os.path.isdir(src):
                    os.symlink(src, os.path.join(tmp, 'data', name))
            args = [sys.executable, os.path.join(HERE, 'soak', 'measure_side_qso_r70.py'), REPO, rounds, lines, trace]
            r = subprocess.run(args,
                               cwd=tmp, capture_output=True, text=True, timeout=900)
        for line in r.stdout.splitlines():
            if line.startswith(('MEASURE', 'GROWTH')):
                print(line, flush=True)
        errors = [ln for ln in r.stderr.splitlines() if ' ERROR ' in ln or 'Traceback' in ln][:20]
        for line in errors:
            print('STDERR', line, flush=True)
        self.assertIn('MEASURE_DONE', r.stdout, r.stderr[-3000:])


if __name__ == '__main__':
    unittest.main()
