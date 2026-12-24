"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 3.7 and Koordination decision 5 (85d0e724d): NET/ROM
and routing interlinks are no exception - after 3 bundles of the peer's SABM without progress the 4th gets DISC.
A link is an interlink when the routing engine has set its handler (AX25Conn.set_l3_link, attribute l3_link; NET/ROM,
INP and FlexNet the same way). Its data are L3 frames (send_l3_frame, PID 0xCF); every reset is reported to the
handler (on_l3_link_reset); after the DISC the handler sees the link go (on_l3_link_down) and sets it up again with
its own link manager.
A real PoPT link (tests/test_ax25_fbb_live_2212 _Link, virtual clock). Calls: MD1AAA own node, MD1BBB the neighbour.
"""
import unittest

from ax25.ax25_l3 import ax25Connection
from tests.test_proto_r53_peer_reset_bundle import _Base, bundle
from tests.test_proto_r53_peer_reset_burst import (BUNDLE_EVERY, BUNDLES_MAX, flags, i_frames, mk,  # noqa: F401
                                                   sabm, setUpModule, tearDownModule, up)


class Handler:
    """ stand-in of the routing link handler: records the calls of the link """

    def __init__(self):
        self.calls = []

    def on_l3_frame(self, conn, pid, data):
        self.calls.append(('frame', pid))

    def on_l3_link_up(self, conn):
        self.calls.append(('up',))

    def on_l3_link_down(self, conn):
        self.calls.append(('down',))

    def on_l3_link_reset(self, conn):
        self.calls.append(('reset',))

    def count(self, name):
        return sum(1 for c in self.calls if c[0] == name)


class TestInterlink(_Base):

    def interlink(self, frames=30):
        link = up(self)
        handler = Handler()
        link.c.set_l3_link(handler)
        self.assertIs(link.c.l3_link, handler)
        for i in range(frames):
            self.assertTrue(link.c.send_l3_frame(bytes([i]) * 200, 0xCF))
        link.after(0.3)
        self.assertEqual(len(i_frames(link)), 7)
        return link, handler

    def test_disc_at_the_fourth_bundle(self):
        self.logs_on()
        link, handler = self.interlink()
        t = 10.0
        for b in range(BUNDLES_MAX):
            self.assertEqual(bundle(link, t), [['UA']] * 3, b)
            t += BUNDLE_EVERY
        # spec 2a: the 2nd and 3rd SABM of a bundle are repeats (UA only), not reported
        self.assertEqual(handler.count('reset'), BUNDLES_MAX, 'every reset reported to the node')
        n = len(link.out)
        with self.assertLogs(ax25Connection.logger, 'WARNING') as cm:
            link.at(t, sabm())
        self.assertIn('peer resets without progress', cm.output[-1])
        self.assert_disc(link, n)
        self.assertEqual(handler.count('reset'), BUNDLES_MAX, 'the DISC is no reset')

    def test_careful_restart_on_the_interlink(self):
        link, _handler = self.interlink()
        n = len(link.out)
        link.after(1.0, [(0.0, sabm())])
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertTrue(link.out[n + 1][4])

    def test_node_sees_the_link_go(self):
        """ after the DISC the neighbour's UA ends the link: the connection is cleaned up (AX25Conn.conn_cleanup
            calls _l3_link_event(up=False) = the handler's on_l3_link_down; the SimConn records the cleanup
            only), the end cause stays for the routing log """
        link, handler = self.interlink()
        t = 10.0
        for _b in range(BUNDLES_MAX):
            bundle(link, t)
            t += BUNDLE_EVERY
        link.at(t, sabm())
        self.assertEqual(link.c.l3_state_id, 4)
        link.after(1.0, [(0.1, mk('UA', pf=True))])
        self.assertLess(link.c.l3_state_id, 4)
        self.assertIn('cleanup', link.c.events)
        self.assertEqual(link.c.l2_end_cause, 'peer resets without progress')
        self.assertEqual(handler.count('reset'), 3)          # one per bundle (spec 2a: repeats not)

    def test_idle_interlink_not_counted(self):
        """ an interlink with no L3 frame waiting (NET/ROM keeps quiet between broadcasts): never DISC """
        link = up(self)
        link.c.set_l3_link(Handler())
        t = 10.0
        for _b in range(2 * BUNDLES_MAX):
            self.assertEqual(bundle(link, t), [['UA']] * 3)
            t += BUNDLE_EVERY
        self.assertEqual(link.c.l3_state_id, 5)

    def test_progress_on_the_interlink_clears(self):
        link, _handler = self.interlink()
        t = 10.0
        for _b in range(BUNDLES_MAX):
            bundle(link, t)
            t += BUNDLE_EVERY
        link.after(1.0, [(0.1, mk('RR', nr=1, pf=True))])     # the neighbour acknowledges frame 0
        for _b in range(BUNDLES_MAX):
            self.assertEqual(bundle(link, t + 5.0), [['UA']] * 3)
            t += BUNDLE_EVERY
        self.assertEqual(link.c.l3_state_id, 5)


if __name__ == '__main__':
    unittest.main()
