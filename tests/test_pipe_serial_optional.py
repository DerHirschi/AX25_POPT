"""PRIO 26 F5: pyserial is optional. The pipe tool (ax25/ax25_util/ax25UI_Pipe.py) is imported by the port
and the connection, so it must import without pyserial; only the serial backend needs it and then fails
with a clear log line instead of an ImportError at core start."""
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
    print('IMPORT_OK')
    pipe = ax25UI_Pipe.AX25Pipe.__new__(ax25UI_Pipe.AX25Pipe)
    pipe._backend_typ = 'serial'
    pipe._pipe_cfg = {'pipe_be_address': ('/dev/ttyMD0', 9600)}
    records = []
    import logging
    class H(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())
    ax25UI_Pipe.logger.addHandler(H())
    try:
        pipe._be_serial_init()
        print('NO_ERROR')
    except ImportError:
        print('IMPORT_ERROR_RAISED')
    print('LOGGED' if any('pyserial not installed' in r for r in records) else 'NOT_LOGGED')
''') % ROOT


class TestPipeWithoutPyserial(unittest.TestCase):
    def test_import_and_clear_error_without_pyserial(self):
        res = subprocess.run([sys.executable, '-c', SCRIPT], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertIn('IMPORT_OK', res.stdout, res.stderr[-2000:])
        self.assertIn('IMPORT_ERROR_RAISED', res.stdout, res.stderr[-2000:])
        self.assertIn('LOGGED', res.stdout.split(), res.stderr[-2000:])

    def test_no_module_level_serial_import(self):
        with open(os.path.join(ROOT, 'ax25', 'ax25_util', 'ax25UI_Pipe.py'), encoding='utf-8') as f:
            top_level = [line for line in f if line.startswith(('import ', 'from '))]
        self.assertFalse([line for line in top_level if 'serial' in line.split('#')[0]], top_level)


if __name__ == '__main__':
    unittest.main()
