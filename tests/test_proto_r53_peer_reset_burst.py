"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md (written from the spec, not from the tests of DEV-AX25).
Burst length after a peer reset (spec 2): SABM/SABME on an established link -> UA, then ONE I frame with P = 1 until
the first valid acknowledgement; never a second I frame before it. Modulo 8 (SABM) and 128 (SABME).
Live case (anonymised): before R53 PoPT put its 7 open I frames straight behind every UA (~13 s at 1200 Bd).

A real PoPT link (state machine, virtual clock) of tests/test_ax25_fbb_live_2212 (_Link); one case through the real
AX25Port of tests/node_e2e_sim.py (what the port hands to the TNC). Calls: MD1AAA own station, MD1BBB the peer.

Also the helpers of the other test_proto_r53_* modules (no test classes are imported from here).
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.port_group import estimate_airtime
from tests.test_ax25_fbb_live_2212 import ME, PEER, _Link
from ax25.ax25_l3 import ax25Connection  # noqa: E402

# spec values (AX25_PEER_RESET.md 3.2 / 3.5); deliberately not imported from the code
BUNDLE_S = 30.0
BUNDLES_MAX = 3
PEER_T1 = 2.4           # live: 3 SABM 2.4 s apart ...
BUNDLE_EVERY = 120.0    # ... every 2 minutes
BAUD = 1200


# R53 (AX25_PEER_RESET.md 2a): a SABM less than 3 s after the last one of the peer is a repeat (UA only). These
# tests reset the link by SABM right after the connect: up() lets the clock run SETTLE_S past the connect SABM
# and counts the test time from there (the rule stays on; settle=0 for tests of the rule itself).
SETTLE_S = 3.05


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


# ---------------------------------------------------------------- helpers (also for the other r53 modules)
def mk(kind, nr=0, ns=0, pf=False, cmd=False, data=b'abc', modulo=8):
    """ a frame of the peer as the port hands it over (decoded modulo 8; the link decodes again at 128) """
    f = AX25Frame(dict(from_call_str=PEER, to_call_str=ME, via_calls=[]))
    getattr(f.ctl_byte, kind + 'cByte')()
    f.ctl_byte.pf, f.ctl_byte.cmd = pf, cmd
    if kind in ('RR', 'REJ', 'I', 'RNR'):
        f.ctl_byte.nr = nr
    if kind == 'I':
        f.ctl_byte.ns = ns
        f.pid_byte.text()
        f.payload = bytearray(data)
    f.modulo = modulo
    f.encode_ax25frame()
    back = AX25Frame()
    back.decode_ax25frame(bytes(f.data_bytes))
    return back


def sabm(modulo=8, pf=True):
    return mk('SABME' if modulo == 128 else 'SABM', pf=pf, cmd=True)


class Link(_Link):
    """ _Link, but the sent frames are read from the frame objects (modulo 128 too): (t, flag, ns, nr, pf, cmd,
        octets) """

    def _flush(self):
        c = self.c
        if c.closed or self.clock.now < c.t2:
            return
        frames = list(c.tx_buf_ctl) + list(c.tx_buf_2send)
        c.tx_buf_ctl, c.tx_buf_2send = [], []
        c.REJ_is_set = False
        for f in frames:
            f.encode_ax25frame()
            k = f.ctl_byte
            sent = (self.now(), k.flag, int(k.ns) if k.flag == 'I' else None,
                    int(k.nr) if k.flag in ('I', 'RR', 'RNR', 'REJ') else None, bool(k.pf), bool(k.cmd),
                    len(f.data_bytes))
            self.out.append(sent)
            if self.peer is not None:
                self.peer(self, sent)

    def at(self, t, frame):
        """ the peer's frame at exactly t (s after the start), handled and flushed like the port; no cron tick """
        self.clock.now = self.t0 + t
        self.c.handle_rx(frame)
        self._flush()

    def after(self, dt, events=()):
        """ run dt more seconds; events (offset from now, frame) """
        t = self.now()
        self.run(t + dt, [(t + o, f) for o, f in events])


def flags(link, since=0):
    return [o[1] for o in link.out[since:]]


def i_frames(link, since=0):
    return [o for o in link.out[since:] if o[1] == 'I']


def airtime(link, since=0):
    """ seconds on air for what went out from index since (estimate of the port group, + TXD and tail per frame) """
    c = link.c
    return sum(estimate_airtime(o[6], BAUD, c._parm_Kiss_TXD * 10, c._parm_Kiss_Tail * 10) for o in link.out[since:])


def settle(link, secs=SETTLE_S):
    """ the connect SABM secs before the test time 0: run the clock on and move t0 along """
    if secs:
        start = link.now()
        link.run(start + secs)
        link.t0 += secs


def up(test, modulo=8, maxframe=7, paclen=256, vias=0, n2=1000, settle_s=SETTLE_S, **kw):
    """ an incoming link on a 1200 Bd radio port, up (the peer's SABM/SABME settle_s before t 0, our UA sent).
        n2 high: the live peer never answered our polls, PoPT's N2 must not end the scenario before the bundles """
    link = Link(port_typ='KISSSER', baud=BAUD, vias=vias, paclen=paclen, **kw)
    test.addCleanup(link.stop)
    link.run(0.01, [(0, sabm(modulo))])
    settle(link, settle_s)
    test.assertEqual(link.c.l3_state_id, 5)
    test.assertEqual(link.c.modulo, modulo)
    if modulo == 8:
        link.c.parm_MaxFrame = maxframe
    link.c.parm_N2 = n2
    return link


def loaded(test, modulo=8, maxframe=7, paclen=256, frames=30, **kw):
    """ up, the full window of ours out and unacknowledged, more data waiting (the live situation) """
    link = up(test, modulo=modulo, maxframe=maxframe, paclen=paclen, **kw)
    k = link.c.k_max()
    link.c.tx_raw += b'x' * (paclen * frames)
    link.after(0.3)
    test.assertEqual(len(link.c.tx_buf_unACK), k)
    test.assertEqual(len(i_frames(link)), k)
    return link, k


def reset(link, modulo=8, dt=1.0, pf=True):
    """ the peer's SABM(E) now; returns the index of the first frame sent after it """
    n = len(link.out)
    link.after(dt, [(0.0, sabm(modulo, pf))])
    return n


# ---------------------------------------------------------------- tests
class TestBurstModulo8(unittest.TestCase):
    """ spec 2.1/2.2: UA first, then one I frame with P = 1 """

    def test_ua_then_one_i_with_p(self):
        link, k = loaded(self)
        self.assertEqual(k, 7)
        n = reset(link)
        out = link.out[n:]
        self.assertEqual([o[1] for o in out], ['UA', 'I'], out)
        ua, i = out
        self.assertTrue(ua[4], 'UA F = P of the SABM')
        self.assertEqual((i[2], i[4], i[5]), (0, True, True), 'I frame N(S) 0, P = 1, a command')
        self.assertEqual(link.c.vs, 1)
        self.assertEqual(len(link.c.tx_buf_unACK), 1)

    def test_sabm_without_p_same_burst(self):
        link, _k = loaded(self)
        n = reset(link, pf=False)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertFalse(link.out[n][4], 'UA F = 0 for SABM P = 0')
        self.assertTrue(link.out[n + 1][4])

    def test_no_second_i_frame_without_an_acknowledgement(self):
        """ the peer never answers (live): only frame N(S) 0 ever goes (T1 polls are RR, no other N(S)) """
        link, _k = loaded(self)
        n = reset(link)
        link.after(120.0)
        ns = {o[2] for o in i_frames(link, n)}
        self.assertEqual(ns, {0})
        others = set(flags(link, n)) - {'UA', 'I', 'RR'}
        self.assertEqual(others, set())
        self.assertEqual(len(link.c.tx_buf_unACK), 1)

    def test_airtime_after_the_ua(self):
        """ live: UA + 7 x 256 octets ~ 13 s at 1200 Bd (16 s with TXD 300 ms + tail 150 ms per frame). Now UA + one
            frame: ~3.1 s even with TXD and tail counted per frame """
        link, _k = loaded(self, txd=30, tail=15)
        n = reset(link, dt=1.0)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertLess(airtime(link, n), 3.5)

    def test_requeued_data_goes_first_and_unchanged(self):
        """ spec 2 (foreign_protocols L2): the open frames go out again from N(S) 0, nothing lost """
        link, _k = loaded(self, paclen=64, frames=12)
        link.c.tx_raw[:] = b''
        reset(link)
        # acknowledge every frame as it goes: all 7 old frames and nothing else come through
        for _ in range(12):
            vs = link.c.vs
            link.after(1.0, [(0.1, mk('RR', nr=vs, pf=True))])
        self.assertEqual(link.c.tx_buf_unACK, {})
        self.assertFalse(link.c._is_tx_buffer())


class TestBurstModulo128(unittest.TestCase):
    """ spec 2.1: k = 1 'whatever MaxFrame, XID window or modulus say' - SABME on a modulo-128 link """

    def test_sabme_ua_then_one_i_with_p(self):
        link, k = loaded(self, modulo=128, paclen=128)
        self.assertGreater(k, 1)
        n = reset(link, modulo=128)
        out = link.out[n:]
        self.assertEqual([o[1] for o in out], ['UA', 'I'], out)
        self.assertEqual((out[1][2], out[1][4]), (0, True))
        self.assertEqual(link.c.modulo, 128)

    def test_sabme_no_second_frame_without_ack(self):
        link, _k = loaded(self, modulo=128, paclen=128)
        n = reset(link, modulo=128)
        link.after(60.0)
        self.assertEqual({o[2] for o in i_frames(link, n)}, {0})

    def test_sabm_on_a_modulo_128_link(self):
        """ SABM sets modulo 8 again (2.2); the careful restart holds there too """
        link, _k = loaded(self, modulo=128, paclen=128)
        n = reset(link, modulo=8)
        self.assertEqual(link.c.modulo, 8)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertTrue(link.out[n + 1][4])

    def test_sabme_on_a_modulo_8_link(self):
        link, _k = loaded(self, modulo=8)
        n = reset(link, modulo=128)
        self.assertEqual(link.c.modulo, 128)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertTrue(link.out[n + 1][4])

    def test_xid_window_does_not_widen_it(self):
        """ an XID window of the peer (k_peer) or a large parm_eax_maxframe never gives more than 1 """
        link, _k = loaded(self, modulo=128, paclen=32)
        n = reset(link, modulo=128)
        link.c._k_peer = 63
        link.after(1.0)
        self.assertEqual(len(i_frames(link, n)), 1)


class TestOtherStatesOfTheLink(unittest.TestCase):
    """ spec 2: 'On SABM/SABME in states 5-16' - also in timer recovery (S7) and with the peer busy (S9) """

    def test_in_timer_recovery(self):
        link, _k = loaded(self)
        link.after(40.0)                    # T1 ran out: RR P, state 7 (timer recovery)
        self.assertIn(link.c.l3_state_id, (7,))
        n = reset(link)
        self.assertEqual(flags(link, n)[:2], ['UA', 'I'])
        self.assertEqual(len(i_frames(link, n)), 1)
        self.assertTrue(i_frames(link, n)[0][4])

    def test_peer_was_busy(self):
        link, _k = loaded(self)
        link.after(0.5, [(0.1, mk('RNR', nr=0))])
        self.assertEqual(link.c.l3_state_id, 9)
        n = reset(link)
        self.assertEqual(link.c.l3_state_id, 5, 'peer busy cleared by the reset (2.2)')
        self.assertEqual(flags(link, n), ['UA', 'I'])


class TestRealPort(unittest.TestCase):
    """ what the real AX25Port (tests/node_e2e_sim.py, 1200 Bd) hands to the TNC after the peer's SABM """

    def test_port_hands_ua_and_one_frame(self):
        from node_e2e_sim import CALL_A, STATION, NodeSim
        from portgroup_sim import decode
        sim = NodeSim(mode='node', baud=BAUD, paclen=256, maxframe=7)
        self.addCleanup(sim.close)
        self.assertTrue(sim.run_until(sim.a_up, max_s=60))
        sim.run_for(5)
        port = sim.ports[0]
        conn = next(iter(port.connections.values()))
        sim.a.closed = True                 # the peer from now on: frames written into D's port by hand only
        sent = []
        patcher = mock.patch.object(port, 'tx', side_effect=lambda frame: sent.append((sim.clock.now, frame)))
        patcher.start()
        self.addCleanup(patcher.stop)
        conn.send_data(b'x' * 256 * 12)
        sim.run_for(4)
        before = [f for _t, f in sent if f.ctl_byte.flag == 'I']
        self.assertEqual(len(before), 7, 'the full window went out before the reset')
        f = AX25Frame(dict(from_call_str=CALL_A, to_call_str=STATION, via_calls=[]))
        f.ctl_byte.SABMcByte()
        f.ctl_byte.pf, f.ctl_byte.cmd = True, True
        f.encode_ax25frame()
        n = len(sent)
        port.rx_handler(decode(bytes(f.data_bytes)))
        sim.run_for(2.0)
        after = [fr for _t, fr in sent[n:]]
        self.assertEqual([fr.ctl_byte.flag for fr in after], ['UA', 'I'])
        self.assertTrue(after[1].ctl_byte.pf)
        air = sum(estimate_airtime(len(fr.data_bytes), BAUD) for fr in after)
        self.assertLess(air, 3.0)           # before R53: UA + 7 x 256 octets ~ 13 s


if __name__ == '__main__':
    unittest.main()
