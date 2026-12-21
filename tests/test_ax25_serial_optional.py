"""
PRIO 26 F5 (DEV-Logs LOGS>AX25-8): pyserial is optional. Without it the port modules load (network ports work)
and a serial port reports 'pyserial is not installed' once when it is opened, instead of PoPT not starting.
"""
import os
import subprocess
import sys
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25Error import AX25DeviceFAIL
from ax25.ax25_ports import serial_opt, ax25Port_KISS, ax25Port_6PACK
from cfg import log_helpers

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run_without_pyserial(code: str) -> subprocess.CompletedProcess:
    """ code in a fresh interpreter in which 'import serial' fails """
    prog = "import sys\nsys.modules['serial'] = None\n" + code
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    return subprocess.run([sys.executable, '-c', prog], cwd=ROOT, env=env, capture_output=True, text=True,
                          timeout=120)


class TestWithoutPyserial(unittest.TestCase):
    def test_helper_loads(self):
        # loaded by path: the package ax25.ax25_ports also loads ax25UI_Pipe, which still imports pyserial at the
        # top (DEV-Core, F5 part 2) - this test covers the helper and the drivers' use of it
        res = _run_without_pyserial(
            "import importlib.util\n"
            "spec = importlib.util.spec_from_file_location('serial_opt', 'ax25/ax25_ports/serial_opt.py')\n"
            "serial_opt = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(serial_opt)\n"
            "assert serial_opt.serial is None\n"
            "try:\n"
            "    raise ValueError('x')\n"
            "except serial_opt.SerialException:\n"
            "    raise SystemExit('matched')\n"
            "except ValueError:\n"
            "    print('ok')\n")
        self.assertEqual((res.returncode, res.stdout.strip()), (0, 'ok'), res.stderr[-2000:])

    def _serial_port(self, cls):
        port = object.__new__(cls)
        port._loop_is_running = True
        port._logTag = 'Port 1: '
        port._port_param = ('/dev/ttyMD0', 9600)
        return port

    def test_serial_ports_report_missing_pyserial(self):
        for mod, cls in ((ax25Port_KISS, ax25Port_KISS.KISSSerial), (ax25Port_6PACK, ax25Port_6PACK.SixPackSerial)):
            with self.subTest(cls=cls.__name__), \
                    mock.patch.object(serial_opt, 'serial', None), \
                    mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle()), \
                    mock.patch.object(serial_opt, 'logger') as log, \
                    mock.patch.object(mod, 'serial') as pyserial:
                port = self._serial_port(cls)
                for _ in range(3):                          # the port retries: one line
                    with self.assertRaises(AX25DeviceFAIL):
                        port.init()
                pyserial.Serial.assert_not_called()
                self.assertEqual(log.log.call_count, 1)
                self.assertIn('pyserial is not installed', log.log.call_args.args[1])

    def test_with_pyserial_unchanged(self):
        if serial_opt.serial is None:
            self.skipTest('pyserial not installed here')
        import serial
        self.assertIs(ax25Port_KISS.serial, serial)
        self.assertIs(ax25Port_6PACK.serial, serial)
        self.assertIs(serial_opt.SerialException, serial.SerialException)


if __name__ == '__main__':
    unittest.main()
