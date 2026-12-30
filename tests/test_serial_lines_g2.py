"""
PRIO 39 G2 / F3: parm_serial_apply_lines. The stored DTR/RTS/XON-XOFF values of a KISS serial port reach the
line on macOS (as before) and on Linux/Windows only with the switch (default off = pyserial defaults, as before).
Applied after every open, also after a device restart (X3b).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import errno
import os
import select
import time
import unittest
from unittest import mock

from ax25.ax25Error import AX25DeviceFAIL
from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port_KISS
from ax25.ax25_ports.ax25Port_KISS import KISSSerial
from cfg.default_config import getNew_port_cfg


class LineSerial:
    """ records every attribute set after the open (dtr, rts, xonxoff) """
    fail_on = None
    fail_errno = None

    def __init__(self, *args, **kwargs):
        object.__setattr__(self, 'lines', {})
        object.__setattr__(self, 'written', [])
        object.__setattr__(self, 'closed', 0)

    def __setattr__(self, name, value):
        if name == 'timeout':
            object.__setattr__(self, name, value)       # R29: the read timeout after the init, no line
            return
        if name == self.fail_on:
            raise OSError(self.fail_errno, f'cannot set {name}') if self.fail_errno else OSError(f'cannot set {name}')
        self.lines[name] = value

    def write(self, data):
        self.written.append(bytes(data))

    def readall(self):
        return b''

    def flush(self):
        pass

    def close(self):
        object.__setattr__(self, 'closed', self.closed + 1)


def _port(cfg):
    port = object.__new__(KISSSerial)
    port.port_id = 0
    port._logTag = 'Port 0: '
    port._port_param = ('/dev/fake', 9600)
    port._port_cfg = dict(cfg)
    port.tnc_protocol = Kiss({'parm_kiss_is_on': False})
    port.device = None
    port.device_is_running = False
    port._loop_is_running = True
    port._init_kiss_rx()
    return port


STORED = dict(parm_serial_dtr=False, parm_serial_rts=True, parm_serial_xonxoff=True)


class TestSerialLines(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Port_KISS.time, 'sleep')
        p.start()
        self.addCleanup(p.stop)
        self.macos = mock.patch.object(ax25Port_KISS, 'is_macos', return_value=False)
        self.macos.start()
        self.addCleanup(self.macos.stop)
        p = mock.patch.object(ax25Port_KISS, 'is_linux', return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def _open(self, port, opener=LineSerial):
        with mock.patch.object(ax25Port_KISS.serial, 'Serial', side_effect=opener):
            KISSSerial.init(port)
        return port.device

    def test_default_is_off(self):
        self.assertIs(getNew_port_cfg()['parm_serial_apply_lines'], False)

    def test_linux_switch_off_leaves_pyserial_defaults(self):
        for cfg in (STORED, dict(STORED, parm_serial_apply_lines=False)):
            with self.subTest(cfg=cfg):
                dev = self._open(_port(cfg))
                self.assertEqual(dev.lines, {})
                self.assertIsNotNone(dev)

    def test_linux_switch_on_applies_stored_values(self):
        port = _port(dict(STORED, parm_serial_apply_lines=True))
        with self.assertLogs(ax25Port_KISS.logger, 'INFO') as logs:
            dev = self._open(port)
        self.assertEqual(dev.lines, {'dtr': False, 'rts': True, 'xonxoff': True})
        self.assertTrue(port.device_is_running)
        self.assertTrue(any('Serial lines: DTR 0, RTS 1, XON/XOFF 1' in line for line in logs.output))

    def test_switch_on_old_config_without_line_keys_uses_defaults(self):
        dev = self._open(_port(dict(parm_serial_apply_lines=True)))
        self.assertEqual(dev.lines, {'dtr': True, 'rts': True, 'xonxoff': False})

    def test_macos_applies_without_switch(self):
        self.macos.stop()
        with mock.patch.object(ax25Port_KISS, 'is_macos', return_value=True):
            dev = self._open(_port(STORED))
        self.macos.start()
        self.assertEqual(dev.lines, {'dtr': False, 'rts': True, 'xonxoff': True})

    def test_applied_again_after_device_restart(self):
        port = _port(dict(STORED, parm_serial_apply_lines=True))
        first = self._open(port)
        with mock.patch.object(ax25Port_KISS.serial, 'Serial', side_effect=LineSerial):
            KISSSerial._device_reopen(port)
        self.assertIsNot(port.device, first)
        self.assertEqual(first.closed, 1)
        self.assertEqual(port.device.lines, {'dtr': False, 'rts': True, 'xonxoff': True})

    def test_line_error_fails_the_open_and_closes_the_handle(self):
        made = []

        class Failing(LineSerial):
            fail_on = 'rts'

            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                made.append(self)

        port = _port(dict(STORED, parm_serial_apply_lines=True))
        with mock.patch.object(KISSSerial, '_init_failed') as failed:
            with self.assertRaises(AX25DeviceFAIL):
                self._open(port, Failing)
        failed.assert_called_once()
        self.assertEqual(made[0].closed, 1)
        self.assertIsNone(port.device)
        self.assertFalse(port.device_is_running)


class NoModemLines(LineSerial):
    """ like a pty: DTR/RTS ioctl answers ENOTTY (Linux and macOS, measured on the R82 Mac) """
    fail_errno = errno.ENOTTY

    def __setattr__(self, name, value):
        if name in ('dtr', 'rts'):
            raise OSError(self.fail_errno, 'Inappropriate ioctl for device')
        super().__setattr__(name, value)


class TestMissingModemLines(unittest.TestCase):
    """ R82 Mac (KOORDINATION>TNC-38): on macOS the lines are always set; a pty has no DTR/RTS, so the open
        failed and no KISS parameter reached the pty. A missing line is a WARNING, other errors fail as before """
    def setUp(self):
        p = mock.patch.object(ax25Port_KISS.time, 'sleep')
        p.start()
        self.addCleanup(p.stop)
        for name, value in (('is_macos', True), ('is_linux', False)):
            p = mock.patch.object(ax25Port_KISS, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def _open(self, port, opener):
        with mock.patch.object(ax25Port_KISS.serial, 'Serial', side_effect=opener):
            KISSSerial.init(port)
        return port.device

    def test_no_modem_lines_opens_with_warning(self):
        port = _port(STORED)
        with self.assertLogs(ax25Port_KISS.logger, 'WARNING') as logs:
            dev = self._open(port, NoModemLines)
        self.assertTrue(port.device_is_running)
        self.assertIs(port.device, dev)
        self.assertEqual(dev.lines, {'xonxoff': True})
        self.assertTrue(any('no DTR/RTS line' in line for line in logs.output), logs.output)

    def test_other_line_error_still_fails_the_open(self):
        for code in (errno.EIO, errno.ENXIO, None):
            class Gone(LineSerial):
                fail_on = 'dtr'
                fail_errno = code
            with self.subTest(errno=code):
                port = _port(STORED)
                with mock.patch.object(KISSSerial, '_init_failed'):
                    with self.assertRaises(AX25DeviceFAIL):
                        self._open(port, Gone)
                self.assertIsNone(port.device)
                self.assertFalse(port.device_is_running)


try:
    import serial as _pyserial  # noqa: F401
    HAS_SERIAL = True
except ImportError:
    HAS_SERIAL = False


@unittest.skipUnless(HAS_SERIAL and hasattr(os, 'openpty'), 'needs pyserial and a pty')
class TestPtyWithLines(unittest.TestCase):
    """ R82 Mac on every system: a real pty with the lines applied (what macOS always does) still gets the
        KISS parameters (before: open failed with ENOTTY, nothing arrived - test_kiss_params_wire red on the Mac) """
    def test_kiss_params_arrive(self):
        from tests.test_kiss_params_wire import make_port, param_cmds, port_cfg
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        path = os.ttyname(slave)
        os.close(slave)
        buf = bytearray()
        with mock.patch.object(ax25Port_KISS, 'is_macos', return_value=True):
            port = make_port(KISSSerial, port_cfg('KISSSER', (path, 9600), parm_kiss_channel=1))
            self.addCleanup(port.close_device)
            end = time.monotonic() + 5
            while time.monotonic() < end and len(param_cmds(buf)) < 5:
                if select.select([master], [], [], 0.05)[0]:
                    try:
                        buf += os.read(master, 4096)
                    except OSError:
                        break
        self.assertTrue(port.device_is_running)
        self.assertEqual([cmd for _n, cmd, _v in param_cmds(buf)], [1, 2, 3, 4, 5])


if __name__ == '__main__':
    unittest.main()
