"""
PRIO 65 D3b (DEV-Logs SKIZZE_PRIO65_D3_STATIONSDEBUG.md section 2): the hooks of the station debug in layer 2.
conn.diag is None (off) or an object with event(name, **values). Each hook is one 'if diag is not None' and only
reads: with diag on or off the frames on the channel are the same bit for bit (two-station simulation with
losses, REJ recovery, T1 and N2). The events carry numbers, bools and short names only (no frames, no bytes).
Calls are made up (MD<n>xxx).
"""
import unittest

import cli  # noqa: F401  (import order)
from ax25.ax25_l3.ax25Connection import AX25Conn
from test_ax25_l2_two_station_sim import Sim, _data

EVENTS = {'state', 't1_set', 't1_exp', 'n2_fail', 'resend', 'rej_tx', 'rej_rx', 'srej_tx', 'srej_rx', 'seq_err',
          'win_full', 't2_learn', 'i_tx', 'i_rx'}


class _Diag:
    """ records like DEV-Logs' station debug would queue """

    def __init__(self, case):
        self.case = case
        self.events = []

    def event(self, name, **values):
        self.case.assertIn(name, EVENTS)
        for key, value in values.items():
            self.case.assertIsInstance(value, (bool, int, float, str), (name, key, value))
            if isinstance(value, str):
                self.case.assertLessEqual(len(value), 24, (name, key, value))
        self.events.append((name, values))

    def names(self):
        return {n for n, _v in self.events}

    def of(self, name):
        return [v for n, v in self.events if n == name]


def _lossy(lost):
    """ drop the first transmission of A's I frames with these ordinals """
    state = dict(next_ns=0, ordinal=0)

    def drop(src, conf, n):
        if src != 'A' or conf['ctl_flag'] != 'I' or conf['ctl_ns'] != state['next_ns']:
            return False
        state['next_ns'] = (state['next_ns'] + 1) % 8
        state['ordinal'] += 1
        return state['ordinal'] - 1 in lost
    return drop


class TestDiagHooks(unittest.TestCase):
    def _run(self, diag_on, drop=None, frames=40, until_dead=False):
        diags = (_Diag(self), _Diag(self))
        with Sim(drop=drop, n2=5, baud=9600, maxframe=7) as sim:
            sent = []
            send = sim.chan.send

            def record(tick, src, dst, frame):
                sent.append((tick, src, bytes(frame.data_bytes)))
                return send(tick, src, dst, frame)
            sim.chan.send = record
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            if diag_on:
                sim.a.diag, sim.b.diag = diags
            data = _data(128 * frames, 7)
            sim.a.tx_raw += data
            if until_dead:
                sim.run_until(lambda: sim.a.l3_state_id < 5, max_ticks=200000)
            else:
                self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                              max_ticks=200000))
                self.assertEqual(bytes(sim.b.rx_data), data)
        return sent, diags

    def test_off_by_default(self):
        self.assertIsNone(AX25Conn.diag)
        with Sim() as sim:
            self.assertIsNone(sim.a.diag)

    def test_frames_bit_for_bit_with_and_without_diag(self):
        lost = {3, 4, 11, 20, 21, 22}
        off, _ = self._run(False, _lossy(lost))
        on, (diag_a, diag_b) = self._run(True, _lossy(lost))
        self.assertEqual(on, off)
        self.assertTrue(diag_a.events and diag_b.events)

    def test_events_of_a_rej_recovery(self):
        _sent, (diag_a, diag_b) = self._run(True, _lossy({3, 11, 20}))
        self.assertTrue({'t1_set', 'i_tx', 'rej_rx', 'resend', 'win_full'} <= diag_a.names(), diag_a.names())
        self.assertTrue({'i_rx', 'seq_err', 'rej_tx'} <= diag_b.names(), diag_b.names())
        self.assertIn('rej', {v['why'] for v in diag_a.of('resend')})
        self.assertEqual(len(diag_a.of('i_tx')), 40)                 # i_tx: first transmissions (resend is apart)
        accepted = [v for v in diag_b.of('i_rx') if v['accepted']]
        self.assertEqual(len(accepted), 40)
        self.assertTrue(all(v['len'] == 128 for v in diag_a.of('i_tx')))
        for v in diag_b.of('seq_err'):
            self.assertNotEqual(v['ns'], v['vr'])

    def _dead_peer(self, diag_on):
        """ B gets nothing more from A: T1 runs out up to N2 """
        def drop(src, conf, n):
            return src == 'A'
        diag = _Diag(self)
        with Sim(n2=3, baud=9600) as sim:
            sent = []
            send = sim.chan.send

            def record(tick, src, dst, frame):
                sent.append((tick, src, bytes(frame.data_bytes)))
                return send(tick, src, dst, frame)
            sim.chan.send = record
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            if diag_on:
                sim.a.diag = diag
            sim.chan.drop = drop
            sim.a.tx_raw += _data(128)
            sim.run_until(lambda: sim.a.n2 > 3, max_ticks=200000)
            sim.run_until(lambda: False, max_ticks=200)
        return sent, diag

    def test_frames_bit_for_bit_with_t1_and_n2(self):
        off, _ = self._dead_peer(False)
        on, diag = self._dead_peer(True)
        self.assertEqual(on, off)
        self.assertIn('t1_exp', diag.names())

    def test_events_of_a_dead_peer(self):
        """ T1 runs out up to N2: t1_exp with a rising n2, resend 't1', n2_fail """
        _sent, diag = self._dead_peer(True)
        self.assertIn('t1_exp', diag.names())
        self.assertIn('n2_fail', diag.names())
        whys = {v['why'] for v in diag.of('resend')}
        if whys:
            self.assertIn('t1', whys)                               # repeats there come from T1
        # in the data phase; R41b: after N2 the link reset calls again (S2), its T1 counts from 1 again
        n2 = [v['n2'] for v in diag.of('t1_exp') if v['state'] >= 5]
        self.assertTrue(n2)
        self.assertEqual(n2, sorted(n2))
        self.assertEqual(diag.of('n2_fail')[-1]['parm_n2'], 3)

    def test_state_events_on_disconnect(self):
        with Sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            diag_a, diag_b = _Diag(self), _Diag(self)
            sim.a.diag, sim.b.diag = diag_a, diag_b
            sim.a.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id < 5 and sim.b.l3_state_id < 5))
        for diag in (diag_a, diag_b):
            states = diag.of('state')
            self.assertTrue(states, diag.events)
            self.assertEqual(states[0]['old'], 5)
            self.assertTrue(all(v['state_name'] for v in states))

    def test_stopped_t1_gives_no_event(self):
        """ with T1 stopped (0) the state's _t1_fail runs every tick as before; that is no T1 expiry """
        with Sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            diag = _Diag(self)
            sim.a.diag = diag
            sim.a.set_T1(stop=True)
            sim.run_until(lambda: False, max_ticks=50)
        self.assertNotIn('t1_exp', diag.names())


if __name__ == '__main__':
    unittest.main()
