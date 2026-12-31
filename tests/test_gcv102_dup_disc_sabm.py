"""
GCV-102 (Jagd R83 J83-4, rest of GCV-81, KOORDINATION>CORE-301): the peer sends its DISC twice (AXIP copy, AX-DUPE)
and a new SABM right after our UA. The ended link answers the copy with DM; while that DM waits in tx_buf_ctl (T2),
AX25Port._ended_link_gone left the SABM to the old object - the DM went out after the SABM, the peer read it as the
refusal of its connect. The trace (19:14, ws): the DM went out within 3 ms, before the new SABM, but reached the peer
after it had sent that SABM. Now (ax25_L3_StateTab.DISC_COPY_S) a copy of the DISC within 2 s after the DISC we
answered with UA gets no DM (a repeat after the peer's T1 still does), and a DM still waiting when a SABM comes is
dropped, the SABM builds the new connection (as GCV-81). A waiting UA keeps the old way. Forms mock of
tests/cli_states_harness.py (as the repro of the Testwache); counter-check with a
pause as before.
"""
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401
from ax25.ax25_ports.ax25Port import AX25Port
from cli_states_harness import PairCase, form_classes, BOX_CALL, NODE_CALL

DISC, SABM = 0x43, 0x2F


def frame(flag):
    return SimpleNamespace(ctl_byte=SimpleNamespace(flag=flag), addr_uid='MD1THA:MD2THB')


class _Conn:
    def __init__(self, waiting):
        self._link_ended = True
        self.l3_state_id = 1
        self.tx_buf_ctl = [frame(f) for f in waiting]
        self.cleaned = False
        self.cleanup_force = False

    def conn_cleanup(self):
        self.cleaned = True
        port.connections.pop('MD1THA:MD2THB', None)


port = SimpleNamespace(connections={})


class Rule(unittest.TestCase):
    def _gone(self, waiting, flag='SABM'):
        conn = _Conn(waiting)
        port.connections['MD1THA:MD2THB'] = conn
        return AX25Port._ended_link_gone(port, conn, frame(flag)), conn

    def test_waiting_dm_is_dropped(self):
        for flag in ('SABM', 'SABME'):
            gone, conn = self._gone(['DM'], flag)
            self.assertTrue(gone)
            self.assertEqual((conn.tx_buf_ctl, conn.cleaned), ([], True))

    def test_two_dms(self):
        self.assertTrue(self._gone(['DM', 'DM'])[0])

    def test_waiting_ua_keeps_the_old_way(self):
        """ counter-check (GCV-81): the UA of the DISC still waits - the frame goes to the object """
        for waiting in (['UA'], ['UA', 'DM'], ['DM', 'UA']):
            gone, conn = self._gone(waiting)
            self.assertFalse(gone)
            self.assertFalse(conn.cleaned)
            self.assertEqual(len(conn.tx_buf_ctl), len(waiting))

    def test_other_frames_untouched(self):
        gone, conn = self._gone(['DM'], 'I')
        self.assertFalse(gone)
        self.assertEqual(len(conn.tx_buf_ctl), 1)


class _Dupe(PairCase):
    USERS = {'MD1THA': {}, 'MD1THB': {}, 'MD1THC': {}, 'MD1THD': {}, 'MD1THE': {}, 'MD1THF': {}}

    def _dup_disc(self, call, dest):
        s = self.pair.connect(call, dest)
        s.cmd('OP')
        lk = s.link.lk
        with lk.cv:
            lk.state = 'disc'
            lk.txq.clear()
            lk._tx(DISC | 0x10, True)
            lk._tx(DISC | 0x10, True)          # the AXIP copy
            lk.t1_at = time.monotonic() + lk.t1
            self.assertTrue(lk.cv.wait_for(lambda: lk.state == 'closed', 15), lk.events)
        return s, lk

    def test_the_copy_gets_no_dm(self):
        _s, lk = self._dup_disc('MD1THE', BOX_CALL)
        start = time.monotonic()
        self.assertFalse(lk.wait_event('DM', start - 5, 1.0), lk.events)

    def test_a_late_repeat_gets_dm(self):
        """ counter-check: a DISC after the copy window (the peer's T1 repeat) is answered with DM as before """
        _s, lk = self._dup_disc('MD1THF', NODE_CALL)
        time.sleep(2.5)
        with lk.cv:
            at = time.monotonic()
            lk._tx(DISC | 0x10, True)
        self.assertTrue(lk.wait_event('DM', at, 5.0), lk.events)

    def _dup_disc_then_connect(self, call, dest, pause=0.0):
        s = self.pair.connect(call, dest)
        s.cmd('OP')
        lk = s.link.lk
        with lk.cv:
            lk.state = 'disc'
            lk.txq.clear()
            lk._tx(DISC | 0x10, True)
            lk._tx(DISC | 0x10, True)          # the AXIP copy
            lk.t1_at = time.monotonic() + lk.t1
            ok = lk.cv.wait_for(lambda: lk.state == 'closed', 15)
        self.assertTrue(ok, lk.events)
        s.wait_gone()
        time.sleep(pause)
        s2 = self.pair.connect(call, dest)      # its C text and prompt, or AssertionError
        s2.cmd('OP')
        s2.disc()

    def test_dup_disc_box(self):
        self._dup_disc_then_connect('MD1THA', BOX_CALL)

    def test_dup_disc_node(self):
        self._dup_disc_then_connect('MD1THB', NODE_CALL)

    def test_dup_disc_box_pause(self):
        """ counter-check: with a pause as before """
        self._dup_disc_then_connect('MD1THC', BOX_CALL, pause=1.5)

    def test_dup_disc_node_pause(self):
        self._dup_disc_then_connect('MD1THD', NODE_CALL, pause=1.5)


globals().update(form_classes(_Dupe, forms=('mock',)))

if __name__ == '__main__':
    unittest.main()
