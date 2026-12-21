"""Runs the GUI long-run measurement tests/soak/gui_longrun.py (PRIO 28) - only on request: it takes minutes and
is a measurement, not a check. Start: touch tests/soak/.run in a scratch copy, then suite.sh with this module.
The output (lines SOAK/SOAKTOP) goes to stdout; the test fails only if the run does not finish."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


@unittest.skipUnless(os.path.exists(os.path.join(HERE, 'soak', '.run')), 'GUI long-run: only on request')
class TestSoakGuiLongrun(unittest.TestCase):
    def test_run(self):
        root = os.path.dirname(HERE)
        proc = subprocess.run([sys.executable, os.path.join(HERE, 'soak', 'gui_longrun.py')], cwd=root,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=3000)
        out = proc.stdout.decode('utf-8', 'replace')
        sys.stdout.write('\n'.join(l for l in out.splitlines() if l.startswith(('SOAK', 'Traceback')) or
                                   'Error' in l) + '\n')
        sys.stdout.flush()
        self.assertIn('SOAK_DONE', out)


if __name__ == '__main__':
    unittest.main()
