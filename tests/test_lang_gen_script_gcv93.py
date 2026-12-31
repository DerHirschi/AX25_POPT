"""
GCV-93 (Blackbox R83 E17.30, KOORDINATION>CORE-300): 'python tools/lang_gen.py check' as in
doc/anleitungen/sprachpaket_neu.md broke with ModuleNotFoundError 'cfg' (worked only with PYTHONPATH). The script
is run as the guide says: from the PoPT folder, no PYTHONPATH.
"""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class LangGenScript(unittest.TestCase):
    def test_check_runs_without_pythonpath(self):
        env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
        res = subprocess.run([sys.executable, os.path.join('tools', 'lang_gen.py'), 'check'], cwd=ROOT, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        out = res.stdout.decode('utf-8', 'replace')
        self.assertNotIn('ModuleNotFoundError', out, out[-800:])
        self.assertNotIn('Traceback', out, out[-800:])
        self.assertIn('keys (EN):', out, out[-800:])


if __name__ == '__main__':
    unittest.main()
