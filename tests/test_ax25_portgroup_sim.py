"""
Port group scenarios on level 2 (DEV-AX25/berichte/ANALYSE_DUALPORT.md §4.2), simulation in
tests/portgroup_sim.py: PoPT station A with a group of 3 real AX25Port objects and real L2, a plain station B,
TNCs with DCD and p-persistence, delays, losses and collisions on a virtual clock. Fixed random seeds.

S1 three receivers, 20 kB each way          S4 SDR member (rx_only) with 1.2 s latency
S2 B heard better on member 1/2 in turns    S5 the TNC of the member in use dies silently
S3 B connects to A over 3 receivers         S6 A is a digi: UI frames of B heard on 3 members
S8 busy channel: link on member 2, beacons on member 1
Not here: S7 (load), see the report.
Calls are free inventions (MD<n>xxx).
"""
import unittest
from collections import Counter
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame, Call
from ax25.ax25_ports import port_group as pg
from portgroup_sim import CALL_A, GroupSim, decode


def data(n, seed):
    return bytes((i * 7 + seed) % 251 for i in range(n))


def own_frames_at_l2(sim):
    return sum(1 for f in sim.a_rx_l2 if f.from_call.call_str == CALL_A)


def transfer(sim, n_a, n_b, max_s=3000.0):
    da, db = data(n_a, 1), data(n_b, 2)
    sim.a.tx_raw += da
    sim.b.tx_raw += db
    done = sim.run_until(lambda: len(sim.b.rx_data) >= len(da) and len(sim.a.rx_data) >= len(db), max_s=max_s)
    return done, bytes(sim.b.rx_data) == da, bytes(sim.a.rx_data) == db


def beacon(i):
    f = AX25Frame()
    f.from_call.call = CALL_A
    f.to_call.call = 'BEACON'
    f.ctl_byte.cmd = True
    f.ctl_byte.UIcByte()
    f.payload = (f'beacon {i} ' + 'x' * 60).encode()
    f.encode_ax25frame()
    return f


def flap(period, phase):
    return lambda t: 1.0 if int((t - 1000) / period) % 2 == phase else 0.2


class TestS1ThreeReceivers(unittest.TestCase):
    def test_b_to_a_20k(self):
        with GroupSim(baud=9600, seed=1) as sim:
            self.assertTrue(sim.run_until(sim.connected, max_s=60))
            self.assertEqual(transfer(sim, 0, 20000), (True, True, True))
            # 3 receptions of each frame, L2 sees it once (a REJ of A can still come from B's own T1 repeat)
            self.assertEqual(sum(f.ctl_byte.flag == 'I' for f in sim.a_rx_l2), sim.flags_from('B').count('I'))
            self.assertEqual(sim.members_on_air_together(), 0)
            self.assertEqual(own_frames_at_l2(sim), 0)
            self.assertGreater(sim.group.counters[2]['dup'], 100)

    def test_a_to_b_20k(self):
        with GroupSim(baud=9600, seed=2) as sim:
            self.assertTrue(sim.run_until(sim.connected, max_s=60))
            self.assertEqual(transfer(sim, 20000, 0), (True, True, True))
            self.assertEqual(sim.members_on_air_together(), 0)
            self.assertEqual(own_frames_at_l2(sim), 0)
            self.assertGreater(sim.group.counters[2]['echo'], 100)    # own TX heard back on the others

    def test_both_ways_1200(self):
        with GroupSim(seed=3) as sim:
            self.assertTrue(sim.run_until(sim.connected, max_s=60))
            self.assertEqual(transfer(sim, 5000, 5000), (True, True, True))
            self.assertEqual(sim.members_on_air_together(), 0)
            self.assertEqual(own_frames_at_l2(sim), 0)


class TestS2ReceptionFlips(unittest.TestCase):
    def run_mode(self, mode, seed):
        hear = {1: dict(p=flap(3, 0)), 2: dict(p=flap(3, 1)), 3: dict(p=0.0)}
        with GroupSim(group=dict(tx_mode=mode), seed=seed, hear_b=hear,
                      b_hears={1: flap(3, 0), 2: flap(3, 1), 3: 0.0}) as sim:
            self.assertTrue(sim.run_until(sim.connected, max_s=120))
            self.assertEqual(transfer(sim, 10000, 3000), (True, True, True))   # in order, nothing twice
            self.assertEqual(sim.members_on_air_together(), 0)
            self.assertEqual(own_frames_at_l2(sim), 0)
            self.assertEqual(sim.flags_from('B').count('FRMR'), 0)
            return Counter(sim.senders_of_a())

    def test_last_rx(self):
        senders = self.run_mode('last_rx', 1)
        self.assertEqual(set(senders), {'A1', 'A2'})                   # the link follows the better member

    def test_best(self):
        self.run_mode('best', 2)


class TestS3Connect(unittest.TestCase):
    def test_first_heard_sabm_is_answered_once(self):
        with GroupSim(a_calls=False, seed=1, hear_b={1: dict(p=1.0), 2: dict(p=1.0, delay=0.05),
                                                     3: dict(p=1.0, delay=0.2)}) as sim:
            self.assertTrue(sim.run_until(sim.connected, max_s=60))
            self.assertEqual(sim.flags_from('B').count('SABM'), 1)
            self.assertEqual(sim.flags_from_a().count('UA'), 1)
            self.assertEqual([f.ctl_byte.flag for f in sim.a_rx_l2], ['SABM'])   # 3 receptions, one frame
            self.assertEqual(sim.group.counters[1]['first'] + sim.group.counters[2]['dup']
                             + sim.group.counters[3]['dup'], 3)


class TestS4SdrWithLatency(unittest.TestCase):
    def test_sdr_copies_and_echoes_dropped(self):
        hear = {1: dict(p=0.9), 2: dict(p=0.9), 3: dict(p=1.0, delay=1.2, jitter=0.1)}
        with GroupSim(group=dict(rx_only=[3]), seed=4, hear_b=hear, b_hears={1: 1.0, 2: 1.0, 3: 0.0}) as sim:
            self.assertTrue(sim.run_until(sim.connected, max_s=60))
            self.assertEqual(transfer(sim, 4000, 4000), (True, True, True))
            self.assertNotIn('A3', sim.senders_of_a())                 # rx_only never sends
            self.assertGreater(sim.group.counters[3]['dup'], 10)
            self.assertGreater(sim.group.counters[3]['echo'], 10)      # our TX, 1.2 s late
            self.assertEqual(own_frames_at_l2(sim), 0)
            self.assertEqual(sim.members_on_air_together(), 0)


class TestS5MemberDiesSilently(unittest.TestCase):
    def test_link_moves_to_a_member_that_hears(self):
        hear = {1: dict(p=0.7), 2: dict(p=1.0), 3: dict(p=0.9)}
        with GroupSim(group=dict(tx_mode='last_rx'), seed=1, a_calls=False, hear_b=hear) as sim:
            self.assertTrue(sim.run_until(sim.connected, max_s=60))
            sim.a.tx_raw += data(6000, 1)
            sim.b.tx_raw += data(3000, 2)
            sim.run_for(20)
            used = Counter(sim.senders_of_a()).most_common(1)[0][0]
            sim.medium.radios[used].dead = True                        # PoPT does not notice
            self.assertTrue(sim.run_until(lambda: len(sim.a.rx_data) >= 3000 and len(sim.b.rx_data) >= 6000
                                          or sim.a.closed or sim.b.closed, max_s=1500))
            self.assertFalse(sim.a.closed or sim.b.closed)             # before: N2, link lost
            self.assertEqual((bytes(sim.b.rx_data), bytes(sim.a.rx_data)), (data(6000, 1), data(3000, 2)))


class TestS6Digi(unittest.TestCase):
    DIGI = 'MD1DIG'

    def ui(self, i):
        f = AX25Frame()
        f.from_call.call = 'MD2BBB'
        f.to_call.call = 'MD3CCC'
        via = Call()
        via.call = self.DIGI
        f.via_calls = [via]
        f.ctl_byte.cmd = True
        f.ctl_byte.UIcByte()
        f.payload = f'ui {i:02d} '.encode() + b'y' * 40
        f.encode_ax25frame()
        return bytes(f.data_bytes)

    def test_each_frame_digipeated_once(self):
        for seed in (1, 2, 3):
            hear = {1: dict(p=0.9), 2: dict(p=0.9, delay=0.05), 3: dict(p=1.0, delay=0.3)}
            with GroupSim(seed=seed, a_calls=False, digi_call=self.DIGI, hear_b=hear) as sim:
                sim.b = None                                           # no link, digi traffic only
                for i in range(20):
                    sim.medium.radios['B'].send(self.ui(i))
                    sim.run_for(4)
                sim.run_for(10)
                log = sim.medium.log
                a_tx = [t for t in log if t.sender.startswith('A')]
                rep = Counter(bytes(decode(t.raw).payload[:5]) for t in a_tx)
                self.assertTrue(all(decode(t.raw).via_calls[0].c_bit for t in a_tx))     # H bit set
                self.assertEqual(max(rep.values()), 1)                 # 3 receptions, one repeat
                clean = [bytes(decode(t.raw).payload[:5]) for t in log if t.sender == 'B'
                         and not any(o.start < t.end and t.start < o.end for o in a_tx)]
                self.assertGreater(len(clean), 10)
                self.assertTrue(set(clean) <= set(rep), seed)          # every frame heard clean is repeated
                self.assertEqual(sim.members_on_air_together(), 0)


class TestS8BusyChannel(unittest.TestCase):
    """ B (heard only on member 2, its carrier on all) sends long bursts, A answers over member 2 and sends a
    beacon over member 1 every 10 s. Frames wait in the TNCs (DCD) far longer than the estimate. """

    def run_seed(self, seed):
        hear = {1: dict(p=0.0), 2: dict(p=1.0), 3: dict(p=0.0)}
        with GroupSim(group=dict(tx_mode='last_rx'), seed=seed, a_calls=False, hear_b=hear,
                      b_hears={1: 0.0, 2: 1.0, 3: 0.0}) as sim:
            self.assertTrue(sim.run_until(sim.connected, max_s=60))
            sim.b.tx_raw += data(8000, 2)
            sim.a.tx_raw += data(2000, 1)
            i, nxt = 0, sim.clock.now
            while not (len(sim.a.rx_data) >= 8000 and len(sim.b.rx_data) >= 2000) and sim.clock.now < 1000 + 2000:
                if sim.clock.now >= nxt:
                    sim.primary.tx(beacon(i))
                    i, nxt = i + 1, nxt + 10
                sim.step()
            self.assertEqual((bytes(sim.a.rx_data), bytes(sim.b.rx_data)), (data(8000, 2), data(2000, 1)))
            return sim.members_on_air_together(), own_frames_at_l2(sim)

    def totals(self):
        res = [self.run_seed(seed) for seed in range(1, 11)]
        return sum(r[0] for r in res), sum(r[1] for r in res)

    def test_members_almost_never_on_air_together(self):
        overlaps, own = self.totals()
        # rest risk: a carrier no member can decode (collision at the member) gives no hint (report).
        # own: late echoes (held in the busy TNC longer than echo_ms) of RR/REJ. Since S7 answers the peer's poll
        # (KOORDINATION B3) a few more frames are on air: seeds 1-10 give 3 instead of 1, seeds 1-40 give 6
        # instead of 4 (overlaps 6 instead of 4), all of them late echoes, none a poll answer
        self.assertLessEqual(overlaps, 2)
        self.assertLessEqual(own, 3)

    def test_without_carrier_shift_and_echo_wait_the_scenario_breaks_the_lock(self):
        with mock.patch.object(pg, 'CARRIER_SHIFT_MAX_S', 0.0), mock.patch.object(pg, 'ECHO_WAIT_MAX_S', 0.0):
            overlaps, own = self.totals()
        self.assertGreater(overlaps, 15)
        self.assertGreater(own, 15)


if __name__ == '__main__':
    unittest.main()
