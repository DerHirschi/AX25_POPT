"""Protocol tests: AX.25 2.0 link layer rules, one test per rule (R41 order of DEV-Koordination).

Measure: the German description of AX.25 2.0 in the TNN 1.79mh05 manual, chapter 2 (AGENTS/spezifikationen/
tnn179_handbuch/, sections 2.3.3-2.4.7). The rules are named here by their section number and said in our own words;
nothing is quoted. Where AX.25 2.2 differs, the test says so and follows the rule that keeps data and link intact.

Station A is a real AX25Conn (tests/test_ax25_l2_two_station_sim, port type AXIP or radio); the peer P is scripted:
every frame it sends is built here (frame type, N(S), N(R), P/F, command/response), so each rule can be driven
on its own. Calls MD<n>xxx.
"""
import unittest
from unittest import mock

from tests.proto_helpers import rng
from tests.test_ax25_l2_two_station_sim import Sim, SimConn, _data, TICK
from tests.test_proto_ax25_disturb import DisturbChannel
from ax25.ax25_l2.ax25dec_enc import AX25Frame

_KIND = {'I': 'IcByte', 'RR': 'RRcByte', 'RNR': 'RNRcByte', 'REJ': 'REJcByte', 'SABM': 'SABMcByte',
         'DISC': 'DISCcByte', 'DM': 'DMcByte', 'UA': 'UAcByte'}


def peer_frame(kind, nr=0, ns=0, pf=False, cmd=True, payload=b''):
    """ raw bytes of a frame from the peer MD2BBB to MD1AAA """
    f = AX25Frame(dict(uid='MD2BBB:MD1AAA', from_call_str='MD2BBB', to_call_str='MD1AAA', via_calls=[],
                       axip_add=('', 0), digi_call=''))
    f.ctl_byte.nr, f.ctl_byte.ns, f.ctl_byte.pf = nr, ns, bool(pf)
    getattr(f.ctl_byte, _KIND[kind])()
    f.ctl_byte.cmd = bool(cmd) if kind not in ('UA', 'DM', 'SABM', 'DISC', 'I') else f.ctl_byte.cmd
    if kind in ('UA', 'DM'):
        f.ctl_byte.cmd = False
    if kind in ('SABM', 'DISC', 'I'):
        f.ctl_byte.cmd = True
    if kind == 'I':
        f.pid_byte.text()
        f.payload = bytes(payload)
    f.encode_ax25frame()
    return bytes(f.data_bytes)


class Link:
    """ A against the scripted peer """

    def __init__(self, axip=False, baud=1200, **kw):
        orig = SimConn.__init__

        def init(self_, *a, **k):
            orig(self_, *a, **k)
            self_.own_port.port_typ = 'AXIP' if axip else 'KISS'
            self_.calc_irtt()
        self._patch = mock.patch.object(SimConn, '__init__', init)
        self._patch.start()
        self.sim = Sim(with_b=False, **kw)
        self.chan = self.sim.chan = DisturbChannel(rng('spec20'))
        self.a = self.sim.a
        self.sim.__enter__()

    def close(self):
        self.sim.__exit__(None, None, None)
        self._patch.stop()

    @property
    def t1(self):
        """ lower bound of T1 (3 x IRTT) in s """
        return self.a.IRTT * 3 / 1000

    def send(self, kind, **kw):
        self.chan.queue.append((self.sim.tick + 1, 'A', peer_frame(kind, **kw)))

    def run(self, seconds):
        end = self.sim.tick + int(seconds / TICK)
        self.sim.run_until(lambda: self.sim.tick >= end, max_ticks=end + 1)

    def until(self, cond, seconds=60):
        end = self.sim.tick + int(seconds / TICK)
        return self.sim.run_until(cond, max_ticks=end)

    def mark(self):
        return len(self.chan.slog)

    def sent(self, mark=0):
        """ [(time s, conf)] of A's frames since mark """
        return [(t * TICK, c) for t, s, c, _d in self.chan.slog[mark:] if s == 'A']

    def kinds(self, mark=0):
        return [c['ctl_flag'] for _t, c in self.sent(mark)]

    def connect(self):
        """ A calls, P answers UA: A in data phase """
        assert self.until(lambda: 'SABM' in self.kinds(), 5)
        self.send('UA', pf=True)
        assert self.until(lambda: self.a.l3_state_id == 5, 5), self.a.l3_state_id
        self.run(self.t1 + 0.5)     # the caller's first data waits for T1 (two-station sim L12)
        return self

    def ended(self):
        return self.a.closed or self.a.l3_state_id in (0, 1)


class _Base(unittest.TestCase):
    PORTS = (dict(axip=False, baud=1200), dict(axip=True, baud=1200))

    def links(self, **kw):
        """ one Link per port, one after the other (each patches the Sim while it lives) """
        for p in self.PORTS:
            link = Link(**p, **kw)
            link.desc = f"{'AXIP' if p['axip'] else 'radio'} {p['baud']} Bd {kw}"
            try:
                yield link
            finally:
                link.close()

    def assertSpacing(self, times, link, what):
        for x, y in zip(times, times[1:]):
            self.assertGreaterEqual(y - x, link.t1 * 0.95, f'{what} repeated after {y - x:.1f} s, T1 >= {link.t1:.1f} s')


class TestConnect(_Base):
    """ 2.4.3.1 set-up, 2.4.3.5.3 P bit of SABM """

    def test_sabm_with_p_and_counters_zero_after_ua(self):
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                sabm = [c for _t, c in link.sent() if c['ctl_flag'] == 'SABM']
                self.assertTrue(sabm[0]['ctl_pf'])
                self.assertEqual((link.a.vs, link.a.vr), (0, 0))

    def test_no_answer_repeats_at_t1_and_gives_up_after_n2(self):
        for link in self.links(n2=4):
            with self.subTest(link.desc):
                self.assertTrue(link.until(link.ended, 600))
                times = [t for t, c in link.sent() if c['ctl_flag'] == 'SABM']
                self.assertSpacing(times, link, 'SABM')
                self.assertLessEqual(len(times), 4 + 1)

    def test_dm_stops_the_call(self):
        for link in self.links():
            with self.subTest(link.desc):
                self.assertTrue(link.until(lambda: 'SABM' in link.kinds(), 5))
                link.send('DM', pf=True)
                self.assertTrue(link.until(link.ended, 5))
                m = link.mark()
                link.run(3 * link.t1)
                self.assertNotIn('SABM', link.kinds(m))

    def test_other_frames_ignored_while_calling(self):
        """ an I frame of the peer before the UA is neither taken nor acknowledged """
        for link in self.links():
            with self.subTest(link.desc):
                self.assertTrue(link.until(lambda: 'SABM' in link.kinds(), 5))
                m = link.mark()
                link.send('I', ns=0, nr=0, payload=b'too early\r')
                link.run(1.0)
                self.assertEqual(bytes(link.a.rx_data), b'')
                self.assertFalse([k for k in link.kinds(m) if k in ('RR', 'REJ', 'RNR', 'I')])

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-S1): S2 takes the SABM of the peer as an answer and sends no UA)
    def test_sabm_collision_both_answer_ua(self):
        """ 2.4.3.5.2: two SABM cross - UA at once, data phase """
        for link in self.links():
            with self.subTest(link.desc):
                self.assertTrue(link.until(lambda: 'SABM' in link.kinds(), 5))
                m = link.mark()
                link.send('SABM', pf=True)
                self.assertTrue(link.until(lambda: 'UA' in link.kinds(m), 2))
                link.send('UA', pf=True)
                self.assertTrue(link.until(lambda: link.a.l3_state_id == 5, 5))


class TestDisconnect(_Base):
    """ 2.4.3.3 clearing, 2.4.3.5.2 DISC collision """

    def test_disc_of_peer_is_answered_with_ua(self):
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                link.a.tx_raw += _data(600)         # also with I frames open
                link.run(0.5)
                m = link.mark()
                link.send('DISC', pf=True)
                self.assertTrue(link.until(lambda: 'UA' in link.kinds(m), 2))
                ua = [c for _t, c in link.sent(m) if c['ctl_flag'] == 'UA'][0]
                self.assertTrue(ua['ctl_pf'])
                self.assertTrue(link.until(link.ended, 5))
                self.assertNotIn('I', link.kinds(m)[link.kinds(m).index('UA'):])

    def test_own_disc_repeated_at_t1_then_free_after_n2(self):
        for link in self.links(n2=4):
            with self.subTest(link.desc):
                link.connect()
                m = link.mark()
                link.a.conn_disco()
                self.assertTrue(link.until(link.ended, 600))
                times = [t for t, c in link.sent(m) if c['ctl_flag'] == 'DISC']
                self.assertTrue(all(c['ctl_pf'] for _t, c in link.sent(m) if c['ctl_flag'] == 'DISC'))
                self.assertSpacing(times, link, 'DISC')
                self.assertLessEqual(len(times), 4 + 1)

    def test_dm_ends_own_disc(self):
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                m = link.mark()
                link.a.conn_disco()
                self.assertTrue(link.until(lambda: 'DISC' in link.kinds(m), 2))
                link.send('DM', pf=True)
                self.assertTrue(link.until(link.ended, 5))
                m2 = link.mark()
                link.run(3 * link.t1)
                self.assertEqual(link.kinds(m2), [])

    def test_disc_collision(self):
        """ 2.4.3.5.2: two DISC cross - UA, free """
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                m = link.mark()
                link.a.conn_disco()
                self.assertTrue(link.until(lambda: 'DISC' in link.kinds(m), 2))
                link.send('DISC', pf=True)
                self.assertTrue(link.until(lambda: 'UA' in link.kinds(m), 2))
                self.assertTrue(link.until(link.ended, 5))


class TestPollFinal(_Base):
    """ 2.4.2 P/F rules, 2.3.5.4.2 T3 """

    def test_i_with_p_answered_with_f(self):
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                m = link.mark()
                link.send('I', ns=0, nr=0, pf=True, payload=b'hello\r')
                self.assertTrue(link.until(lambda: link.sent(m), 2))
                c = link.sent(m)[0][1]
                self.assertIn(c['ctl_flag'], ('RR', 'RNR', 'REJ'))
                self.assertTrue(c['ctl_pf'] and not c['ctl_cmd'])
                self.assertEqual(c['ctl_nr'], 1)

    def test_rr_command_with_p_answered_with_f(self):
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                m = link.mark()
                link.send('RR', nr=0, pf=True, cmd=True)
                self.assertTrue(link.until(lambda: link.sent(m), 2))
                c = link.sent(m)[0][1]
                self.assertIn(c['ctl_flag'], ('RR', 'RNR'))
                self.assertTrue(c['ctl_pf'] and not c['ctl_cmd'])

    def test_data_frames_without_p(self):
        """ P/F not needed -> 0: plain data and acks carry no P """
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                link.a.tx_raw += _data(300)
                link.until(lambda: not link.a.tx_raw, 5)
                link.run(0.5)
                self.assertFalse([c for _t, c in link.sent() if c['ctl_flag'] == 'I' and c['ctl_pf']])

    def test_t3_polls_idle_link(self):
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                m = link.mark()
                link.run(link.a._parm_T3 + 5)
                polls = [c for _t, c in link.sent(m) if c['ctl_flag'] in ('RR', 'RNR')]
                self.assertTrue(polls)
                self.assertTrue(polls[0]['ctl_pf'] and polls[0]['ctl_cmd'])


class TestDataTransfer(_Base):
    """ 2.4.4 data phase """

    def test_window_at_most_k_and_seven(self):
        for k in (3, 7, 10):
            for link in self.links(maxframe=k):
                with self.subTest(link.desc):
                    link.connect()
                    link.a.tx_raw += _data(128 * 12)
                    link.run(min(link.t1 * 0.8, 3))
                    n = sum(1 for _t, c in link.sent() if c['ctl_flag'] == 'I')
                    self.assertLessEqual(n, min(k, 7))
                    self.assertGreater(n, 0)

    def test_i_field_at_most_256(self):
        """ 2.4.7.3 N1: the port limits allow at most 256 bytes per I field (the connection takes the port value) """
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        self.assertLessEqual(PORT_LIMITS['parm_PacLen'][1], 256)

    def test_i_in_sequence_taken_and_acknowledged(self):
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                m = link.mark()
                link.send('I', ns=0, nr=0, payload=b'one\r')
                link.send('I', ns=1, nr=0, payload=b'two\r')
                self.assertTrue(link.until(lambda: any(c['ctl_flag'] == 'RR' for _t, c in link.sent(m)), 5))
                self.assertEqual(bytes(link.a.rx_data), b'one\rtwo\r')
                self.assertEqual([c['ctl_nr'] for _t, c in link.sent(m) if c['ctl_flag'] == 'RR'][-1], 2)

    def test_wrong_ns_discarded_one_rej(self):
        """ 2.4.4.3 / 2.3.5.3: wrong N(S) -> data dropped, REJ with N(R) = V(R); only one REJ outstanding """
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                m = link.mark()
                link.send('I', ns=0, nr=0, payload=b'one\r')
                link.send('I', ns=2, nr=0, payload=b'three\r')
                link.send('I', ns=3, nr=0, payload=b'four\r')
                link.run(2)
                self.assertEqual(bytes(link.a.rx_data), b'one\r')
                rej = [c for _t, c in link.sent(m) if c['ctl_flag'] == 'REJ']
                self.assertEqual(len(rej), 1, link.kinds(m))
                self.assertEqual(rej[0]['ctl_nr'], 1)
                link.send('I', ns=1, nr=0, payload=b'two\r')
                link.run(1)
                self.assertEqual(bytes(link.a.rx_data), b'one\rtwo\r')

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-S3): N(R) of an I frame with wrong N(S) is not used)
    def test_ns_from_i_frame_with_wrong_ns_still_acknowledges(self):
        """ 2.3.5.2: the N(R) of a dropped I frame still acknowledges our frames """
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                link.a.tx_raw += _data(256)
                self.assertTrue(link.until(lambda: len(link.a.tx_buf_unACK) == 2, 3))
                link.send('I', ns=5, nr=2, payload=b'x')
                link.run(0.5)
                self.assertEqual(len(link.a.tx_buf_unACK), 0)

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-D2): S5 _rx_RR stops T1 although frames stay open
    def test_partial_ack_keeps_t1_running(self):
        """ 2.4.4.5: an N(R) that acknowledges some frames: T1 again (not stopped) while frames stay open """
        for link in self.links(maxframe=3):
            with self.subTest(link.desc):
                link.connect()
                link.a.tx_raw += _data(128 * 3)
                self.assertTrue(link.until(lambda: len(link.a.tx_buf_unACK) == 3, 3))
                m = link.mark()
                link.send('RR', nr=1)
                link.run(link.t1 * 0.9)
                self.assertNotIn('I', link.kinds(m))

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-S4): S5 _rx_REJ repeats one frame (resend_unACK_buf(1)), not all open ones)
    def test_rej_repeats_from_nr(self):
        """ 2.4.4.6: REJ N(R) -> all open frames from N(R) again, at once """
        for link in self.links(maxframe=4):
            with self.subTest(link.desc):
                link.connect()
                link.a.tx_raw += _data(128 * 4)
                self.assertTrue(link.until(lambda: len(link.a.tx_buf_unACK) == 4, 3))
                m = link.mark()
                link.send('REJ', nr=1)
                link.run(1.5)
                ns = [c['ctl_ns'] for _t, c in link.sent(m) if c['ctl_flag'] == 'I']
                self.assertEqual(ns[:3], [1, 2, 3], link.kinds(m))

    def test_rej_with_p_gets_f_first(self):
        """ 2.4.4.6: REJ with P -> RR/RNR with F before the repetition """
        for link in self.links(maxframe=4):
            with self.subTest(link.desc):
                link.connect()
                link.a.tx_raw += _data(128 * 4)
                self.assertTrue(link.until(lambda: len(link.a.tx_buf_unACK) == 4, 3))
                m = link.mark()
                link.send('REJ', nr=1, pf=True, cmd=True)
                link.run(1.5)
                sent = [c for _t, c in link.sent(m)]
                self.assertTrue(sent)
                self.assertIn(sent[0]['ctl_flag'], ('RR', 'RNR'))
                self.assertTrue(sent[0]['ctl_pf'])
                self.assertIn(1, [c['ctl_ns'] for c in sent if c['ctl_flag'] == 'I'])

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-S2): after RNR (S9) no poll until T3)
    def test_rnr_stops_i_and_polls(self):
        """ 2.4.4.7: after RNR no I frame; after T1 the peer is polled; RR ends the busy state """
        for link in self.links(maxframe=3):
            with self.subTest(link.desc):
                link.connect()
                link.send('RNR', nr=0)
                link.run(0.3)
                m = link.mark()
                link.a.tx_raw += _data(600)
                link.run(link.t1 * 2.5)
                self.assertNotIn('I', link.kinds(m))
                polls = [c for _t, c in link.sent(m) if c['ctl_flag'] in ('RR', 'RNR') and c['ctl_pf'] and c['ctl_cmd']]
                self.assertTrue(polls, link.kinds(m))
                link.send('RR', nr=0, pf=True, cmd=False)
                self.assertTrue(link.until(lambda: 'I' in link.kinds(m), link.t1 * 2))


class TestWaitForAck(_Base):
    """ 2.4.4.9 T1 recovery, 2.4.6 reset """

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-D1): S5 _t1_fail repeats I frames without a poll first
    def test_t1_expiry_sends_s_frame_with_p(self):
        for link in self.links(maxframe=3):
            with self.subTest(link.desc):
                link.connect()
                link.a.tx_raw += _data(128 * 3)
                self.assertTrue(link.until(lambda: len(link.a.tx_buf_unACK) == 3, 3))
                m = link.mark()
                link.run(link.t1 * 1.5)
                first = link.sent(m)[0][1]
                self.assertIn(first['ctl_flag'], ('RR', 'RNR'))
                self.assertTrue(first['ctl_pf'] and first['ctl_cmd'])

    def test_f_answer_sets_vs_and_repeats(self):
        """ after the poll: S frame with F and N(R) -> frames from N(R) again """
        for link in self.links(maxframe=3):
            with self.subTest(link.desc):
                link.connect()
                link.a.tx_raw += _data(128 * 3)
                self.assertTrue(link.until(lambda: len(link.a.tx_buf_unACK) == 3, 3))
                self.assertTrue(link.until(lambda: any(c['ctl_pf'] and c['ctl_cmd'] for _t, c in link.sent()
                                                       if c['ctl_flag'] in ('RR', 'RNR', 'I')), link.t1 * 30))
                m = link.mark()
                link.send('RR', nr=2, pf=True, cmd=False)
                link.run(1.5)
                ns = [c['ctl_ns'] for _t, c in link.sent(m) if c['ctl_flag'] == 'I']
                self.assertIn(2, ns, link.kinds(m))
                self.assertNotIn(0, ns)
                self.assertNotIn(1, ns)

    def test_n2_polls_without_answer_end_the_link(self):
        """ after N2 tries without F: reset (2.0) or end - in any case no endless polling """
        for link in self.links(maxframe=3, n2=4):
            with self.subTest(link.desc):
                link.connect()
                link.a.tx_raw += _data(128 * 3)
                self.assertTrue(link.until(link.ended, 600) or 'SABM' in link.kinds(), link.kinds()[-12:])

    def test_sabm_in_data_phase_resets(self):
        """ 2.4.3.2 / 2.4.6: SABM of the peer while connected -> UA, counters 0, the link stays """
        for link in self.links():
            with self.subTest(link.desc):
                link.connect()
                link.send('I', ns=0, nr=0, payload=b'one\r')
                link.run(1)
                m = link.mark()
                link.send('SABM', pf=True)
                self.assertTrue(link.until(lambda: 'UA' in link.kinds(m), 2))
                link.run(0.5)
                self.assertEqual((link.a.vs, link.a.vr), (0, 0))
                self.assertFalse(link.ended())

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-D3): UA in S6..S16 -> SABM, then a UA copy clears the send
    def test_unexpected_ua_loses_no_user_data(self):    # buffer (S2Aufbau._accept)
        """ 2.4.6 (2.0: reset on an unexpected UA; 2.2: ignore it). Either way the user's data must not get lost.
            A is in REJ state when the UA comes, then a copy of it. """
        for link in self.links(maxframe=3):
            with self.subTest(link.desc):
                link.connect()
                link.send('I', ns=1, nr=0, payload=b'two\r')         # wrong N(S): A goes into REJ state
                self.assertTrue(link.until(lambda: link.a.l3_state_id == 6, 2))
                link.a.tx_raw += _data(300, 5)
                link.send('UA', pf=False)
                link.run(0.5)
                link.send('UA', pf=True)
                link.run(1.0)
                pending = bytes(link.a.tx_raw) + b''.join(bytes(f.payload) for f in link.a.tx_buf_unACK.values())
                sent = b''.join(bytes(c['payload']) for _t, c in link.sent() if c['ctl_flag'] == 'I')
                self.assertTrue(pending or sent)
                self.assertIn(_data(300, 5)[:100], sent + pending)


if __name__ == '__main__':
    unittest.main()
