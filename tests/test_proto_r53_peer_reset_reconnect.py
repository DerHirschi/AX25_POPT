"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 2-4: what is NOT a peer reset keeps the full window.
- the peer ends the link (DISC) and calls again (SABM): a new link, no careful restart, no count from the old one
  (through the real AX25Port of tests/node_e2e_sim.py: the port makes the new link object);
- a single peer reset answered at once: only the first frame goes alone, then the full window, MaxFrame unchanged;
- our own call (outgoing link) and our own link reset (FRMR -> SABM, state 2; spec 4): full window, no P, no count.
Calls: MD1AAA own / caller, MD1BBB the peer; MD2DIG the PoPT station of node_e2e_sim.
"""
import unittest
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from tests.test_ax25_fbb_live_2212 import ME, PEER
from tests.test_ax25_l2_two_station_sim import SimConn
from tests.test_proto_r53_peer_reset_bundle import _Base, bundle
from tests.test_proto_r53_peer_reset_burst import (BAUD, BUNDLE_EVERY, BUNDLES_MAX, Link, flags,  # noqa: F401
                                                   i_frames, loaded, mk, reset, sabm, setUpModule, tearDownModule)


class TestReconnectRealPort(unittest.TestCase):

    def _frame(self, kind, nr=None):
        from node_e2e_sim import CALL_A, STATION
        f = AX25Frame(dict(from_call_str=CALL_A, to_call_str=STATION, via_calls=[]))
        getattr(f.ctl_byte, kind + 'cByte')()
        f.ctl_byte.pf, f.ctl_byte.cmd = True, nr is None
        if nr is not None:
            f.ctl_byte.nr = nr
        f.encode_ax25frame()
        return bytes(f.data_bytes)

    def test_disc_and_new_sabm_is_a_new_link(self):
        from node_e2e_sim import NodeSim
        from portgroup_sim import decode
        sim = NodeSim(mode='node', baud=BAUD, paclen=256, maxframe=7)
        self.addCleanup(sim.close)
        self.assertTrue(sim.run_until(sim.a_up, max_s=60))
        sim.run_for(5)
        port = sim.ports[0]
        old = next(iter(port.connections.values()))
        sim.a.closed = True
        sent = []
        patcher = mock.patch.object(port, 'tx', side_effect=lambda frame: sent.append(frame))
        patcher.start()
        self.addCleanup(patcher.stop)
        old.send_data(b'x' * 256 * 12)
        sim.run_for(4)
        port.rx_handler(decode(self._frame('SABM')))         # a peer reset: careful restart on the old link
        sim.run_for(2)
        self.assertEqual(old.k_max(), 1)
        port.rx_handler(decode(self._frame('DISC')))         # the peer ends the link ...
        sim.run_for(5)
        self.assertNotIn(old, list(port.connections.values()), 'the old link is gone')
        n = len(sent)
        port.rx_handler(decode(self._frame('SABM')))         # ... and calls again
        sim.run_for(0.5)
        new = next(iter(port.connections.values()))
        self.assertIsNot(new, old)
        self.assertEqual([f.ctl_byte.flag for f in sent[n:n + 1]], ['UA'])
        new.parm_MaxFrame = 7
        self.assertEqual(new.k_max(), 7, 'a new link: no careful restart')
        self.assertFalse(new.__dict__.get('_peer_reset_slow', False))
        new.send_data(b'y' * 256 * 12)
        sim.run_for(3)
        first = [f for f in sent[n:] if f.ctl_byte.flag == 'I']
        self.assertTrue(first)
        self.assertFalse(any(f.ctl_byte.pf for f in first), 'no P on a new link')
        m = len(sent)
        port.rx_handler(decode(self._frame('RR', nr=new.vs)))  # all acknowledged: modulo 8 sends the next block
        sim.run_for(3)
        frames = [f for f in sent[m:] if f.ctl_byte.flag == 'I']
        self.assertEqual(len(frames), 7, 'the full window')
        self.assertFalse(any(f.ctl_byte.pf for f in frames))


class TestSingleResetAnsweredAtOnce(unittest.TestCase):

    def test_only_the_first_frame_alone(self):
        link, k = loaded(self)
        n = reset(link)
        link.after(1.0, [(0.1, mk('RR', nr=1, pf=True))])
        out = i_frames(link, n)
        self.assertEqual([o[2] for o in out], list(range(0, k + 1)))
        self.assertEqual([o[4] for o in out], [True] + [False] * k)
        self.assertEqual(link.c.parm_MaxFrame, 7)
        # and the next round the same as before the reset
        m = len(link.out)
        link.after(1.0, [(0.1, mk('RR', nr=link.c.vs, pf=False))])
        self.assertEqual(len(i_frames(link, m)), k)


class TestOwnCall(unittest.TestCase):
    """ spec 4 / task: the outgoing link (we call) is not touched """

    def test_outgoing_link_full_window(self):
        link = Link(port_typ='KISSSER', baud=BAUD, vias=0, paclen=256)
        self.addCleanup(link.stop)
        c = SimConn(ME, PEER, incoming=False, baud=BAUD, paclen=256, maxframe=7)
        c.own_port = link.c.own_port
        c.via_calls = []
        c._parm_Kiss_TXD, c._parm_Kiss_Tail = 0, 0
        c._port_cfg['parm_T1_jitter'] = 0
        c.calc_irtt()
        link.c = c
        c.send_connect()
        c.set_T1()
        link.after(0.2)
        self.assertEqual(flags(link)[:1], ['SABM'])
        link.after(0.5, [(0.1, mk('UA', pf=True))])
        self.assertEqual(c.l3_state_id, 5)
        c.tx_raw += b'x' * 256 * 20
        n = len(link.out)
        link.after(0.5)
        out = i_frames(link, n)
        self.assertEqual(len(out), 7)
        self.assertFalse(any(o[4] for o in out))


class TestOwnLinkReset(_Base):
    """ spec 4: own link reset (FRMR from the peer: our SABM, state 2, the peer's UA) - not counted, no careful
        restart """

    def own_reset(self, link):
        m = len(link.out)
        link.after(0.5, [(0.1, mk('FRMR', pf=True))])
        self.assertEqual(link.c.l3_state_id, 2)
        self.assertIn('SABM', flags(link, m))
        n = len(link.out)
        link.after(1.0, [(0.1, mk('UA', pf=True))])
        return n

    def test_full_window_after_our_reset(self):
        link, k = loaded(self)
        n = self.own_reset(link)
        self.assertEqual(link.c.l3_state_id, 5)
        out = i_frames(link, n)
        self.assertEqual(len(out), k)
        self.assertFalse(any(o[4] for o in out))

    def test_not_counted(self):
        """ 3 bundles of the peer, then own resets: they do not make a fourth bundle; the next SABM of the peer
            does (it is the fourth bundle) """
        link, _k = loaded(self)
        t = 10.0
        for _b in range(BUNDLES_MAX - 1):
            bundle(link, t)
            t += BUNDLE_EVERY
        self.own_reset(link)
        self.assertEqual(link.c.l3_state_id, 5)
        bundle(link, t + 60.0)                  # bundle 3
        self.assertEqual(link.c.l3_state_id, 5)
        n = len(link.out)
        link.at(t + 60.0 + BUNDLE_EVERY, sabm())
        self.assert_disc(link, n)


if __name__ == '__main__':
    unittest.main()
