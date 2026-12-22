"""
DEV-FileTransfer (R39, for PRIO 53 DX mode E6): pause with an origin (ft_set_pause(on, by), pause_by) and
three fixes of the existing pause:
- F-a: abort during an RX pause left the RNR of the pause on the link
- F-b: pausing an AutoBIN/Bin reception broke it (TX pause state 6 in the RX automaton, no RNR)
- F-c: param_wait (send pause W) was lost on resume
"""
import os
import shutil
import tempfile
import unittest

from ft_loopback import FtLoopback, ft_env

DATA = bytes((i * 13 + 1) & 0xFF for i in range(6000))


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_pause_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def received(self, name='src.bin'):
        with open(os.path.join(self.dl, name), 'rb') as fh:
            return fh.read()

    @staticmethod
    def rx_running(lb):
        """ step until the receiver has written some bytes; its FileTransport """
        for _ in range(2000):
            lb.step()
            ft = lb.rx.ft_obj
            if ft is not None and ft.rx_count > 0:
                return ft
        raise AssertionError('reception did not start')

    @staticmethod
    def steps(lb, n):
        for _ in range(n):
            lb.step()


class TestRxPause(_Base):
    def _pause_resume(self, proto, name):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            lb.start_tx(self.src, proto)
            rx = self.rx_running(lb)
            self.assertTrue(rx.get_ft_can_pause())
            rx.request_pause()
            self.steps(lb, 1)
            self.assertTrue(rx.pause)
            self.assertTrue(lb.rx.is_RNR)               # the receiver stops the sender
            self.steps(lb, 30)
            self.assertTrue(lb.rx.is_RNR)               # ft_rnr does not run in the pause
            rx.request_pause()                          # resume
            self.steps(lb, 1)
            self.assertFalse(rx.pause)
            self.assertFalse(lb.rx.is_RNR)
            self.assertTrue(lb.run(20000))
            self.assertFalse(rx.e)
        self.assertEqual(self.received(name), DATA)

    def test_autobin_rx_pause_and_resume(self):
        """ F-b: was state 6 (TX only) -> crone_mode e=True, the reception was broken """
        self._pause_resume('AutoBin', 'SRC.BIN')

    def test_yapp_rx_pause_and_resume(self):
        self._pause_resume('Yapp', 'src.bin')

    def test_abort_in_rx_pause_releases_rnr(self):
        """ F-a: abort without a further cron (end_connection: ft_abort, then ft_obj = None) left the RNR of
            the pause on the link; before, only ft_rnr in the next cron released it """
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            lb.start_tx(self.src, 'Yapp')
            rx = self.rx_running(lb)
            rx.request_pause()
            self.steps(lb, 1)
            self.assertTrue(lb.rx.is_RNR)
            rx.ft_abort()                   # as ax25Connection.end_connection
            lb.rx.ft_obj = None
            self.assertFalse(lb.rx.is_RNR)

    def test_abort_in_rx_pause_normal_way(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            lb.start_tx(self.src, 'Yapp')
            rx = self.rx_running(lb)
            rx.request_pause()
            self.steps(lb, 1)
            rx.request_abort()
            lb.run(20000)
            self.assertTrue(rx.done)
        self.assertFalse(lb.rx.is_RNR)

    def test_wait_kept_over_pause(self):
        """ F-c: param_wait was 0 after the resume """
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            lb.start_tx(self.src, 'Yapp')
            rx = self.rx_running(lb)
            rx.request_wait(2)
            self.steps(lb, 1)
            rx.request_pause()
            self.steps(lb, 1)
            self.assertEqual(rx.param_wait, 0)          # no RNR timing in the pause
            rx.request_pause()
            self.steps(lb, 1)
            self.assertEqual(rx.param_wait, 2)
            rx.request_pause()
            self.steps(lb, 1)
            rx.request_wait(5)                          # set while paused: applies on resume
            self.steps(lb, 1)
            rx.request_pause()
            self.steps(lb, 1)
            self.assertEqual(rx.param_wait, 5)
            rx.request_abort()
            lb.run(20000)


class TestOrigin(_Base):
    def test_dx_pause_and_resume(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            lb.start_tx(self.src, 'Yapp')
            rx = self.rx_running(lb)
            rx.request_set_pause(True, 'dx')
            self.steps(lb, 1)
            self.assertTrue(rx.pause)
            self.assertEqual(rx.pause_by, 'dx')
            self.assertTrue(lb.rx.is_RNR)
            rx.request_set_pause(True, 'user')          # already paused: stays a DX pause
            self.steps(lb, 1)
            self.assertEqual(rx.pause_by, 'dx')
            rx.request_set_pause(False, 'dx')
            self.steps(lb, 1)
            self.assertFalse(rx.pause)
            self.assertEqual(rx.pause_by, '')
            self.assertFalse(lb.rx.is_RNR)
            self.assertTrue(lb.run(20000))
        self.assertEqual(self.received(), DATA)

    def test_user_pause_stays_after_dx_end(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            lb.start_tx(self.src, 'Yapp')
            rx = self.rx_running(lb)
            rx.request_pause()                          # the operator (GUI/CLI toggle)
            self.steps(lb, 1)
            self.assertEqual(rx.pause_by, 'user')
            self.assertFalse(rx.ft_set_pause(True, 'dx'))
            self.assertFalse(rx.ft_set_pause(False, 'dx'))
            self.assertTrue(rx.pause)
            self.assertTrue(lb.rx.is_RNR)
            self.assertTrue(rx.ft_set_pause(False, 'user'))
            self.assertFalse(lb.rx.is_RNR)
            rx.request_abort()
            lb.run(20000)

    def test_operator_may_resume_dx_pause(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            lb.start_tx(self.src, 'Yapp')
            rx = self.rx_running(lb)
            self.assertTrue(rx.ft_set_pause(True, 'dx'))
            rx.request_pause()                          # toggle of the GUI button
            self.steps(lb, 1)
            self.assertFalse(rx.pause)
            self.assertFalse(lb.rx.is_RNR)
            rx.request_abort()
            lb.run(20000)

    def test_yapp_sender_cannot_pause(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            tx = lb.start_tx(self.src, 'Yapp')
            self.rx_running(lb)
            self.assertFalse(tx.ft_set_pause(True, 'dx'))   # runs on (no abort)
            self.assertFalse(tx.pause)
            self.assertTrue(lb.run(20000))
        self.assertEqual(self.received(), DATA)

    def test_autobin_sender_dx_pause(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            tx = lb.start_tx(self.src, 'AutoBin')
            self.rx_running(lb)
            self.assertTrue(tx.ft_set_pause(True, 'dx'))
            self.steps(lb, 5)
            sent = len(b''.join(f for c, f in lb.wire_log if c == 'MD1TX'))
            self.steps(lb, 40)
            self.assertEqual(len(b''.join(f for c, f in lb.wire_log if c == 'MD1TX')), sent)
            self.assertFalse(lb.tx.is_RNR)              # a sender does not set RNR
            self.assertTrue(tx.ft_set_pause(False, 'dx'))
            self.assertTrue(lb.run(20000))
        self.assertEqual(self.received('SRC.BIN'), DATA)

    def test_bad_origin_refused(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=1)
            lb.start_tx(self.src, 'Yapp')
            rx = self.rx_running(lb)
            self.assertFalse(rx.ft_set_pause(True, 'x'))
            self.assertFalse(rx.pause)
            rx.request_abort()
            lb.run(20000)


if __name__ == '__main__':
    unittest.main()
