"""Fehlerjagd R42 F1 (DEV-TNC, real terminal program 'screen' on pi1): a PTY client that sets exclusive mode
(TIOCEXCL) and dies without clearing it left the slave locked while the emulator held the master: every new
client got EBUSY until the port was restarted. Now the transport sees the lock when no client is there and
makes a new PTY pair behind the link. Counter checks: a normal close keeps the PTY (same name, no renewal).
"""
import fcntl
import os
import shutil
import tempfile
import termios
import time
import unittest

from ax25.ax25_ports.tnc_emu import transport as tr
from ax25.ax25_ports.tnc_emu.transport import PtyTransport


@unittest.skipUnless(hasattr(os, 'openpty') and hasattr(termios, 'TIOCEXCL'), 'no PTY/TIOCEXCL here')
class TestPtyExclusive(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.link = os.path.join(self.tmp, 'ttyPOPT0')
        self.t = PtyTransport({'pty_link': self.link})
        self.t.open()
        self.old_check = getattr(tr, 'PTY_EXCL_CHECK_S', 2.0)
        tr.PTY_EXCL_CHECK_S = 0.05

    def tearDown(self):
        tr.PTY_EXCL_CHECK_S = self.old_check
        self.t.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def client(self, exclusive):
        fd = os.open(self.link, os.O_RDWR | os.O_NOCTTY)
        if exclusive:
            fcntl.ioctl(fd, termios.TIOCEXCL)
        os.write(fd, b'\r')
        self.poll_until(lambda: self.t.connected)
        return fd

    def poll_until(self, cond, limit=3.0):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            self.t.poll(0.02)
            if cond():
                return True
        self.fail('condition not reached')

    def test_dead_exclusive_client_does_not_lock_the_port(self):
        fd = self.client(exclusive=True)
        os.close(fd)                                    # dies without TIOCNXCL
        self.poll_until(lambda: not self.t.connected)
        for _ in range(15):
            self.t.poll(0.02)
        fd = os.open(self.link, os.O_RDWR | os.O_NOCTTY)        # the next client gets in (old code: EBUSY)
        os.close(fd)
        self.assertEqual(getattr(self.t, 'renewed', 0), 1)       # the kernel may give the same pts number
        self.assertEqual(os.path.realpath(self.link), os.path.realpath(self.t.slave_name))
        self.assertEqual(os.stat(self.t.slave_name).st_mode & 0o777, 0o600)
        fd = os.open(self.link, os.O_RDWR | os.O_NOCTTY)        # the next client gets in
        os.write(fd, b'hello')
        got = b''
        end = time.monotonic() + 3
        while len(got) < 5 and time.monotonic() < end:
            got += self.t.poll(0.02)
        self.assertEqual(got, b'hello')
        os.close(fd)

    def test_normal_close_keeps_the_pty(self):
        fd = self.client(exclusive=False)
        old = self.t.slave_name
        os.close(fd)
        self.poll_until(lambda: not self.t.connected)
        for _ in range(10):
            self.t.poll(0.02)
        self.assertEqual((self.t.slave_name, getattr(self.t, 'renewed', 0)), (old, 0))
        os.close(os.open(old, os.O_RDWR | os.O_NOCTTY))

    def test_exclusive_client_still_there_is_kept(self):
        fd = self.client(exclusive=True)
        old = self.t.slave_name
        for _ in range(10):
            self.t.poll(0.02)
        self.assertEqual((self.t.slave_name, getattr(self.t, 'renewed', 0), self.t.connected), (old, 0, True))
        os.close(fd)


if __name__ == '__main__':
    unittest.main()
