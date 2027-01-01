"""
DEV-Testwache R83, digipeater test (KOORDINATION>TESTWACHE-237, user points 4 to 6), L3 (managed) digi against
doc/protokolle/digipeater.md 4.3 to 4.6:
- RNR: the frames waiting in the digi for a slow side reach the threshold: RNR to the side that delivers, RR once
  the backlog is gone; data complete and in order, no link ends (both directions);
- A calls B over the digi and sends DISC that the digi never hears: the digi stops calling B (N2) and leaves no
  half link, also when B answers only after A has gone;
- B answers UA at the moment A sends DISC (several offsets): no side hangs, B's link is taken down, A gets UA/DM,
  U frames carry no information field, no I frame to B after the digi's DISC.
tests/digi_sim.py (real port receive path, real AX25DigiConnection and link mechanics). A disconnected A answers
every command but UI with DM, as a real AX.25 station (AX.25 2.2 6.3.4). Bank and simulator only. Calls MD<n>xxx.
"""
import unittest

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from digi_sim import CALL_A, CALL_C, DigiSim
from portgroup_sim import decode

DATA = bytes(range(256)) * 12       # 3072 bytes, 24 frames of 128


def _d_frames(sim, to=None):
    out = []
    for pid in sim.ports:
        for _s, f in sim.medium.frames(f'D{pid}'):
            if to is None or f.to_call.call_str == to:
                out.append(f)
    return out


class RealSim(DigiSim):
    """ DigiSim where a closed A answers commands with DM (6.3.4) and the links can be cut """

    def _a_rx(self, raw):
        if self.a is not None and self.a.closed:
            frame = decode(raw)
            cmd = bool(raw[6] & 0x80) and not raw[13] & 0x80
            if (frame.to_call.call_str == CALL_A and frame.is_digipeated and cmd
                    and frame.ctl_byte.flag != 'UI'):
                self.a_rx_frames.append(frame)
                dm = AX25Frame(dict(from_call_str=CALL_A, to_call_str=frame.from_call.call_str,
                                    via_calls=[ca.call_str for ca in reversed(frame.via_calls)]))
                dm.ctl_byte.DMcByte()
                dm.ctl_byte.pf = bool(frame.ctl_byte.pf)
                dm.encode_ax25frame()
                self.medium.radios['A'].send(bytes(dm.data_bytes))
                return
        super()._a_rx(raw)

    def cut(self, src, dst, cut=True):
        self.medium.links[(src, dst)]['p'] = 0.0 if cut else 1.0


class TestRnr(unittest.TestCase):
    """ 4.3: the slow side is busy (RNR of its own); the digi must hold the delivering side with RNR """

    def _run(self, slow):
        with RealSim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            fast_st, slow_st = (sim.a, sim.c) if slow == 'C' else (sim.c, sim.a)
            fast_call = CALL_A if slow == 'C' else CALL_C
            slow_st.set_RNR()
            sim.run_for(5)
            fast_st.tx_raw += DATA
            sim.run_for(240)
            to_fast = _d_frames(sim, to=fast_call)
            flags = [f.ctl_byte.flag for f in to_fast]
            self.assertIn('RNR', flags, 'no RNR to the delivering side')
            # the delivering side is held: most of the data still waits there, not in the digi
            self.assertGreater(len(fast_st.tx_raw), len(DATA) // 2)
            last_rnr = max(i for i, fl in enumerate(flags) if fl == 'RNR')
            n_before = len(to_fast)
            slow_st.unset_RNR()
            self.assertTrue(sim.run_until(lambda: len(slow_st.rx_data) >= len(DATA), max_s=1500))
            self.assertEqual(bytes(slow_st.rx_data), DATA)
            after = [f.ctl_byte.flag for f in _d_frames(sim, to=fast_call)][n_before:]
            self.assertIn('RR', after, 'no RR to the delivering side after the backlog is gone')
            self.assertGreaterEqual(last_rnr, 0)
            # no link ended or was reset on the way
            self.assertTrue(sim.a_up() and sim.c_up())
            every = [f.ctl_byte.flag for f in _d_frames(sim)]
            for bad in ('DISC', 'DM', 'FRMR'):
                self.assertNotIn(bad, every)
            self.assertEqual(every.count('SABM'), 1)
            self.assertEqual(every.count('UA'), 1)

    def test_target_slow_rnr_to_caller(self):
        self._run('C')

    def test_caller_slow_rnr_to_target(self):
        self._run('A')


class TestCallerGone(unittest.TestCase):
    """ 4.5: A's DISC never reaches the digi """

    def _sabm_to_c(self, sim):
        return [f for f in _d_frames(sim, to=CALL_C) if f.ctl_byte.flag in ('SABM', 'SABME')]

    def _start(self, sim):
        sim.cut('D1', 'C')          # B does not hear the digi (yet)
        self.assertTrue(sim.run_until(lambda: self._sabm_to_c(sim), max_s=30))
        sim.cut('A', 'D1')          # from now on nothing of A reaches the digi
        sim.a.conn_disco()
        self.assertTrue(sim.run_until(lambda: sim.a.closed, max_s=300))

    def test_target_never_answers(self):
        with RealSim() as sim:
            self._start(sim)
            sim.cut('A', 'D1', cut=False)       # A is back on the channel, disconnected
            sim.run_for(600)
            sabms = self._sabm_to_c(sim)
            self.assertLessEqual(len(sabms), sim.conn_kw['n2'] + 1)
            sim.run_for(120)
            self.assertEqual(len(self._sabm_to_c(sim)), len(sabms), 'the digi still calls B')
            self.assertEqual(sim.d_conns(), [])
            self.assertEqual(sim.digi_entries(), 0)
            self.assertEqual(sim.handler.connection_manager.link_connections, {})

    def test_target_answers_after_caller_left(self):
        with RealSim() as sim:
            self._start(sim)
            sim.cut('A', 'D1', cut=False)
            sim.cut('D1', 'C', cut=False)       # B hears the next SABM and takes the link
            sim.run_for(600)
            self.assertIsNotNone(sim.c)
            self.assertTrue(sim.c.closed, 'half link: B still connected to the digi')
            self.assertEqual(sim.d_conns(), [])
            self.assertEqual(sim.digi_entries(), 0)
            self.assertEqual(sim.handler.connection_manager.link_connections, {})
            self.assertFalse(sim.a_up())


class TestUaAgainstDisc(unittest.TestCase):
    """ 4.6: B's UA and A's DISC at the same moment; offset > 0: A's DISC later, < 0: earlier """

    OFFSETS = (-1.0, -0.3, -0.1, 0.0, 0.1, 0.3, 1.0)

    def _run(self, offset):
        with RealSim() as sim:
            held = []
            send_c = sim.medium.radios['C'].send
            hold = [True]

            def c_send(raw):
                if hold[0]:
                    held.append(raw)
                else:
                    send_c(raw)
            sim.medium.radios['C'].send = c_send
            # C gets the digi's SABM and answers UA; the UA is held back
            self.assertTrue(sim.run_until(lambda: held, max_s=60))
            self.assertEqual(decode(held[0]).ctl_byte.flag, 'UA')

            def release():
                hold[0] = False
                for raw in held:
                    send_c(raw)
                held.clear()
            steps = int(round(abs(offset) / 0.01))
            if offset <= 0:
                sim.a.conn_disco()
                sim.run_for(steps * 0.01)
                release()
            else:
                release()
                sim.run_for(steps * 0.01)
                sim.a.conn_disco()
            t_disc = sim.clock.now
            self.assertTrue(sim.run_until(lambda: sim.a.closed and (sim.c is None or sim.c.closed)
                                          and not sim.d_conns() and not sim.digi_entries(), max_s=400),
                            (sim.mon('D1')[-12:], sim.a.closed, sim.c.closed if sim.c else None,
                             len(sim.d_conns()), sim.digi_entries()))
            sim.run_for(60)
            self.assertEqual(sim.d_conns(), [])
            self.assertEqual(sim.handler.connection_manager.link_connections, {})
            # A got UA or DM for its DISC
            a_flags = [f.ctl_byte.flag for f in sim.a_rx_frames]
            self.assertTrue({'UA', 'DM'} & set(a_flags), a_flags)
            d = _d_frames(sim)
            for f in d:
                if f.ctl_byte.flag in ('SABM', 'SABME', 'UA', 'DM', 'DISC'):
                    self.assertFalse(f.payload, (f.ctl_byte.flag, f.payload))
            to_c = [f.ctl_byte.flag for f in _d_frames(sim, to=CALL_C)]
            if 'DISC' in to_c:
                self.assertNotIn('I', to_c[to_c.index('DISC'):])
            self.assertLess(sim.clock.now - t_disc, 500)

    def test_offsets(self):
        for offset in self.OFFSETS:
            with self.subTest(offset=offset):
                self._run(offset)


if __name__ == '__main__':
    unittest.main()
