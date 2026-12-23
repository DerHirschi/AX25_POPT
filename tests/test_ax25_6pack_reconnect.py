"""
U7-1 (before 6PACK is offered in the port settings): device restart of the 6PACK port (X3b, DeviceReopenMixin) with
the real constructor and the real port loop in a thread. The serial device is a stable name (a link, like
/dev/serial/by-id/...) pointing at a pseudo terminal; the test pulls the adapter (closes the pty) and plugs a new
one in (the link points at a new pty). Before, a read error counted as "no data" and the port read the dead line
forever; a write error reinitialised once and then closed the port for good. Backoff 0.05 s (patched).
"""
import logging
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RUNNING, DEVICE_RECONNECTING
from device_fakes import make_port, port_cfg, wait_for

try:
    import serial   # noqa: F401
    HAVE_SERIAL = True
except ImportError:
    HAVE_SERIAL = False

HAS_PTY = hasattr(os, 'openpty') and sys.platform != 'win32'


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class _Adapter:
    """ a USB serial adapter with a 6PACK TNC behind it: plug() makes a new pty and points the link at it """

    def __init__(self, link):
        self.link = link
        self.master = None

    def plug(self):
        self.master, slave = os.openpty()
        os.set_blocking(self.master, False)
        name = os.ttyname(slave)
        os.close(slave)
        tmp = self.link + '.new'
        os.symlink(name, tmp)
        os.replace(tmp, self.link)

    def unplug(self):
        if self.master is not None:
            os.close(self.master)
            self.master = None

    def read(self) -> bytes:
        try:
            return os.read(self.master, 4096)
        except (BlockingIOError, OSError):
            return b''

    def write(self, data: bytes):
        os.write(self.master, data)


@unittest.skipUnless(HAVE_SERIAL and HAS_PTY, 'needs pyserial and a pty (Linux/macOS)')
class TestSixPackRestart(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (0.05,))
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.adapter = _Adapter(os.path.join(tmp.name, 'tnc'))
        self.addCleanup(self.adapter.unplug)

    def make(self, **cfg):
        from ax25.ax25_ports.ax25Port_6PACK import SixPackSerial
        return make_port(SixPackSerial, port_cfg(7, '6PACK', (self.adapter.link, 19200), parm_kiss_Pers=255,
                                                 **cfg))

    def start(self, port):
        thread = threading.Thread(target=port.port_tasker, daemon=True)
        thread.start()

        def stop():
            port.close()
            thread.join(3)
        self.addCleanup(stop)
        return thread

    def ring_set_up(self) -> bool:
        seen = bytearray()

        def got():
            seen.extend(self.adapter.read())
            return b'\xe8' in seen
        return wait_for(got, 3)

    def test_pulled_adapter_restarts(self):
        self.adapter.plug()
        port = self.make()
        self.assertTrue(port.device_is_running)
        self.start(port)
        self.assertTrue(self.ring_set_up())
        self.adapter.write(b'\xe9\x80')                                  # 1 TNC, DCD off
        self.assertTrue(wait_for(lambda: port.sixpack_snapshot()['synced'], 3))

        self.adapter.unplug()                                            # adapter pulled
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RECONNECTING, 3))
        self.adapter.plug()                                              # plugged in again
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 3))
        self.assertTrue(self.ring_set_up())                              # ring set up again on the new line
        self.adapter.write(b'\xe9\x80')
        self.assertTrue(wait_for(lambda: port.sixpack_snapshot()['synced'], 3))
        self.assertGreaterEqual(port.device_status()['retries'], 1)

    def test_start_without_adapter_waits_for_it(self):
        """ U2c B1: the adapter is plugged in after PoPT started - the port starts in the backoff """
        port = self.make()
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        self.start(port)
        self.adapter.plug()
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 3))
        self.assertTrue(self.ring_set_up())

    def test_reconnect_off_port_fails(self):
        self.adapter.plug()
        port = self.make(parm_dev_reconnect=False)
        thread = self.start(port)
        self.assertTrue(self.ring_set_up())
        self.adapter.unplug()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertFalse(port.device_is_running)


if __name__ == '__main__':
    unittest.main()
