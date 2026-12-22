"""
DEV-FileTransfer (R43, AX25>FILETRANSFER-11): the file transfer holds the peer with its own busy reason 'ft'
(doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 3.1, 9; core DEV-AX25 673c29c4) and no longer with set_RNR/unset_RNR.
Before, FT read 'connection.is_RNR' as 'our RNR': while the channel courtesy held the peer, FT did not set its
own, and the end of the courtesy sent RR in the middle of the FT pause.
- ReasonConn: the core's busy reasons on the loopback link (RNR with the first reason, RR when the last goes);
- the old core (FakeFtConn, one flag) keeps its behaviour: tests/test_ft_pause.py, test_ft_didadit.py;
- a transport without RNR (NET/ROM L4 circuit: no set_RNR) gets nothing and does not fail;
- with the core of R43: the real link (tests/test_ax25_fbb_live_2212._Link).
Calls MD<n>xxx as in ft_loopback.
"""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import ft_loopback
from ft_loopback import FakeFtConn, FtLoopback, ft_env

from ax25.ax25_ft.ax25FileTransfer import FT_BUSY, FileTransport

DATA = bytes((i * 13 + 1) & 0xFF for i in range(6000))


class ReasonConn(FakeFtConn):
    """ busy reasons as ax25Connection (R43): set_RNR/unset_RNR are the reason 'user' (GUI button) """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.reasons = set()
        self.sent_s = []            # 'RNR' / 'RR' that the link would send

    def busy_reasons(self) -> tuple:
        return tuple(sorted(self.reasons))

    def set_busy(self, reason: str, on: bool):
        if on and reason not in self.reasons:
            self.reasons.add(reason)
            if not self.is_RNR:
                self.is_RNR = True
                self.sent_s.append('RNR')
        elif not on and reason in self.reasons:
            self.reasons.discard(reason)
            if not self.reasons and self.is_RNR:
                self.is_RNR = False
                self.sent_s.append('RR')

    def set_RNR(self):
        self.set_busy('user', True)

    def unset_RNR(self):
        self.set_busy('user', False)


class NoRnrConn(FakeFtConn):
    """ a transport without RNR (NET/ROM L4 session: is_RNR only, no set_RNR/unset_RNR) """
    set_RNR = None
    unset_RNR = None


class _Base(unittest.TestCase):
    conn_class = ReasonConn

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_rnr_reason_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)
        self.env = ft_env(self.dl)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)
        self.addCleanup(shutil.rmtree, self.base, True)

    def loopback(self) -> FtLoopback:
        with mock.patch.object(ft_loopback, 'FakeFtConn', self.conn_class):
            lb = FtLoopback(pac_len=64, link_frames=1)
        lb.start_tx(self.src, 'Yapp')
        return lb

    @staticmethod
    def rx_running(lb) -> FileTransport:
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


class TestPauseReason(_Base):
    def test_pause_is_the_reason_ft(self):
        lb = self.loopback()
        rx = self.rx_running(lb)
        rx.request_pause()
        self.steps(lb, 1)
        self.assertEqual(lb.rx.busy_reasons(), (FT_BUSY,))
        self.assertEqual(lb.rx.sent_s, ['RNR'])
        rx.request_pause()                  # resume
        self.steps(lb, 1)
        self.assertEqual(lb.rx.busy_reasons(), ())
        self.assertEqual(lb.rx.sent_s, ['RNR', 'RR'])
        self.assertTrue(lb.run(20000))
        self.assertFalse(rx.e)

    def test_courtesy_end_keeps_the_pause(self):
        """ the bug: courtesy first, FT pause, the courtesy ends -> RR in the middle of the pause """
        lb = self.loopback()
        rx = self.rx_running(lb)
        lb.rx.set_busy('courtesy', True)
        rx.request_pause()
        self.steps(lb, 1)
        self.assertIn(FT_BUSY, lb.rx.busy_reasons())
        lb.rx.set_busy('courtesy', False)
        self.steps(lb, 5)
        self.assertTrue(lb.rx.is_RNR)
        self.assertEqual(lb.rx.sent_s, ['RNR'])
        rx.request_pause()
        self.steps(lb, 1)
        self.assertEqual(lb.rx.sent_s, ['RNR', 'RR'])

    def test_resume_leaves_the_courtesy(self):
        lb = self.loopback()
        rx = self.rx_running(lb)
        rx.request_pause()
        self.steps(lb, 1)
        lb.rx.set_busy('courtesy', True)
        rx.request_pause()                  # resume: FT lets go, the courtesy still holds
        self.steps(lb, 1)
        self.assertEqual(lb.rx.busy_reasons(), ('courtesy',))
        self.assertTrue(lb.rx.is_RNR)

    def test_abort_releases_only_ft(self):
        lb = self.loopback()
        rx = self.rx_running(lb)
        lb.rx.set_RNR()                     # GUI button
        rx.request_pause()
        self.steps(lb, 1)
        self.assertEqual(lb.rx.busy_reasons(), (FT_BUSY, 'user'))
        rx.ft_abort()
        lb.rx.ft_obj = None
        self.assertEqual(lb.rx.busy_reasons(), ('user',))
        self.assertTrue(lb.rx.is_RNR)

    def test_end_of_the_transfer_releases_ft(self):
        lb = self.loopback()
        rx = self.rx_running(lb)
        rx.request_pause()
        self.steps(lb, 1)
        rx.request_abort()
        lb.run(20000)
        self.assertTrue(rx.done)
        self.assertEqual(lb.rx.busy_reasons(), ())


class TestSendPauseReason(_Base):
    """ ft_rnr: RX send pause param_wait """

    def arm(self, lb) -> FileTransport:
        rx = self.rx_running(lb)
        rx.param_wait = 5
        rx.can_rnr = True
        rx.last_tx = time.time() + 5
        return rx

    def test_courtesy_does_not_stop_ft_from_holding(self):
        """ before: is_RNR True (courtesy) -> FT did not set its own; the courtesy ended and RR went out """
        lb = self.loopback()
        rx = self.arm(lb)
        lb.rx.set_busy('courtesy', True)
        rx.ft_rnr()
        self.assertIn(FT_BUSY, lb.rx.busy_reasons())
        lb.rx.set_busy('courtesy', False)
        self.assertTrue(lb.rx.is_RNR)
        rx.last_tx = time.time() - 1
        rx.ft_rnr()
        self.assertEqual(lb.rx.busy_reasons(), ())
        self.assertFalse(lb.rx.is_RNR)

    def test_wait_over_keeps_the_button(self):
        """ before: the end of the send pause called unset_RNR and took the RNR of the GUI button away """
        lb = self.loopback()
        rx = self.arm(lb)
        lb.rx.set_RNR()
        rx.ft_rnr()
        self.assertEqual(lb.rx.busy_reasons(), (FT_BUSY, 'user'))
        rx.last_tx = time.time() - 1
        rx.ft_rnr()
        self.assertEqual(lb.rx.busy_reasons(), ('user',))

    def test_no_wait_takes_back_only_ft(self):
        lb = self.loopback()
        rx = self.arm(lb)
        lb.rx.set_busy('digi', True)
        rx.ft_rnr()
        rx.param_wait = 0
        rx.ft_rnr()
        self.assertEqual(lb.rx.busy_reasons(), ('digi',))


class TestTransportWithoutRnr(_Base):
    conn_class = NoRnrConn

    def test_pause_and_send_pause_do_not_fail(self):
        lb = self.loopback()
        rx = self.rx_running(lb)
        rx.request_pause()
        self.steps(lb, 1)
        self.assertTrue(rx.pause)
        self.assertFalse(lb.rx.is_RNR)
        rx.request_pause()
        self.steps(lb, 1)
        rx.param_wait, rx.can_rnr, rx.last_tx = 5, True, time.time() + 5
        rx.ft_rnr()
        self.assertFalse(lb.rx.is_RNR)
        rx._release_rnr()                   # end or abort
        self.assertFalse(rx._rnr_by_ft)
        self.assertFalse(lb.rx.is_RNR)


def _core_has_reasons() -> bool:
    from ax25.ax25_l3.ax25Connection import AX25Conn
    return callable(getattr(AX25Conn, 'set_busy', None))


@unittest.skipUnless(_core_has_reasons(), 'core before R43 (DEV-AX25 673c29c4): no busy reasons')
class TestRealLink(unittest.TestCase):
    """ the FT helpers on a real PoPT link with the core of R43 """

    def setUp(self):
        from tests import test_ax25_fbb_live_2212 as live
        live.setUpModule()
        self.addCleanup(live.tearDownModule)
        self.live = live
        link = live._Link()
        self.addCleanup(link.stop)
        link.run(0.01, [(0, live._frame('SABM', pf=True, cmd=True))])
        self.link = link
        ft = FileTransport.__new__(FileTransport)
        ft.connection = link.c
        ft._rnr_by_ft = False
        ft.can_rnr = False
        ft.log_prefix = lambda: 'test'
        self.ft = ft

    def flags(self):
        return [o[1] for o in self.link.out[1:]]       # after the UA

    def test_courtesy_end_sends_no_rr_while_ft_holds(self):
        c = self.link.c
        c.set_busy('courtesy', True)
        self.ft._ft_hold(True)
        self.link.run(0.2)
        self.assertEqual(self.flags(), ['RNR'])
        c.set_busy('courtesy', False)
        self.link.run(0.4)
        self.assertEqual(self.flags(), ['RNR'])
        self.assertEqual(c.busy_reasons(), (FT_BUSY,))
        self.ft._release_rnr()
        self.link.run(0.6)
        self.assertEqual(self.flags()[-1], 'RR')
        self.assertEqual(c.busy_reasons(), ())

    def test_release_leaves_the_button(self):
        c = self.link.c
        c.set_RNR()
        self.ft._ft_hold(True)
        self.ft._release_rnr()
        self.assertEqual(c.busy_reasons(), ('user',))
        self.assertTrue(c.is_RNR)


if __name__ == '__main__':
    unittest.main()
