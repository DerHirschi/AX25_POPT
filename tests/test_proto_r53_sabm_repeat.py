"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 2a (written from the spec, not from the tests of DEV-AX25):
a SABM(E) less than 3 s after the last SABM(E) of the peer, on an established link, gets UA only - no second reset.

The spec names two cases (a late copy, a repeat after a lost UA). Here the third one the rule also catches: a REAL
reset of the peer less than 3 s after its previous SABM, after I frames went both ways (the peer counts from 0
again, we keep our numbers). AX.25 2.2 (and 2a itself: "the peer ... counts from the first SABM") - a peer that
resets counts from the new SABM; nothing the peer sent after its reset may be lost, the link must not stall.

- TestRealResetTwoStations: two real PoPT stations (tests/test_ax25_l2_two_station_sim): A resets the link for real
  (link_reset_own, as after an N(R) error or FRMR) 1.0-2.5 s after its connect SABM; B (the called side) applies 2a.
  Both byte streams complete, nothing missing, not more duplicates than with a real reset on both sides.
- TestRealResetScriptedPeer: a peer like Linux/TNN after its own reset (I N(S) 0, N(R) 0); its first frame after
  the reset must not be lost.
- TestNoLeak: the constant is the spec value in every module running after the modules that switch the rule off
  in setUpModule (leak guard; runs late in an alphabetical discover of *proto*, *r5*, *ax25*).

Calls MD<n>xxx only.
"""
import logging
import re
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l3 import ax25Connection
from test_ax25_l2_two_station_sim import TICK, Sim
from tests.test_proto_r53_peer_reset_burst import Link, flags, mk, sabm

REPEAT_S = 3.0          # spec 2a; deliberately not imported from the code


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def tokens(tag, first, n):
    return b''.join(b'%s%05d;' % (tag, i) for i in range(first, first + n))


def stream_report(got, want):
    """ missing and duplicate tokens of the 7-octet stream want in got """
    pat = rb'[A-Z]\d{5};'
    want_t = re.findall(pat, want)
    got_t = re.findall(pat, bytes(got))
    missing = len(set(want_t) - set(got_t))
    dups = len(got_t) - len(set(got_t))
    return dict(exact=bytes(got) == want, missing=missing, dups=dups, octets=len(got), want=len(want))


def real_reset_run(t_reset, baud, repeat_s=None, n1=40, n2=200, max_s=600):
    """ A calls B; both send n1 tokens; t_reset s after B took A's connect SABM, A resets the link for real
        (link_reset_own + state 2, as _nr_error does); then both send n2 tokens more. repeat_s: the constant for
        a reference run (0 = every SABM is a reset). Returns (report A->B, report B->A, seconds after the reset,
        B's V(R) when A's SABM came) """
    patch = (mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', repeat_s) if repeat_s is not None
             else mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', ax25Connection.PEER_SABM_REPEAT_S))
    with patch, Sim(baud=baud, maxframe=7) as sim:
        assert sim.run_until(lambda: sim.b is not None and sim.b.l3_state_id == 5 and sim.a.l3_state_id == 5)
        t_sabm = sim.clock.now - 2 * TICK          # B took the SABM DELAY_TICKS ago
        want_ab, want_ba = tokens(b'A', 0, n1), tokens(b'B', 0, n1)
        sim.a.tx_raw += want_ab
        sim.b.tx_raw += want_ba
        while sim.clock.now < t_sabm + t_reset:
            sim.step()
        b_vr = sim.b.vr
        sim.a.link_reset_own(why='test: real reset by the peer')
        sim.a._l3_state_exec._change_state(2)
        t0 = sim.clock.now
        more_ab, more_ba = tokens(b'C', 0, n2), tokens(b'D', 0, n2)
        sim.a.tx_raw += more_ab
        sim.b.tx_raw += more_ba
        want_ab += more_ab
        want_ba += more_ba

        def done():
            return ((bytes(sim.b.rx_data).endswith(more_ab) and bytes(sim.a.rx_data).endswith(more_ba)
                     and not sim.a.tx_buf_unACK and not sim.b.tx_buf_unACK)
                    or sim.a.closed or sim.b.closed)
        sim.run_until(done, max_ticks=sim.tick + int(max_s / TICK))
        ab, ba = stream_report(sim.b.rx_data, want_ab), stream_report(sim.a.rx_data, want_ba)
        for rep, tx in ((ab, sim.a), (ba, sim.b)):
            rep.update(left_to_send=len(tx.tx_raw) + len(tx._tx_buf_l3), open=len(tx.tx_buf_unACK),
                       state=tx.l3_state_id)
        return ab, ba, round(sim.clock.now - t0, 1), b_vr


class TestRealResetTwoStations(unittest.TestCase):
    """ a real reset of A 1.0-2.5 s after its connect SABM (A's SABM reaches B 0.2 s later: inside 3 s) """

    CASES = [(9600, t) for t in (1.0, 1.5, 2.0, 2.5)] + [(1200, t) for t in (1.5, 2.0, 2.5)]

    def test_nothing_lost_no_stall(self):
        for baud, t in self.CASES:
            with self.subTest(baud=baud, t_reset=t):
                ab, ba, secs, b_vr = real_reset_run(t, baud)
                ref_ab, ref_ba, ref_secs, _ = real_reset_run(t, baud, repeat_s=0.0)
                info = f'2a: A->B {ab} B->A {ba} {secs} s | reset on both sides: {ref_ab} {ref_ba} {ref_secs} s'
                self.assertEqual((ab['missing'], ba['missing']), (0, 0), 'data lost ' + info)
                self.assertLessEqual(secs, max(60.0, 2 * ref_secs), 'stall ' + info)
                self.assertLessEqual(ab['dups'] + ba['dups'], ref_ab['dups'] + ref_ba['dups'], 'duplicates ' + info)

    def test_reference_reset_after_3s_is_clean(self):
        """ the same real reset 3.5 s after the connect SABM (2a does not apply): exact both ways """
        for baud in (9600, 1200):
            with self.subTest(baud=baud):
                ab, ba, secs, _ = real_reset_run(3.5, baud)
                self.assertEqual((ab['missing'], ba['missing']), (0, 0), (ab, ba))
                self.assertLess(secs, 60.0)


class TestRealResetScriptedPeer(unittest.TestCase):
    """ a peer like Linux/TNN: after its own SABM and our UA it counts from 0 - I N(S) 0 N(R) 0, I N(S) 1 N(R) 0 """

    def _link(self):
        link = Link(port_typ='KISSSER', baud=9600, vias=0, paclen=128)
        self.addCleanup(link.stop)
        link.run(0.01, [(0, sabm())])
        self.assertEqual(link.c.l3_state_id, 5)
        link.c.tx_raw += b'o' * 100                        # one I frame of ours, N(S) 0
        link.after(0.5)
        # the peer: its first I frame acknowledges ours (N(R) 1); we take it (V(R) 1)
        link.after(0.5, [(0.0, mk('I', ns=0, nr=1, data=b'P0', cmd=True))])
        self.assertEqual((link.c.vs, link.c.vr), (1, 1))
        self.assertEqual(link.c.tx_buf_unACK, {})
        return link

    def _peer_resets_at(self, t_sabm):
        link = self._link()
        link.run(t_sabm)
        n = len(link.out)
        link.after(0.3, [(0.0, sabm())])                  # the peer's real reset: from now on it counts from 0
        after_sabm = flags(link, n)
        link.after(3.0, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True)),
                         (0.05, mk('I', ns=1, nr=0, data=b'Q1', cmd=True))])
        return link, after_sabm

    def test_first_frame_after_the_reset_not_lost(self):
        """ 2.0 s after the connect SABM: 2a answers UA only and keeps V(R) 1. The peer's I N(S) 0 is out of
            sequence for us and dropped, its I N(S) 1 fits V(R) 1 and is taken: Q0 lost, Q1 taken, and our N(R) 2
            acknowledges both for the peer - silent loss """
        link, after_sabm = self._peer_resets_at(2.0)
        self.assertEqual(bytes(link.c.rx_data), b'P0Q0Q1', f'after the SABM we sent {after_sabm}')

    def test_reference_after_3s(self):
        link, after_sabm = self._peer_resets_at(3.5)
        self.assertEqual(after_sabm[0], 'UA')
        self.assertEqual(bytes(link.c.rx_data), b'P0Q0Q1')


class TestNoLeak(unittest.TestCase):
    """ modules that switch 2a off (PEER_SABM_REPEAT_S 0 in setUpModule) must put it back """

    def test_constant_is_the_spec_value(self):
        self.assertEqual(ax25Connection.PEER_SABM_REPEAT_S, REPEAT_S)

    def test_rule_works_here(self):
        """ the rule acts in this module (no patch left active from an earlier module) """
        link = Link(port_typ='KISSSER', baud=9600, vias=0)
        self.addCleanup(link.stop)
        link.run(0.01, [(0, sabm())])
        n = len(link.out)
        link.at(REPEAT_S - 0.5, sabm())
        self.assertEqual(flags(link, n), ['UA'])
        self.assertTrue(link.c._sabm_repeat)


if __name__ == '__main__':
    unittest.main()
