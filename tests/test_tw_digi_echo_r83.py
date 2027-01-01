"""
DEV-Testwache R83, digipeater test (KOORDINATION>TESTWACHE-237, user point 2), against
doc/protokolle/digipeater.md section 3: PoPT repeats with a digi SSID that is NOT its station's SSID (station
MD2DIG, digi MD2DIG-1 / MD2DIG-2, SSID = sending port) and hears its own repeat again (own SSID in the path, H set).
Such an echo is never a new link, a connect, a second digi link or a frame of an existing link - L2 and L3 digi,
every own SSID.
Real port, AX25Conn and ConnectionManager of D (tests/node_e2e_sim.py); D hears every frame it sends again after
0.2 s on its receiving port (tests/tw_digi_helpers.EchoNodeSim). Bank and simulator only. Calls MD<n>xxx.
"""
import unittest

from node_e2e_sim import CALL_A, CALL_C, STATION
from tw_digi_helpers import EchoNodeSim, ctl_u, decoded, raw_frame

DATA_A = bytes(range(256)) * 3
DATA_C = bytes(reversed(range(256))) * 3


def _flags(raws):
    return [decoded(r).ctl_byte.flag for r in raws]


class TestLinkWithEcho(unittest.TestCase):
    """ 3.3: connect, data both ways, disconnect - with every frame of D heard back - as without echo """

    def _run(self, mode, ssid):
        with EchoNodeSim(mode=mode, ports=(0, 1, 2), digi_ssid=ssid) as sim:
            most_conns, most_entries = [0], [0]

            def watch():
                most_conns[0] = max(most_conns[0], len(sim.d_conns()))
                most_entries[0] = max(most_entries[0], sim.digi_entries())
                return sim.a_up() and sim.c_up()
            self.assertTrue(sim.run_until(watch, max_s=120))
            sim.a.tx_raw += DATA_A
            sim.c.tx_raw += DATA_C

            def done():
                watch()
                return len(sim.c.rx_data) >= len(DATA_A) and len(sim.a.rx_data) >= len(DATA_C)
            self.assertTrue(sim.run_until(done, max_s=900))
            self.assertEqual(bytes(sim.c.rx_data), DATA_A)
            self.assertEqual(bytes(sim.a.rx_data), DATA_C)
            sim.a.conn_disco()

            def gone():
                watch()
                return sim.a.closed and sim.c.closed and not sim.d_conns()
            self.assertTrue(sim.run_until(gone, max_s=300))
            sim.run_for(10)
            self.assertGreater(len(sim.echoes), 10)
            self.assertEqual(most_conns[0], 2 if mode == 'l3' else 0)
            self.assertLessEqual(most_entries[0], 1 if mode == 'l3' else 0)
            self.assertEqual(sim.digi_entries(), 0)
            sent = [decoded(r) for r in sim.d_sent()]
            self.assertNotIn('FRMR', [f.ctl_byte.flag for f in sent])
            # D never answered as its station, and nobody got a DM before the disconnect
            self.assertEqual([f for f in sent if f.from_call.call_str == STATION], [])
            self.assertEqual(sim.errors.lines, [])

    def test_l3_digi_ssid_1(self):
        self._run('l3', 1)

    def test_l3_digi_ssid_2(self):
        self._run('l3', 2)

    def test_l2_digi_ssid_1(self):
        self._run('l2', 1)

    def test_l2_digi_ssid_2(self):
        self._run('l2', 2)


class TestColdEcho(unittest.TestCase):
    """ 3.2: echoes heard without anything before: nothing goes out, no link, no digi entry """

    def _silent(self, mode, raw, ssid=1):
        with EchoNodeSim(mode=mode, ports=(0, 1, 2), digi_ssid=ssid, echo=False) as sim:
            sim.a.closed = True         # A does not call here
            sim.hear(raw)
            sim.run_for(15)
            self.assertEqual(_flags(sim.d_sent()), [])
            self.assertEqual(sim.d_conns(), [])
            self.assertEqual(sim.digi_entries(), 0)
            self.assertEqual(sim.errors.lines, [])

    def test_connect_to_own_station_heard_back(self):
        # A>MD2DIG via MD2DIG-n*: our own repeat to our own station - not a connect of the station
        for mode in ('l2', 'l3'):
            for own in (f'{STATION}-1', f'{STATION}-2'):
                for flag in ('SABM', 'SABME'):
                    with self.subTest(mode=mode, own=own, flag=flag):
                        self._silent(mode, raw_frame(CALL_A, STATION, [own], (0,), ctl_u(flag), None))

    def test_onward_sabm_heard_back(self):
        # the SABM the L3 digi sends to C, heard back: no second digi link
        for mode in ('l2', 'l3'):
            for own in (f'{STATION}-1', f'{STATION}-2'):
                with self.subTest(mode=mode, own=own):
                    self._silent(mode, raw_frame(CALL_A, CALL_C, [own], (0,), ctl_u('SABM'), None))

    def test_second_own_ssid_next(self):
        # A>C,MD2DIG-1*,MD2DIG-2: heard back, it is not a new link for MD2DIG-2 (L3)
        for first, second in ((1, 2), (2, 1)):
            with self.subTest(first=first, second=second):
                raw = raw_frame(CALL_A, CALL_C, [f'{STATION}-{first}', f'{STATION}-{second}'], (0,),
                                ctl_u('SABM'), None)
                self._silent('l3', raw, ssid=second)

    def test_i_frame_to_a_heard_back(self):
        # C>A,MD2DIG-1* I: a frame of the digi to A, heard back, is no frame for a link C - A
        for mode in ('l2', 'l3'):
            with self.subTest(mode=mode):
                raw = raw_frame(CALL_C, CALL_A, [f'{STATION}-1'], (0,), b'\x10', 0xF0, b'x', cmd=True)
                self._silent(mode, raw)


class TestEchoDuringLiveLink(unittest.TestCase):
    """ 3.2: the echo of a UA or an I frame the digi sent to A reaches D while the link runs: the digi's link to
    C must not take it (same two calls, same path) """

    def test_ua_and_i_echo_not_taken_by_the_c_side(self):
        with EchoNodeSim(mode='l3', ports=(0, 1), digi_ssid=1, echo=False) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=120))
            sim.run_for(5)
            before = len(sim.d_sent())
            c_side = [c for c in sim.d_conns() if c.to_call_str == CALL_C][0]
            vs_vr = (c_side.vs, c_side.vr)
            # what D sent to A, heard back: UA and an I frame N(S)=0 with data
            sim.hear(raw_frame(CALL_C, CALL_A, [f'{STATION}-1'], (0,), ctl_u('UA'), None, cmd=False))
            sim.hear(raw_frame(CALL_C, CALL_A, [f'{STATION}-1'], (0,), b'\x10', 0xF0, b'echo', cmd=True))
            sim.run_for(20)
            self.assertEqual((c_side.vs, c_side.vr), vs_vr)
            self.assertEqual(bytes(sim.c.rx_data), b'')
            self.assertEqual(bytes(sim.a.rx_data), b'')
            after = [decoded(r) for r in sim.d_sent()[before:]]
            self.assertEqual([f for f in after if f.ctl_byte.flag in ('FRMR', 'DM', 'DISC', 'SABM', 'SABME')], [])
            self.assertTrue(sim.a_up() and sim.c_up())
            self.assertEqual(len(sim.d_conns()), 2)


if __name__ == '__main__':
    unittest.main()
