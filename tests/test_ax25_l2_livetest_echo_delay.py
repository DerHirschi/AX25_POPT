"""
Live test POPT99 (DEV-NetRom, BERICHT_LIVETEST_POPT99_MD1TES.md, 2026-12-20): the answer to an L3RTT
probe stayed ~12.7 s in the L2 TX buffer.

Sequence from the trace: the peer sends its I frame several times (its T1 is far too short). The first
copy is taken, the application queues its answer at once. The second copy is out of sequence: REJ,
state S6 "REJ sent". In S6 PoPT sent no new I frame until T1 ran out (poll, wait for final), TNN
(l2tx.c itxok/sdoi: L2SRS may send) and AX.25 2.2 send on. Second part: the T1/T2 values of AXIP links.

Uses the two-station simulation (virtual clock, real codec and state machine).
"""
import unittest

from tests.test_ax25_l2_two_station_sim import Sim, SimConn, Channel, TICK, DELAY_TICKS


class EchoConn(SimConn):
    """ application answers every received block at once (like the L3RTT echo of NET/ROM) """

    def _process_recv_data(self, data):
        super()._process_recv_data(data)
        if self.is_incoming_conn is False:
            self.tx_raw += b'echo:' + bytes(data[:16])


class DupChannel(Channel):
    """ delivers every I frame of B to A `copies` times, one tick apart (peer T1 shorter than our T2) """

    def __init__(self, copies):
        super().__init__()
        self.copies = copies

    def send(self, tick, src, dst, frame):
        super().send(tick, src, dst, frame)
        if src == 'B' and self.log[-1][2].startswith('I') and self.queue:
            deliver, d, raw = self.queue[-1]
            for i in range(1, self.copies):
                self.queue.append((deliver + i, d, raw))


class EchoSim(Sim):
    def __init__(self, copies, **kw):
        super().__init__(**kw)
        self.chan = DupChannel(copies)
        self.a = EchoConn('MD1AAA', 'MD2BBB', incoming=False, **kw)


def _connect_and_idle(sim):
    assert sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5)
    # let the first-data delay of the caller (L12) and all timers settle
    sim.a.tx_raw += b'hello'
    assert sim.run_until(lambda: sim.b.rx_data == b'hello' and not sim.a.tx_buf_unACK)
    for _ in range(200):
        sim.step()


def _echo_delay(copies, after=None):
    """ seconds from the first delivery of B's probe to A's echo I frame on the channel;
    after(sim) runs while the virtual clock is still active """
    with EchoSim(copies) as sim:
        _connect_and_idle(sim)
        start_log = len(sim.chan.log)
        sim.b.tx_raw += b'L3RTT probe 1'
        assert sim.run_until(lambda: bytes(sim.b.rx_data).startswith(b'helloecho:'), max_ticks=sim.tick + 2000)
        probe_tick = next(t for t, s, m, _d in sim.chan.log[start_log:] if s == 'B' and m.startswith('I'))
        echo_tick = next(t for t, s, m, _d in sim.chan.log[start_log:] if s == 'A' and m.startswith('I'))
        mon_a = [m for _t, s, m, _d in sim.chan.log[start_log:] if s == 'A']
        if after is not None:
            after(sim)
        return (echo_tick - probe_tick - DELAY_TICKS) * TICK, mon_a, sim


class TestEchoAfterDuplicate(unittest.TestCase):
    def test_single_copy_is_fast(self):
        delay, mon, sim = _echo_delay(1)
        # T2 at 1200 Bd is ~2.0 s (R50 with reserve, before ~1.4 s); the echo goes out with or after the ack
        self.assertLess(delay, 3.0, mon)

    def test_duplicates_do_not_hold_the_echo_until_t1(self):
        """ Live test: 6 copies -> REJ -> S6; the echo waited for T1 (3 x IRTT, here ~8.8 s) """
        seen = {}

        def quiet(sim):
            seen['rx_b'] = bytes(sim.b.rx_data)
            start = len(sim.chan.log)
            for _ in range(300):                # quiet channel: REJ state ends (poll/final), nothing repeated
                sim.step()
            seen['state'] = sim.a.l3_state_id
            seen['i_again'] = [m for _t, s, m, _d in sim.chan.log[start:] if s == 'A' and m.startswith('I')]
        delay, mon, sim = _echo_delay(6, quiet)
        self.assertLess(delay, 3.0, mon)            # T2 ~2.0 s (R50); T1 would be ~8.8 s
        self.assertEqual(seen, {'rx_b': b'helloecho:L3RTT probe 1', 'state': 5, 'i_again': []})

    def test_rej_sent_state_still_takes_the_expected_frame(self):
        """ unchanged: in S6 the expected I frame is taken and the link goes back to S5 """
        seen = {}

        def more(sim):
            sim.chan.copies = 1
            sim.b.tx_raw += b'next'
            seen['ok'] = sim.run_until(lambda: bytes(sim.a.rx_data).endswith(b'next'), max_ticks=sim.tick + 2000)
            for _ in range(300):
                sim.step()
            seen['state'] = sim.a.l3_state_id
            seen['rx_a'] = bytes(sim.a.rx_data)
        delay, mon, sim = _echo_delay(3, more)
        self.assertIn('REJ', ' '.join(mon))           # duplicate -> REJ, as TNN (stbl26 t2rejr), not changed
        self.assertEqual(seen, {'ok': True, 'state': 5, 'rx_a': b'L3RTT probe 1next'})


class TestStuckN2WithoutUnacked(unittest.TestCase):
    def test_s5_sends_new_data_with_n2_left_over(self):
        """ S5 with n2 > 0 and nothing unacknowledged did nothing in _t1_fail: data stayed queued """
        with Sim() as sim:
            _connect_and_idle(sim)
            sim.a.n2 = 2
            sim.a.t1 = 0
            sim.a.tx_raw += b'late'
            self.assertTrue(sim.run_until(lambda: bytes(sim.b.rx_data).endswith(b'late'), max_ticks=sim.tick + 50))



class TestRejSentStateRadio(unittest.TestCase):
    """ Review KOORDINATION>AX25-14: S6 sends I frames now, it must not poll at once after their ack """

    def _s6(self, sim):
        _connect_and_idle(sim)
        sim.a.change_l3_state(6)
        sim.a.tx_buf_ctl, sim.a.tx_buf_2send = [], []
        return sim.a

    def test_s6_with_unacked_sends_no_new_i(self):
        with Sim() as sim:
            a = self._s6(sim)
            a.tx_raw += b'new data'
            a._send_I(False)                       # one frame outstanding
            a.tx_buf_2send = []
            a.t2 = 0
            a.t1 = sim.clock.now + 30
            a.exec_cron()
            self.assertEqual(a.tx_buf_2send, [])
            self.assertEqual(a.l3_state_id, 6)

    def test_no_immediate_poll_after_real_ack(self):
        """ Review AX25-15: the peer's RR really goes over the channel; delUNACK then stops T1 AND T2.
        Before: A polled (RR+ command) in the same tick in which the RR arrived. Now T1 restarts as the
        REJ recovery timer: the poll (if any) comes not before T2, here after T1. """
        seen = {}

        def watch(sim):
            log = sim.chan.log
            echo = max(i for i, (_t, s, m, _d) in enumerate(log) if s == 'A' and m.startswith('I'))
            for _ in range(300):
                sim.step()
            # B's RR that acks A's echo I frame, then A's next frame
            ack = next(i for i in range(echo + 1, len(log)) if log[i][1] == 'B' and log[i][2].startswith('RR'))
            nxt = next((i for i in range(ack + 1, len(log)) if log[i][1] == 'A'), None)
            seen['gap'] = None if nxt is None else log[nxt][0] - (log[ack][0] + DELAY_TICKS)
            seen['mon'] = [m for _t, s, m, _d in log[ack:]]
            seen['t2_ticks'] = sim.a._parm_T2 / TICK
            seen['state'] = sim.a.l3_state_id
        _echo_delay(3, watch)
        self.assertIsNotNone(seen['gap'], seen['mon'])
        self.assertGreaterEqual(seen['gap'], seen['t2_ticks'], seen['mon'])
        self.assertEqual(seen['state'], 5)

    def test_s5_left_over_n2_is_cleared(self):
        with Sim() as sim:
            _connect_and_idle(sim)
            sim.a.n2, sim.a.t1, sim.a.t2 = 2, 0, 0
            sim.a.tx_raw += b'x'
            sim.a.exec_cron()
            self.assertEqual(sim.a.n2, 0)


class TestAxipTimers(unittest.TestCase):
    def _conn(self, typ, baud=1200, t2_auto=True):
        conn = SimConn('MD1AAA', 'MD2BBB', incoming=False, baud=baud)
        conn.own_port.port_typ = typ
        conn._port_cfg['parm_T2_auto'] = t2_auto
        conn.calc_irtt()
        return conn

    def test_radio_ports_unchanged(self):
        conn = self._conn('KISSSER', baud=9600)
        self.assertAlmostEqual(conn.IRTT, max(2 * (((128 + 16) * 8 / 9600) * 1000 + 350 + 150), 50))
        conn = self._conn('KISSSER', baud=1200)
        self.assertGreater(conn._parm_T2, 1.0)

    def test_axip_t1_floor(self):
        """ live test: high baud on AXIP -> IRTT 50 ms, T1 150 ms, every frame sent 6x """
        conn = self._conn('AXIP', baud=1_000_000)
        conn._parm_Kiss_TXD = conn._parm_Kiss_Tail = 0
        conn.calc_irtt()
        self.assertGreaterEqual(conn.IRTT, 500)

    def test_axip_auto_t2_short(self):
        """ live test: AXIP with the default 1200 Bd waited 1.1-1.6 s before every ack """
        conn = self._conn('AXIP', baud=1200)
        self.assertLessEqual(conn._parm_T2, 0.2)
        conn = self._conn('AXIP', baud=1200, t2_auto=False)
        self.assertAlmostEqual(conn._parm_T2, 2.888)      # manual T2 is kept

    def test_axip_t1_follows_measured_rtt(self):
        conn = self._conn('AXIP', baud=1_000_000)
        conn.RTT_Timer.rtt_average = 2.0                    # measured: 2 s (peer T2 + network)
        conn.RTT_Timer.rtt_best = 2.0
        conn.RTT_Timer._calc_rtt_vars = lambda: None
        self.assertGreaterEqual(conn._get_rtt(), 2000)
        conn.RTT_Timer.rtt_average = conn.RTT_Timer.rtt_best = 60.0     # one bad sample: T1 capped
        self.assertEqual(conn._get_rtt(), 10000)
        radio = self._conn('KISSSER', baud=9600)
        radio.RTT_Timer.rtt_average = radio.RTT_Timer.rtt_best = 9.0
        radio.RTT_Timer._calc_rtt_vars = lambda: None
        self.assertEqual(radio._get_rtt(), radio.IRTT)     # radio ports: unchanged (IRTT only)



    def test_karn_repeated_frame_gives_no_sample(self):
        conn = self._conn('AXIP')
        conn.tx_raw += b'abc'
        conn._send_I(False)
        self.assertTrue(conn.RTT_Timer.rtt_dict[0]['timer'])
        conn.resend_unACK_buf()
        self.assertEqual(conn.RTT_Timer.rtt_dict[0]['timer'], 0.0)


class TestAxipLinkLiveParameters(unittest.TestCase):
    """ Both ends AXIP like the live test: B (MD1TES role) with a high baud rate (IRTT on the floor),
    A (POPT99 role) with the default 1200 Bd (auto T2). Before: every frame of B went out ~6 times. """

    def _run(self):
        with Sim() as sim:
            orig_step = sim.step

            def axip(conn, baud, txd):
                conn.own_port.port_typ = 'AXIP'
                conn._parm_baud = baud
                conn._parm_Kiss_TXD = conn._parm_Kiss_Tail = txd
                conn.calc_irtt()

            axip(sim.a, 1200, 35)

            def step():
                if sim.b is not None and getattr(sim.b.own_port, 'port_typ', '') != 'AXIP':
                    axip(sim.b, 1_000_000, 0)
                orig_step()
            sim.step = step
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            start = len(sim.chan.log)
            data = bytes(range(256)) * 4
            sim.b.tx_raw += data
            self.assertTrue(sim.run_until(lambda: bytes(sim.a.rx_data) == data and not sim.b.tx_buf_unACK,
                                          max_ticks=sim.tick + 3000))
            return [m for _t, s, m, _d in sim.chan.log[start:] if s == 'B' and m.startswith('I')]

    def test_no_repeated_frames(self):
        i_frames = self._run()
        self.assertEqual(len(i_frames), 8, i_frames)        # 1024 bytes / PacLen 128, each sent once


if __name__ == '__main__':
    unittest.main()
