"""
6PACK port end to end over a real serial line (U7-1, before the port type is offered in the settings): the driver
SixPackSerial opens a pseudo terminal through pyserial (the same path as /dev/ttyUSB0), the test plays the TNC on
the other end - ring setup, DCD, a received frame, our transmission and the TX counter that ends it. The unit
tests (test_ax25_6pack.py) use a fake serial object; this one also covers termios raw mode, the read timeout and
the byte flow of the real device path. No hardware: Linux/macOS pty only.
"""
import logging
import os
import select
import time
import unittest

from ax25.ax25_l2.ax25_6pack import SixPackDecoder, encode_sixpack_frame, EV_FRAME, EV_PRIO

try:
    import serial   # noqa: F401  (the driver needs pyserial)
    HAVE_SERIAL = True
except ImportError:
    HAVE_SERIAL = False

AX25 = bytes(ord(c) << 1 for c in 'MD1ABC') + b'\xe0' + bytes(ord(c) << 1 for c in 'MD2XYZ') + b'\x61\x3f'
AX25_I = AX25[:-1] + b'\x00\xf0' + b'hallo \xc0\xdb\x40\x80 welt' * 8      # bytes of every 6PACK class


def setUpModule():
    logging.disable(logging.WARNING)


def tearDownModule():
    logging.disable(logging.NOTSET)


class Frame:
    def __init__(self, data):
        self.data_bytes = data


@unittest.skipUnless(HAVE_SERIAL and hasattr(os, 'openpty'), 'needs pyserial and a pty')
class TestSixPackOverPty(unittest.TestCase):
    def setUp(self):
        from ax25.ax25_ports.ax25Port_6PACK import SixPackSerial
        self.master, slave = os.openpty()
        self.addCleanup(os.close, self.master)
        name = os.ttyname(slave)
        os.close(slave)                     # pyserial opens the slave by name, like a real device
        port = object.__new__(SixPackSerial)
        port.port_id = 0
        port._logTag = ''
        port._port_param = (name, 19200)
        port._port_cfg = dict(parm_kiss_TXD=25, parm_kiss_Pers=255, parm_kiss_Slot=1)
        port.tnc_channel = 0
        port.tnc_protocol = None             # as AX25Port.__init__ (no KISS object)
        port.device = None
        port.device_is_running = False
        port._loop_is_running = True
        self.done = []
        port._dama_m_tx_done = lambda: self.done.append(time.monotonic())
        port._init_sixpack()
        port.init()                         # the real _open_serial: serial.Serial(name, 19200, ...)
        self.addCleanup(port.close_device)
        self.port = port
        self.dec = SixPackDecoder()

    # ---- the TNC side
    def tnc_read(self, wait=0.3) -> bytes:
        out = bytearray()
        end = time.monotonic() + wait
        while time.monotonic() < end:
            ready, _, _ = select.select([self.master], [], [], 0.02)
            if ready:
                out += os.read(self.master, 4096)
            elif out:
                break
        return bytes(out)

    def tnc_write(self, data: bytes):
        os.write(self.master, data)

    def run_port(self, until, wait=1.0):
        """ the port loop: _rx() until the condition holds; returns the received buffers """
        got = []
        end = time.monotonic() + wait
        while time.monotonic() < end:
            buf = self.port._rx()
            if buf is not None:
                got.append(buf)
            if until(got):
                break
        return got

    def frames(self, data: bytes):
        return [ev for ev in self.dec.feed(data) if ev[0] == EV_FRAME]

    # ---- tests
    def test_open_rx_tx_and_tx_counter(self):
        self.assertTrue(self.port.device_is_running)
        self.assertEqual(self.tnc_read(), b'\x60\xe8')                   # LEDs off, ring setup (address 0)
        self.tnc_write(b'\xe9\x80' + encode_sixpack_frame(AX25, 0, 30))  # 1 TNC, DCD off, a frame heard
        got = self.run_port(lambda g: g)
        self.assertEqual([(b.raw_data, b.tnc_channel) for b in got], [(AX25, 0)])
        snap = self.port.sixpack_snapshot()
        self.assertTrue(snap['synced'])
        self.assertEqual(snap['tnc_count'], 1)

        self.tnc_read()
        self.port._tx_device(Frame(AX25_I), 0)
        line = self.tnc_read()
        prio = [ev for ev in self.dec.feed(line) if ev[0] == EV_PRIO]
        self.dec.reset()
        self.assertEqual(self.frames(line), [(EV_FRAME, 0, 25, AX25_I, 'spec')])
        self.assertTrue(prio, 'no TX command before the frame')
        self.assertTrue(self.port.channel_busy())                        # our PTT until the TNC counts it

        self.tnc_write(b'\xa0')                                          # TX counter + 1: sent
        self.run_port(lambda g: self.done)
        self.assertEqual(len(self.done), 1)
        self.assertFalse(self.port.channel_busy())

    def test_dcd_holds_tx_until_free(self):
        self.tnc_read()
        self.tnc_write(b'\xe9\x88')                                      # 1 TNC, DCD on
        self.run_port(lambda g: self.port.sixpack_snapshot()['dcd'])
        self.tnc_read()
        self.port._tx_device(Frame(AX25), 0)
        self.assertEqual(self.frames(self.tnc_read(0.15)), [])           # carrier: nothing on the line
        self.tnc_write(b'\x80')                                          # DCD off
        line = bytearray()
        end = time.monotonic() + 1.0
        while time.monotonic() < end and not self.frames(bytes(line)):
            self.port._rx()
            line += self.tnc_read(0.05)
        self.dec.reset()
        self.assertEqual(self.frames(bytes(line)), [(EV_FRAME, 0, 25, AX25, 'spec')])

    def test_hang_up_then_restart_on_the_line(self):
        """ U7-1/X3b: the line goes away (pty hang-up like a pulled USB adapter) -> device loss; the restart of
            the port thread opens the device again and sets the ring up again """
        from ax25.ax25Error import AX25DeviceERROR
        self.tnc_read()
        os.close(self.master)
        self.master, slave = os.openpty()
        new_name = os.ttyname(slave)
        os.close(slave)
        with self.assertRaises(AX25DeviceERROR):
            for _ in range(50):
                self.port._rx()
        self.port._port_param = (new_name, 19200)       # the same adapter, here with a new pty name
        self.port._device_reopen()
        self.assertTrue(self.port.device_is_running)
        self.assertEqual(self.tnc_read(), b'\x60\xe8')
        self.tnc_write(b'\xe9\x80' + encode_sixpack_frame(AX25, 0, 30))
        got = self.run_port(lambda g: g)
        self.assertEqual([b.raw_data for b in got], [AX25])

    def test_long_frame_split_on_the_line(self):
        """ the TNC delivers the frame in pieces (19200 Bd, read timeout 20 ms): one frame, not garbage """
        self.tnc_read()
        raw = b'\xe9\x80' + encode_sixpack_frame(AX25_I, 0, 30)
        got = []
        for i in range(0, len(raw), 7):
            self.tnc_write(raw[i:i + 7])
            buf = self.port._rx()
            if buf is not None:
                got.append(buf)
            time.sleep(0.005)
        got += self.run_port(lambda g: g or got, wait=0.5)
        self.assertEqual([b.raw_data for b in got], [AX25_I])
        self.assertEqual(self.port.sixpack_snapshot()['stats']['bad'], 0)


if __name__ == '__main__':
    unittest.main()
