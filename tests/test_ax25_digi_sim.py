"""
PRIO 38 D2: PoPT's L2 digipeater in a three-station simulation (tests/digi_sim.py): A connects C via PoPT's
digi D, A and C do not hear each other. Real frames, real port receive path, real AX25DigiConnection.

These tests pin TODAY's behaviour (characterization, feature/ax25 after D1). Where today's behaviour is a
finding of DEV-AX25/berichte/BERICHT_DIGI_L2.md, the test says so and the step that changes it (D3/D4/D5)
changes the test on purpose.
"""
import random
import unittest

from digi_sim import DigiSim, CALL_A, CALL_C


def _data(n, seed):
    rnd = random.Random(seed)
    return bytes(rnd.getrandbits(8) for _ in range(n))


def _flags(frames):
    return [f.ctl_byte.flag for f in frames]


class TestManagedConnect(unittest.TestCase):
    def test_connect_through_the_digi(self):
        with DigiSim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            d = sim.mon('D1')
            # D calls C first and answers A only once C has taken the link; D's frames carry the H bit
            self.assertEqual(d[:2], [f'{CALL_A}>{CALL_C},MD2DIG-1* SABM', f'{CALL_C}>{CALL_A},MD2DIG-1* UA'])
            self.assertEqual(sim.digi_entries(), 1)
            self.assertEqual(sorted(c.l3_state_id for c in sim.d_conns()), [5, 5])
            self.assertEqual(len(sim.handler.connection_manager.link_connections), 2)

    def test_sabme_both_sides_modulo_128(self):
        # P3f (DEV-Plan-Protokoll): SABME in, SABME out (eax_request), each side its own modulus
        with DigiSim() as sim:
            sim.a._port_cfg['parm_eax_mode'] = 'try'
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=120))
            self.assertEqual(sim.mon('D1')[0], f'{CALL_A}>{CALL_C},MD2DIG-1* SABME')
            self.assertEqual((sim.a.modulo, sim.c.modulo), (128, 128))
            self.assertEqual([c.modulo for c in sim.d_conns()], [128, 128])

    def test_cross_port_by_ssid(self):
        # digi_ssid_port (default): MD2DIG-2 heard on port 1 calls C on port 2
        with DigiSim(ports=(1, 2), digi_ssid=2) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.mon('D2'), [f'{CALL_A}>{CALL_C},MD2DIG-2* SABM'])
            self.assertEqual(sim.mon('D1')[0], f'{CALL_C}>{CALL_A},MD2DIG-2* UA')
            self.assertEqual(sorted(c.port_id for c in sim.d_conns()), [1, 2])

    def test_ssid_without_port_dm_to_a(self):
        # S11/D5: SSID 0 with the rule 'ssid' picks port 0, which does not exist. Before: A got no answer at
        # all; now a DM (digi_dm_on_fail) and the port counts it
        with DigiSim(digi_ssid=0) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1')[0], f'{CALL_C}>{CALL_A},MD2DIG* DM')
            self.assertEqual(sim.d_conns(), [])
            self.assertEqual(sim.digi_entries(), 0)
            self.assertGreaterEqual(sim.ports[1].digi_snapshot()['frames']['no_port'], 1)
            self.assertFalse(sim.a_up())


class TestManagedData(unittest.TestCase):
    def test_data_both_ways_and_disconnect_by_a(self):
        n = 3000        # R41c: first data right after the UA, less waits at the digi (1000 gave no RNR any more)
        # rnr_frames_factor 1: since R41 a T1 expiry polls instead of sending the window again, so less waits at
        # the digi and 2 x MaxFrame was no longer reached in this run; the RNR path is the same with factor 1
        with DigiSim(digi_cfg=dict(rnr_frames_factor=1)) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            da, dc = _data(n, 1), _data(n, 2)
            sim.a.tx_raw += da
            sim.c.tx_raw += dc
            self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= n and len(sim.a.rx_data) >= n,
                                          max_s=1500))
            self.assertEqual(bytes(sim.c.rx_data), da)
            self.assertEqual(bytes(sim.a.rx_data), dc)
            # RNR still flows: more than factor x MaxFrame frames wait on a slow side (before D4: from 10 bytes on)
            self.assertGreater(_flags(f for _s, f in sim.medium.frames('D1')).count('RNR'), 0)
            sim.a.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.c.closed and sim.a.closed and not sim.d_conns(), max_s=120))
            self.assertEqual(sim.digi_entries(), 0)
            self.assertEqual(sim.handler.connection_manager.link_connections, {})

    def test_disconnect_by_c(self):
        with DigiSim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.c.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.c.closed and sim.a.closed and not sim.d_conns(), max_s=120))
            self.assertEqual(sim.digi_entries(), 0)
            self.assertEqual(sim.handler.connection_manager.link_connections, {})


class TestManagedTargetFails(unittest.TestCase):
    """ S10 (decision KOORDINATION-31): the caller gets a DM once the onward link fails for good. Before: no
    answer, A's repeated SABMs kept D's setup alive and A only stopped by its own N2. """

    def _dm_to_a(self, sim):
        return [f for _s, f in sim.medium.frames('D1') if f.to_call.call_str == CALL_A]

    def test_target_absent_a_gets_dm(self):
        # D's onward link ends by its N2 and takes the caller's side along in the same round: the port
        # cleanup tells A (on_cleanup). A SABM of A crossing the DM may start one more try, that ends with a
        # DM as well (last_rx_fail_sec)
        with DigiSim(c_present=False) as sim:
            self.assertTrue(sim.run_until(lambda: self._dm_to_a(sim), max_s=300))
            dm = self._dm_to_a(sim)
            self.assertEqual(_flags(dm), ['DM'])
            self.assertTrue(dm[0].is_digipeated)                    # H bit of D set
            sim.run_for(150)
            self.assertEqual(sim.digi_entries(), 0)
            self.assertFalse(sim.a_up())
            self.assertEqual(set(_flags(self._dm_to_a(sim))), {'DM'})

    def test_digi_gives_up_before_the_caller(self):
        """ R42 (Plan-Protokoll AX25-29, option A): caller N2 20, the digi's onward link tries at most 10 SABM, its
            DM reaches the caller before the caller gives up by itself """
        with DigiSim(c_present=False, n2=20) as sim:
            self.assertTrue(sim.run_until(lambda: self._dm_to_a(sim), max_s=900))
            to_c = [m for m in sim.mon('D1') if m.startswith(f'{CALL_A}>{CALL_C}') and m.split()[-1] in ('SABM', 'SABME')]
            self.assertLessEqual(len(to_c), 10)
            self.assertLess(sim.a.n2, 20)                           # the caller was still trying
            sim.run_for(60)
            self.assertFalse(sim.a_up())

    def test_target_refuses_dm_passed_on(self):
        with DigiSim(c_refuses=True) as sim:
            self.assertTrue(sim.run_until(lambda: self._dm_to_a(sim), max_s=60))
            self.assertEqual(sim.mon('C'), [f'{CALL_C}>{CALL_A},MD2DIG-1 DM'])
            self.assertEqual(_flags(self._dm_to_a(sim)), ['DM'])
            sim.run_for(60)
            self.assertEqual(sim.d_conns(), [])
            self.assertEqual(sim.digi_entries(), 0)

    def test_dm_off_as_before(self):
        with DigiSim(c_refuses=True, digi_cfg=dict(digi_dm_on_fail=False)) as sim:
            sim.run_for(120)
            self.assertEqual(self._dm_to_a(sim), [])
            self.assertGreater(_flags(f for _s, f in sim.medium.frames('A')).count('SABM'), 2)


class TestUI(unittest.TestCase):
    def test_managed_ui_repeated_once_with_h_bit(self):
        # D3 (finding M4): before, the UI went out unchanged (H bit not set), receivers took it as not repeated
        with DigiSim(a_connects=False) as sim:
            sim.send_from_a('UI')
            sim.run_for(10)
            self.assertEqual(sim.mon('D1'), [f'{CALL_A}>{CALL_C},MD2DIG-1* UI'])
            self.assertEqual(sim.digi_entries(), 0)
            self.assertEqual([f.is_digipeated for f in sim.c_rx_frames], [True])

    def test_simple_ui_repeated_once_with_h_bit(self):
        with DigiSim(digi_cfg=dict(managed_digi=False), a_connects=False) as sim:
            sim.send_from_a('UI')
            sim.run_for(10)
            self.assertEqual(sim.mon('D1'), [f'{CALL_A}>{CALL_C},MD2DIG-1* UI'])

    def test_more_than_8_vias_not_repeated(self):
        # D3 (finding S2): AX.25 allows 8 repeaters; before, any number was repeated. digi_cfg 'max_vias'
        vias = ['MD2DIG-1'] + [f'MD4XX{i}' for i in range(8)]
        for managed in (False, True):
            with DigiSim(digi_cfg=dict(managed_digi=managed), a_connects=False) as sim:
                sim.send_from_a('UI', vias=vias)
                sim.send_from_a('SABM', vias=vias)
                sim.run_for(10)
                self.assertEqual(sim.mon('D1'), [], managed)
            with DigiSim(digi_cfg=dict(managed_digi=managed, max_vias=9), a_connects=False) as sim:
                sim.send_from_a('UI', vias=vias)
                sim.run_for(10)
                self.assertEqual(len(sim.mon('D1')), 1, managed)
        vias8 = vias[:8]
        with DigiSim(digi_cfg=dict(managed_digi=False), a_connects=False) as sim:
            sim.send_from_a('UI', vias=vias8)
            sim.run_for(10)
            self.assertEqual(len(sim.mon('D1')), 1)


class TestBlockList(unittest.TestCase):
    """ D3: the port block list counts for the simple and the managed digi too (before: routing digi only) """

    def test_blocked_caller_not_digipeated(self):
        for managed in (False, True):
            for state in (1, 2):
                with DigiSim(digi_cfg=dict(managed_digi=managed), block={'MD1AAA': state}) as sim:
                    sim.send_from_a('UI')
                    sim.run_for(30)                 # A also keeps calling with SABM
                    self.assertEqual(sim.mon('D1'), [], (managed, state))
                    self.assertEqual(sim.d_conns(), [])
                    self.assertEqual(sim.digi_entries(), 0)

    def test_blocked_ui_logged_once_a_minute(self):
        # R24a: before, every blocked UI frame wrote a log book line
        from unittest import mock
        from ax25.ax25_ports import ax25Port as port_mod
        with DigiSim(digi_cfg=dict(managed_digi=False), a_connects=False, block={'MD1AAA': 1}) as sim, \
                mock.patch.object(port_mod, 'LOG_BOOK') as book:
            for _ in range(3):
                sim.send_from_a('UI')
                sim.run_for(5)
            first = book.info.call_count
            self.assertGreaterEqual(first, 1)
            sim.run_for(60)
            sim.send_from_a('UI')
            sim.run_for(5)
            self.assertEqual(book.info.call_count, 2 * first)
            self.assertEqual(sim.ports[1].digi_snapshot()['frames']['blocked'], 4)

    def test_other_caller_still_digipeated(self):
        with DigiSim(block={'MD9ZZZ': 1}) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))


class TestSimpleDigi(unittest.TestCase):
    def test_connection_end_to_end(self):
        with DigiSim(digi_cfg=dict(managed_digi=False)) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.a.tx_raw += _data(300, 3)
            self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= 300, max_s=300))
            self.assertEqual(sim.d_conns(), [])             # D holds no connection, it only repeats
            self.assertEqual(sim.digi_entries(), 0)
            self.assertTrue(all(m.split(' ')[0].endswith('*') for m in sim.mon('D1')))


if __name__ == '__main__':
    unittest.main()
