"""PRIO 26 F5: pyserial is optional. ax25/ax25_util/ax25UI_Pipe.py (what is left of the old pipe tool) and the port
must import without it."""
import os
import subprocess
import sys
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# sys.modules['serial'] = None makes every 'import serial' raise ImportError (as if not installed)
SCRIPT = textwrap.dedent('''
    import sys
    sys.modules['serial'] = None
    sys.path.insert(0, %r)
    import cli  # noqa: F401  (import order of PoPT)
    from ax25.ax25_util import ax25UI_Pipe
    from ax25.ax25_ports import ax25Port
    print('IMPORT_OK')
''') % ROOT


class TestPipeWithoutPyserial(unittest.TestCase):
    """ the old pipe class with its serial backend is gone (SECURITY Härte R40 MUSS-3); what is left of the module
        and the port still import without pyserial """

    def test_import_without_pyserial(self):
        res = subprocess.run([sys.executable, '-c', SCRIPT], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertIn('IMPORT_OK', res.stdout, res.stderr[-2000:])

    def test_no_module_level_serial_import(self):
        with open(os.path.join(ROOT, 'ax25', 'ax25_util', 'ax25UI_Pipe.py'), encoding='utf-8') as f:
            top_level = [line for line in f if line.startswith(('import ', 'from '))]
        self.assertFalse([line for line in top_level if 'serial' in line.split('#')[0]], top_level)


if __name__ == '__main__':
    unittest.main()
