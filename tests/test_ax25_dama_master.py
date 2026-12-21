"""
PLAN_PROTOKOLL P11a: DAMA master poll scheduler (DEV-AX25 8.4). Simulation 1 master + slaves as in 8.5:
one silent, one polls by itself, one multi connect; order, aging, N2 drop, cycle time, pause, poll load.
"""
import unittest

from ax25.ax25_ports.dama_master import DamaMaster, normalize_dama_master_cfg

POLL_AIR = 0.4      # RR command on 1200 Bd incl. TXD/tail (estimate)
ANSWER_AIR = 0.4    # RR response


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class Slave:
    """ behaviour: 'answer', 'silent', 'self_poll'; data: frames it sends on each poll """

    def __init__(self, uid, call, behaviour='answer', data=0):
        self.uid, self.call, self.behaviour, self.data = uid, call, behaviour, data
        self.polled_at = []


class Sim:
    def __init__(self, slaves, step=0.05, **cfg):
        self.clock = Clock()
        cfg.setdefault('dama_pause_every_s', 0)
        self.master = DamaMaster(cfg, clock=self.clock)
        self.slaves = {s.uid: s for s in slaves}
        for s in slaves:
            self.master.add_link(s.uid, s.call)
        self.step = step
        self.pending = []           # (time, uid, info_frames)
        self.dropped = []
        self.pauses = []
        self.master_data = set()    # uids we have I frames for

    def run(self, seconds):
        end = self.clock.now + seconds
        while self.clock.now < end:
            now = self.clock.now
            for item in [p for p in self.pending if p[0] <= now]:
                self.pending.remove(item)
                self.master.rx(item[1], final=True, info_frames=item[2])
            action = self.master.next_step(has_data=lambda uid: uid in self.master_data)
            if action and action[0] == 'drop':
                self.dropped.append((round(now, 2), action[1]))
                self.master.remove_link(action[1])
                self.slaves.pop(action[1], None)
            elif action and action[0] == 'pause':
                self.pauses.append(round(now, 2))
            elif action and action[0] == 'poll':
                uid, with_data = action[1], action[2]
                slave = self.slaves[uid]
                slave.polled_at.append(now)
                self.master_data.discard(uid)
                self.master.polled(uid, airtime_s=POLL_AIR, with_data=with_data)
                if slave.behaviour in ('answer', 'self_poll'):
                    air = ANSWER_AIR * (1 + slave.data)
                    self.master.channel_busy(now + POLL_AIR + air)
                    self.pending.append((now + POLL_AIR + air, uid, slave.data))
            self.clock.now = round(now + self.step, 6)


def _gaps(times):
    return [round(b - a, 1) for a, b in zip(times, times[1:])]


class TestCfg(unittest.TestCase):
    def test_normalize(self):
        cfg = normalize_dama_master_cfg(dict(dama_tout_s=20, dama_max_prio='x', dama_n2=0, dama_mc_rotation=1))
        self.assertEqual((cfg['dama_tout_s'], cfg['dama_max_prio'], cfg['dama_n2'], cfg['dama_mc_rotation']),
                         (10.0, 15, 1, True))


class TestScheduler(unittest.TestCase):

    def test_order_of_arrival(self):
        sim = Sim([Slave('A', 'MD1AAA'), Slave('B', 'MD2BBB'), Slave('C', 'MD3CCC')])
        sim.run(3)
        first = sorted(sim.slaves.values(), key=lambda s: s.polled_at[0])
        self.assertEqual([s.uid for s in first], ['A', 'B', 'C'])

    def test_window_closes_with_final_else_after_silence(self):
        sim = Sim([Slave('A', 'MD1AAA'), Slave('S', 'MD9SIL', 'silent')], dama_n2=50)
        sim.run(1.0)
        a, s = sim.slaves['A'], sim.slaves['S']
        self.assertAlmostEqual(s.polled_at[0] - a.polled_at[0], POLL_AIR + ANSWER_AIR, delta=0.11)
        sim.master_data.add('A')                    # A has data from now: polled in every round
        sim.run(4.0)
        self.assertAlmostEqual(a.polled_at[-1] - s.polled_at[-1], POLL_AIR + 1.0, delta=0.11)   # tout 1 s

    def test_aging_of_idle_user(self):
        sim = Sim([Slave('A', 'MD1AAA')], dama_max_prio=5)
        sim.run(40)
        gaps = _gaps(sim.slaves['A'].polled_at)
        cycle = POLL_AIR + ANSWER_AIR
        self.assertEqual(gaps[:6], [round(cycle + i, 1) for i in (1, 2, 3, 4, 5, 5)])

    def test_data_keeps_user_at_front(self):
        sim = Sim([Slave('A', 'MD1AAA', data=1), Slave('B', 'MD2BBB')])
        sim.run(30)
        a, b = sim.slaves['A'].polled_at, sim.slaves['B'].polled_at
        self.assertGreater(len(a), 3 * len(b))
        self.assertEqual(sim.master.users['A'].empty_polls, 0)
        self.assertGreater(sim.master.users['B'].empty_polls, 3)

    def test_idle_after(self):
        sim = Sim([Slave('A', 'MD1AAA')], dama_idle_after_s=30, dama_idle_poll_s=60)
        sim.run(200)
        gaps = _gaps(sim.slaves['A'].polled_at)
        self.assertAlmostEqual(gaps[-1], 60 + POLL_AIR + ANSWER_AIR, delta=0.15)
        self.assertEqual(sim.master.users['A'].state, 'inaktiv')

    def test_n2_drop_of_silent_station(self):
        sim = Sim([Slave('A', 'MD1AAA'), Slave('S', 'MD9SIL', 'silent')], dama_n2=4)
        sim.run(30)
        self.assertEqual([uid for _, uid in sim.dropped], ['S'])
        self.assertEqual(len([e for e in sim.master.events if e[1] == 'timeout']), 4)
        self.assertNotIn('S', sim.master.users)

    def test_multi_connect_one_link_per_round(self):
        """ two links of MD5MCX with data: never both in one round, the other station in between """
        sim = Sim([Slave('M1', 'MD5MCX', data=1), Slave('M2', 'MD5MCX', data=1), Slave('B', 'MD2BBB', data=1)])
        order = []
        orig = sim.master.polled

        def polled(uid, **kw):
            order.append(uid)
            orig(uid, **kw)
        sim.master.polled = polled
        sim.run(20)
        self.assertGreater(len(order), 10)
        for a, b in zip(order, order[1:]):
            self.assertFalse(a.startswith('M') and b.startswith('M'), order)

    def test_user_polling_by_itself(self):
        master = DamaMaster(dict(dama_max_poll_violations=2, dama_pause_every_s=0), clock=Clock())
        master.add_link('A', 'MD1AAA')
        self.assertIsNone(master.rx('A', poll=True))
        self.assertEqual(master.rx('A', poll=True), 'drop')
        self.assertEqual(master.users['A'].violations, 2)
        counting = DamaMaster(dict(dama_pause_every_s=0), clock=Clock())
        counting.add_link('A', 'MD1AAA')
        self.assertEqual([counting.rx('A', poll=True) for _ in range(5)], [None] * 5)

    def test_pause_for_new_connects(self):
        sim = Sim([Slave('A', 'MD1AAA', data=1)], dama_pause_every_s=10)
        sim.run(35)
        self.assertEqual(len(sim.pauses), 3)
        for gap in _gaps(sim.pauses):
            self.assertAlmostEqual(gap, 10.0, delta=1.0)        # waits for the open window, keeps the rhythm
        self.assertLess(sim.pauses[-1], 31.0)

    def test_channel_busy_holds_timer(self):
        clock = Clock()
        master = DamaMaster(dict(dama_pause_every_s=0), clock=clock)
        master.add_link('S', 'MD9SIL')
        self.assertEqual(master.next_step(), ('poll', 'S', False))
        master.polled('S', airtime_s=0.4)
        clock.now = 1.0
        master.channel_busy(3.0)                    # someone else talks until 3.0
        clock.now = 3.5
        self.assertIsNone(master.next_step())
        clock.now = 4.05
        master.next_step()
        self.assertEqual(master.users['S'].tries, 1)

    def test_cycle_stats_and_snapshot(self):
        sim = Sim([Slave('A', 'MD1AAA', data=1), Slave('B', 'MD2BBB', data=1)])
        sim.run(20)
        snap = sim.master.snapshot()
        self.assertGreater(snap['cycle_no'], 5)
        self.assertGreater(snap['cycle_time_s']['avg'], 0)
        self.assertEqual([u['call'] for u in snap['users']], ['MD1AAA', 'MD2BBB'])

    def test_poll_load(self):
        """ plan §3.0: 10 idle users polled every 15 s on 1200 Bd ~ 57 % of the channel """
        clock = Clock()
        master = DamaMaster(dict(dama_pause_every_s=0), clock=clock)
        for i in range(10):
            master.add_link(f'U{i}', f'MD{i}U')
            master.users[f'U{i}'].empty_polls = 15
        master._poll_airtime_s = 0.43
        self.assertAlmostEqual(master.poll_load(), 0.573, delta=0.01)
        clock.now = 700                             # idle: every 60 s
        self.assertAlmostEqual(master.poll_load(), 0.143, delta=0.01)


if __name__ == '__main__':
    unittest.main()
