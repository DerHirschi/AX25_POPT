"""TW-243 (blind): AX.25 states S14-S16 (REJ sent and busy), one test per table cell.

Measure: the level 2 state tables of the TNN 1.79mh05 manual (AGENTS/spezifikationen/tnn179_handbuch/, appendix
"Zustandstabellen", fig. A1 received commands, A2 received responses, A3 local events and timers). The cells are
said here in our own words:
- S6 (REJ sent) + own station not ready -> RNR (response), S14; S15 + not ready -> RNR, S16.
- S14: every received I/RR/REJ command is answered with RNR (F = P); RNR of the peer -> S16; T1/T3 -> RNR command
  with P, S11; own station ready again -> RR, S6.
- S15: RR/REJ of the peer -> S6; T1/T3 -> RR command with P, S12; own station not ready -> RNR, S16.
- S16: RR/REJ of the peer -> S14; own station ready -> RR, S15; T1/T3 -> RNR command with P (we are still busy).
  The new state after T1/T3 in S16 is S13 (A waits for the final, both busy; decided by the coordination,
  CORE-341 - the printed A3 cell says S11).
Station A is a real AX25Conn, the peer is scripted (tests/tw243_ax25_helpers.TapLink). The product code was only
read to drive the harness (set_busy), not for the expectations. Calls MD<n>xxx.
"""
import unittest

from tests.test_ax25_l2_two_station_sim import _data
from tests.tw243_ax25_helpers import TapLink

PORTS = (dict(axip=False, baud=1200), dict(axip=True, baud=1200))


def _s_frames(link, mark=0):
    return [(t, c) for t, c in link.sent(mark) if c['ctl_flag'] in ('RR', 'RNR', 'REJ')]


class _Base(unittest.TestCase):
    def links(self, **kw):
        for p in PORTS:
            link = TapLink(maxframe=3, **p, **kw)
            link.desc = f"{'AXIP' if p['axip'] else 'radio'} {p['baud']} Bd"
            try:
                yield link
            finally:
                link.close()

    # --- ways into the states. With own frames outstanding T1 runs (norm: T1 runs while I frames are unacked).
    def to_s6(self, link, outstanding=True):
        link.connect()
        if outstanding:
            link.a.tx_raw += _data(128 * 2, 1)
            self.assertTrue(link.until(lambda: len(link.a.tx_buf_unACK) == 2, 5), link.desc)
        link.send('I', ns=1, nr=0, payload=b'second\r')          # N(S) 0 is missing: REJ, S6
        self.assertTrue(link.until(lambda: link.a.l3_state_id == 6, 3), (link.desc, link.a.l3_state_id))
        self.assertTrue(link.until(lambda: 'REJ' in link.kinds(), 5), (link.desc, link.kinds()))

    def to_s14(self, link, outstanding=True):
        self.to_s6(link, outstanding)
        link.a.set_busy('user', True)
        link.run(0.3)
        self.assertEqual(link.a.l3_state_id, 14, link.desc)

    def to_s15(self, link, outstanding=True):
        self.to_s6(link, outstanding)
        link.send('RNR', nr=0, cmd=False)
        self.assertTrue(link.until(lambda: link.a.l3_state_id == 15, 2), (link.desc, link.a.l3_state_id))

    def to_s16(self, link):
        self.to_s14(link)
        link.send('RNR', nr=0, cmd=False)
        self.assertTrue(link.until(lambda: link.a.l3_state_id == 16, 2), (link.desc, link.a.l3_state_id))

    def first_poll(self, link, mark, seconds):
        self.assertTrue(link.until(lambda: any(c['ctl_pf'] and c['ctl_cmd'] for _t, c in link.sent(mark)), seconds),
                        (link.desc, link.kinds(mark)))
        return [c for _t, c in link.sent(mark) if c['ctl_pf'] and c['ctl_cmd']][0]


class TestEnterS14S16(_Base):
    """ A3 'Station nicht bereit' in S6 and S15. No own frame outstanding: T1 is not running. Nothing in the table
        makes A poll here; it only tells the peer RNR and waits (T3). """

    def test_s6_not_ready_rnr_s14_no_poll(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s6(link, outstanding=False)
                m = link.mark()
                link.a.set_busy('user', True)
                link.run(link.t1 * 0.9)
                s = _s_frames(link, m)
                self.assertTrue(s, link.desc)
                self.assertEqual((s[0][1]['ctl_flag'], s[0][1]['ctl_cmd'], s[0][1]['ctl_pf']), ('RNR', False, False),
                                 link.kinds(m))
                polls = [c['ctl_flag'] for _t, c in link.sent(m) if c['ctl_pf'] and c['ctl_cmd']]
                self.assertEqual(polls, [], f'{link.desc}: poll right after the busy change: {link.kinds(m)}')
                self.assertEqual(link.a.l3_state_id, 14, link.desc)

    def test_s15_not_ready_rnr_s16_no_poll(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s15(link, outstanding=False)
                m = link.mark()
                link.a.set_busy('user', True)
                link.run(link.t1 * 0.9)
                s = _s_frames(link, m)
                self.assertTrue(s, link.desc)
                self.assertEqual((s[0][1]['ctl_flag'], s[0][1]['ctl_cmd']), ('RNR', False), link.kinds(m))
                polls = [c['ctl_flag'] for _t, c in link.sent(m) if c['ctl_pf'] and c['ctl_cmd']]
                self.assertEqual(polls, [], f'{link.desc}: poll right after the busy change: {link.kinds(m)}')
                self.assertEqual(link.a.l3_state_id, 16, link.desc)

    def test_s6_not_ready_with_t1_running(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s6(link)
                m = link.mark()
                link.a.set_busy('user', True)
                link.run(0.3)
                self.assertEqual(link.a.l3_state_id, 14, link.desc)
                s = _s_frames(link, m)
                self.assertTrue(s and s[0][1]['ctl_flag'] == 'RNR' and not s[0][1]['ctl_cmd'], link.kinds(m))


class TestS14(_Base):
    """ S14: REJ sent and own station not ready """

    def test_commands_answered_with_rnr(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s14(link)
                for kind, kw in (('RR', dict(cmd=True, pf=True)), ('REJ', dict(cmd=True, pf=True)),
                                 ('I', dict(ns=0, pf=True, payload=b'first\r'))):
                    m = link.mark()
                    link.send(kind, nr=0, **kw)
                    link.run(0.5)
                    s = _s_frames(link, m)
                    self.assertTrue(s, f'{link.desc} {kind}: no answer')
                    self.assertEqual((s[0][1]['ctl_flag'], s[0][1]['ctl_cmd'], s[0][1]['ctl_pf']), ('RNR', False, True),
                                     f'{link.desc} {kind}: {link.kinds(m)}')
                    self.assertNotIn('RR', [c['ctl_flag'] for _t, c in s], f'{link.desc} {kind}')
                    self.assertEqual(link.a.l3_state_id, 14, f'{link.desc} {kind}')

    def test_peer_rnr_gives_s16(self):
        for link in self.links():
            with self.subTest(link.desc, p=False):
                self.to_s14(link)
                link.send('RNR', nr=0, cmd=False)
                link.run(0.5)
                self.assertEqual(link.a.l3_state_id, 16, link.desc)
        for link in self.links():
            with self.subTest(link.desc, p=True):
                self.to_s14(link)
                m = link.mark()
                link.send('RNR', nr=0, cmd=True, pf=True)
                link.run(0.5)
                self.assertEqual(link.a.l3_state_id, 16, link.desc)
                s = _s_frames(link, m)
                self.assertTrue(s and (s[0][1]['ctl_flag'], s[0][1]['ctl_pf'], s[0][1]['ctl_cmd']) == ('RNR', True, False),
                                link.kinds(m))

    def test_t1_polls_with_rnr_then_s11(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s14(link)
                m = link.mark()
                poll = self.first_poll(link, m, link.t1 * 3)
                self.assertEqual(poll['ctl_flag'], 'RNR', link.kinds(m))
                self.assertEqual(link.a.l3_state_id, 11, link.desc)

    def test_ready_again_rr_s6_then_data_in_order(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s14(link)
                m = link.mark()
                link.a.set_busy('user', False)
                link.run(0.5)
                self.assertEqual(link.a.l3_state_id, 6, link.desc)
                s = _s_frames(link, m)
                self.assertTrue(s and s[0][1]['ctl_flag'] == 'RR', link.kinds(m))
                link.send('I', ns=0, nr=0, payload=b'first\r')
                link.run(0.5)
                link.send('I', ns=1, nr=0, payload=b'second\r')
                self.assertTrue(link.until(lambda: link.a.vr == 2, 5), (link.desc, link.a.vr))
                self.assertEqual(bytes(link.a.rx_data), b'first\rsecond\r', link.desc)
                self.assertIn(link.a.l3_state_id, (5, 7), link.desc)


class TestS15(_Base):
    """ S15: REJ sent and peer not ready """

    def test_t1_polls_with_rr_then_s12(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s15(link)
                m = link.mark()
                poll = self.first_poll(link, m, link.t1 * 3)
                self.assertEqual(poll['ctl_flag'], 'RR', link.kinds(m))
                self.assertEqual(link.a.l3_state_id, 12, link.desc)

    def test_peer_rr_gives_s6(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s15(link)
                link.send('RR', nr=0, cmd=False)
                link.run(0.5)
                self.assertEqual(link.a.l3_state_id, 6, link.desc)

    def test_no_i_frame_while_peer_busy(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s15(link)
                m = link.mark()
                link.a.tx_raw += _data(300, 2)
                link.run(link.t1 * 0.8)
                self.assertNotIn('I', link.kinds(m), link.desc)


class TestS16(_Base):
    """ S16: REJ sent and both stations not ready """

    def test_peer_rr_or_rej_gives_s14(self):
        for kind in ('RR', 'REJ'):
            for link in self.links():
                with self.subTest(link.desc, kind=kind):
                    self.to_s16(link)
                    link.send(kind, nr=0, cmd=False)
                    link.run(0.5)
                    self.assertEqual(link.a.l3_state_id, 14, f'{link.desc} {kind}')

    def test_ready_again_rr_s15(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s16(link)
                m = link.mark()
                link.a.set_busy('user', False)
                link.run(0.5)
                self.assertEqual(link.a.l3_state_id, 15, link.desc)
                s = _s_frames(link, m)
                self.assertTrue(s and s[0][1]['ctl_flag'] == 'RR', link.kinds(m))

    def test_commands_answered_with_rnr(self):
        """ A1: RNR command with P -> RNR (F), S16 stays; RR command with P -> RNR (F), S14 (the peer is ready) """
        for kind, state in (('RNR', 16), ('RR', 14)):
            for link in self.links():
                with self.subTest(link.desc, kind=kind):
                    self.to_s16(link)
                    m = link.mark()
                    link.send(kind, nr=0, cmd=True, pf=True)
                    link.run(0.5)
                    s = _s_frames(link, m)
                    self.assertTrue(s and (s[0][1]['ctl_flag'], s[0][1]['ctl_pf'], s[0][1]['ctl_cmd']) ==
                                    ('RNR', True, False), link.kinds(m))
                    self.assertEqual(link.a.l3_state_id, state, f'{link.desc} {kind}')

    def test_t1_polls_with_rnr_we_are_busy(self):
        """ audit 1 (star): A3 S16 T1/T3 -> RNR command with P; an RR would tell the peer we are ready """
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s16(link)
                m = link.mark()
                poll = self.first_poll(link, m, link.t1 * 3)
                self.assertEqual(poll['ctl_flag'], 'RNR', link.kinds(m))
                self.assertTrue(link.a.is_RNR, link.desc)

    def test_t1_goes_to_s13(self):
        """ CORE-341 (coordination): S16 T1/T3 -> S13, as S10 T1 -> S13; red until CORE-341 is fixed """
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s16(link)
                m = link.mark()
                self.first_poll(link, m, link.t1 * 3)
                self.assertEqual(link.a.l3_state_id, 13, link.desc)

    def test_round_trip_keeps_the_data(self):
        """ S6 -> S14 -> S16 -> S14 -> S6 -> S5: the peer's data arrives complete, in order, once """
        for link in self.links():
            with self.subTest(link.desc):
                self.to_s16(link)
                link.send('RR', nr=0, cmd=False)
                self.assertTrue(link.until(lambda: link.a.l3_state_id == 14, 2), link.a.l3_state_id)
                link.a.set_busy('user', False)
                self.assertTrue(link.until(lambda: link.a.l3_state_id == 6, 2), link.a.l3_state_id)
                for ns, text in enumerate((b'first\r', b'second\r', b'third\r')):
                    link.send('I', ns=ns, nr=0, payload=text)
                    link.run(0.4)
                self.assertTrue(link.until(lambda: link.a.vr == 3, 10), (link.desc, link.a.vr))
                self.assertEqual(bytes(link.a.rx_data), b'first\rsecond\rthird\r', link.desc)
                self.assertFalse(link.ended(), link.desc)


if __name__ == '__main__':
    unittest.main()
