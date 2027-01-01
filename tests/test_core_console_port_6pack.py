"""
U7-1 (gap audit U7, DEV-Testwache LUECKEN_AUDIT_U7_r43.md): the 6PACK port type had no way to be set up - not in
the port settings and not in '--add-port'. Now '--add-port 6PACK,DEVICE,BAUD[,NAME]' like KISSSER; one port per
serial device across KISSSER and 6PACK (both would open the same line). Example values only.
"""
import tempfile
import unittest

import cli  # noqa: F401  (import order)
from tests.test_core_console_access import MAIN, SHOW, _run, _value


class TestParse(unittest.TestCase):
    def test_6pack_like_kissser(self):
        from core.console_port import parse_spec, PortSpecError, PORT_TYPES
        self.assertEqual(parse_spec('6pack,/dev/ttyUSB0,19200,TNC2'), ('6PACK', '/dev/ttyUSB0', 19200, 'TNC2'))
        self.assertEqual(parse_spec('6PACK,COM3,9600'), ('6PACK', 'COM3', 9600, '6PAK'))     # N20: short name
        self.assertEqual(PORT_TYPES['6PACK'][0], 'Serial device')
        for bad in ('6PACK,,9600', '6PACK,/dev/ttyUSB0,0', '6PACK,/dev/ttyUSB0,x', '6PACK,/dev/ttyUSB0'):
            with self.assertRaises(PortSpecError, msg=bad):
                parse_spec(bad)

    def test_port_cfg(self):
        from core.console_port import build_port_cfg
        from ax25.ax25_ports import AX25DeviceTAB
        cfg = build_port_cfg(2, '6PACK', '/dev/ttyUSB0', 19200, '6PACK', ['MD1ABC'])
        self.assertEqual((cfg['parm_PortTyp'], cfg['parm_PortParm']), ('6PACK', ('/dev/ttyUSB0', 19200)))
        self.assertIn(cfg['parm_PortTyp'], AX25DeviceTAB)                  # the core finds a driver for it


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def _ok(self, res):
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn('Traceback', res.stdout + res.stderr)

    def test_add_6pack_port_and_one_port_per_device(self):
        res = _run(MAIN, self.dir, ['--nogui', '--setup', '--call', 'MD1ABC', '--lang', 'EN',
                                    '--add-port', '6PACK,/dev/ttyUSB0,19200,TNC2'])
        self._ok(res)
        self.assertIn('Port 0 added', res.stdout)
        res = _run(MAIN, self.dir, ['--nogui', '--add-port', 'KISSSER,/dev/ttyUSB0,9600'])     # same line
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn('serial device /dev/ttyUSB0', res.stdout)
        res = _run(MAIN, self.dir, ['--nogui', '--add-port', '6PACK,/dev/ttyUSB0,9600'])       # other baud
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        res = _run(MAIN, self.dir, ['--nogui', '--add-port', 'KISSSER,/dev/ttyUSB1,9600'])
        self._ok(res)
        show = _run(SHOW, self.dir)
        self._ok(show)
        ports = _value(show.stdout, 'PORTS')
        self.assertEqual(ports['0'][:4], [0, '6PACK', ['/dev/ttyUSB0', 19200], ['MD1ABC']])
        self.assertEqual(ports['1'][:3], [1, 'KISSSER', ['/dev/ttyUSB1', 9600]])
        self.assertNotIn('2', ports)


if __name__ == '__main__':
    unittest.main()
