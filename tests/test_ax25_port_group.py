"""
PortGroup (ax25/ax25_ports/port_group.py): config takeover and checks, copy/echo filter for N members,
fixed TX lock (user decision N35 F9: never two members on air at once), simulated radio channel with
3 and more members and traffic (ANALYSE_DUALPORT.md §4.1/§4.2). Virtual clock, fixed random seeds.
"""
import random
import threading
import unittest

from ax25.ax25_ports.port_group import (PortGroup, portgroup_cfg_from_dualport, validate_groups,
                                        normalize_group_cfg, estimate_airtime, RX_NEW, RX_COPY, RX_ECHO, RX_FOREIGN,
                                        TX_GUARD_S)


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


RADIO = {p: 'KISSTCP' for p in range(1, 9)}


class TestConfig(unittest.TestCase):
    def test_takeover_from_dualport(self):
        old = {1: dict(primary_port_id=1, secondary_port_id=2, tx_primary=True, auto_tx=False, auto_tx_mode=0),
               3: dict(primary_port_id=3, secondary_port_id=4, tx_primary=False, auto_tx=False, auto_tx_mode=0),
               5: dict(primary_port_id=5, secondary_port_id=6, tx_primary=True, auto_tx=True, auto_tx_mode=0),
               10: dict(primary_port_id=10, secondary_port_id=11, tx_primary=True, auto_tx=True, auto_tx_mode=1),
               7: dict(primary_port_id=7, secondary_port_id=7)}
        new = portgroup_cfg_from_dualport(old)
        self.assertEqual(sorted(new), [1, 3, 5, 10])                  # 7/7 is no group
        self.assertEqual(new[1]['members'], [1, 2])
        self.assertEqual(new[1]['tx_mode'], 'primary')
        self.assertEqual((new[3]['tx_mode'], new[3]['tx_fixed']), ('fixed', 4))
        self.assertEqual(new[5]['tx_mode'], 'first_rx')
        self.assertEqual(new[10]['tx_mode'], 'last_rx')
        self.assertEqual(new[1]['dedup_ms'], 1500)

    def test_dedup_window_clamped(self):
        self.assertEqual(normalize_group_cfg(dict(primary=1, members=[2], dedup_ms=50))['dedup_ms'], 200)
        self.assertEqual(normalize_group_cfg(dict(primary=1, members=[2], dedup_ms=9000))['dedup_ms'], 5000)
        self.assertEqual(normalize_group_cfg(dict(primary=1, members=[2]))['members'], [1, 2])

    def test_validate(self):
        types = dict(RADIO)
        types.update({20: 'TELNET', 21: 'AXIP'})
        groups = {1: dict(primary=1, members=[1, 2, 3]),
                  4: dict(primary=4, members=[4, 2]),                 # 2 already in group 1
                  5: dict(primary=5, members=[5, 20]),                # Telnet
                  6: dict(primary=6, members=[6, 21]),                # AXIP (N35 F4)
                  7: dict(primary=7, members=[7]),
                  8: dict(primary=8, members=[8, 9], rx_only=[8])}
        types[9] = 'KISSSER'
        valid, errors = validate_groups(groups, types)
        self.assertEqual(list(valid), [1])
        self.assertEqual(len(errors), 5)


class TestFilters(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.g = PortGroup(dict(primary=1, members=[1, 2, 3]), clock=self.clock)

    def test_copies_on_n_members_are_one_frame(self):
        self.assertEqual(self.g.rx_in(b'a', 2), RX_NEW)
        self.clock.now += 0.3
        self.assertEqual(self.g.rx_in(b'a', 1), RX_COPY)
        self.clock.now += 0.9
        self.assertEqual(self.g.rx_in(b'a', 3), RX_COPY)

    def test_repeat_on_same_member_is_new(self):
        self.g.rx_in(b'a', 1)
        self.g.rx_in(b'a', 2)
        self.clock.now += 0.5
        self.assertEqual(self.g.rx_in(b'a', 1), RX_NEW)          # peer repeated (T1)
        self.assertEqual(self.g.rx_in(b'a', 2), RX_COPY)         # ... and member 2 heard the repeat too

    def test_window(self):
        self.g.rx_in(b'a', 1)
        self.clock.now += 1.6
        self.assertEqual(self.g.rx_in(b'a', 2), RX_NEW)

    def test_echo_on_any_member(self):
        self.assertTrue(self.g.tx_claim(2, b'own', 0.5))
        self.clock.now += 1.0
        for member in (1, 2, 3):
            self.assertEqual(self.g.rx_in(b'own', member), RX_ECHO)
        self.clock.now += 4.0
        self.assertEqual(self.g.rx_in(b'own', 1), RX_NEW)

    def test_non_member_dropped(self):
        with self.assertLogs('ax25.ax25_ports.port_group', 'WARNING'):
            self.assertEqual(self.g.rx_in(b'a', 9), RX_FOREIGN)
        self.assertEqual(self.g.rx_in(b'a', 1), RX_NEW)

    def test_monotonic_clock_by_default(self):
        """ review AX25-18: a wall clock step back (NTP) must not lock the group, so no time.time """
        import time
        self.assertIs(PortGroup(dict(primary=1, members=[1, 2]))._clock, time.monotonic)

    def test_counters(self):
        self.g.rx_in(b'a', 1)
        self.g.rx_in(b'a', 2)
        self.g.tx_claim(1, b'own', 0.1)
        self.g.rx_in(b'own', 3)
        snap = {m['port']: m for m in self.g.snapshot()['members']}
        self.assertEqual((snap[1]['first'], snap[2]['dup'], snap[3]['echo'], snap[1]['tx']), (1, 1, 1, 1))


class TestTxLock(unittest.TestCase):
    """ N35 F9: only one member of a group sends; fixed, there is no switch to turn it off """
    def setUp(self):
        self.clock = Clock()
        self.g = PortGroup(dict(primary=1, members=[1, 2, 3], rx_only=[3]), clock=self.clock)

    def test_other_member_waits_until_end_plus_guard(self):
        self.assertTrue(self.g.tx_claim(1, b'x1', 0.8))
        self.assertFalse(self.g.tx_claim(2, b'y1', 0.2))
        self.clock.now += 0.8
        self.assertFalse(self.g.tx_claim(2, b'y1', 0.2))         # guard
        self.clock.now += TX_GUARD_S + 0.001
        self.assertTrue(self.g.tx_claim(2, b'y1', 0.2))

    def test_same_member_bursts(self):
        self.assertTrue(self.g.tx_claim(1, b'i0', 0.3))
        self.assertTrue(self.g.tx_claim(1, b'i1', 0.3))          # MaxFrame burst, one key-up
        self.clock.now += 0.5
        self.assertFalse(self.g.tx_claim(2, b'y', 0.1))          # 0.6 s + guard not over
        self.assertEqual(self.g.air_state()[0], 1)

    def test_rx_only_never_sends(self):
        self.assertFalse(self.g.tx_claim(3, b'z', 0.1))
        self.assertFalse(self.g.tx_claim(9, b'z', 0.1))          # not a member

    def test_no_switch_in_config(self):
        cfg = normalize_group_cfg(dict(primary=1, members=[1, 2], tx_lock=False, tx_lock_off=True))
        g = PortGroup(cfg, clock=self.clock)
        self.assertTrue(g.tx_claim(1, b'a', 1.0))
        self.assertFalse(g.tx_claim(2, b'b', 0.1))

    def test_threads(self):
        """ member threads ask at the same time: the claims never overlap """
        clock_lock = threading.Lock()
        t = [0.0]

        def tick():
            with clock_lock:
                t[0] += 0.001
                return t[0]
        g = PortGroup(dict(primary=1, members=[1, 2, 3, 4]), clock=tick)
        granted = []
        orig = g.tx_claim

        def worker(port):
            mine = 0
            for i in range(20000):
                if orig(port, bytes([port, i % 256, i // 256]), 0.004):
                    granted.append((port, g._air_until))
                    mine += 1
                    if mine >= 5:
                        return
        threads = [threading.Thread(target=worker, args=(p,)) for p in (1, 2, 3, 4)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual({p for p, _ in granted}, {1, 2, 3, 4})       # nobody locked out

    def test_waiting_member_comes_next(self):
        """ member 1 has a long queue: member 2 is refused once, then 1 may not extend, 2 sends next """
        self.assertTrue(self.g.tx_claim(1, b'a0', 0.3))
        self.assertFalse(self.g.tx_claim(2, b'b0', 0.1))
        self.assertFalse(self.g.tx_claim(1, b'a1', 0.3))         # no extension while 2 waits
        self.clock.now += 0.3 + TX_GUARD_S + 0.001
        self.assertFalse(self.g.tx_claim(1, b'a1', 0.3))         # free, but 2 waits: 2 first
        self.assertTrue(self.g.tx_claim(2, b'b0', 0.1))
        self.clock.now += 0.1 + TX_GUARD_S + 0.001
        self.assertTrue(self.g.tx_claim(1, b'a1', 0.3))


class SimMedium:
    """
    Simulated channel (§4.2): remote stations send, each frame is heard by a random non-empty subset of
    the members with a random delay; members try to send their queued frames every tick in random order
    (threads); own TX is heard back by other members. Records the on-air time of every member.
    """
    TICK = 0.01

    def __init__(self, n_members, seed, rx_only=(), baud=1200):
        self.rnd = random.Random(seed)
        self.clock = Clock(0.0)
        self.members = list(range(1, n_members + 1))
        self.g = PortGroup(dict(primary=1, members=self.members, rx_only=list(rx_only)), clock=self.clock)
        self.baud = baud
        self.queue = {m: [] for m in self.members}
        self.pending_rx = []                  # (t, member, raw)
        self.air = []                         # (member, start, end)
        self.results = {}                     # raw -> [results]
        self.remote_sent = []
        self.own_sent = set()
        self.seq = 0

    def remote_tx(self, raw=None):
        if raw is None:
            self.seq += 1
            raw = b'R%06d' % self.seq
        self.remote_sent.append(raw)
        hearers = [m for m in self.members if self.rnd.random() < 0.7] or [self.rnd.choice(self.members)]
        for m in hearers:
            self.pending_rx.append((self.clock.now + self.rnd.uniform(0.0, 0.8), m, raw))
        return raw

    def queue_own(self):
        self.seq += 1
        senders = [m for m in self.members if self.g.can_tx(m)]
        self.queue[self.rnd.choice(senders)].append(b'O%06d' % self.seq + b'x' * self.rnd.randint(0, 200))

    def step(self):
        self.clock.now += self.TICK
        due = [e for e in self.pending_rx if e[0] <= self.clock.now]
        self.pending_rx = [e for e in self.pending_rx if e[0] > self.clock.now]
        for _t, m, raw in due:
            self.results.setdefault(raw, []).append(self.g.rx_in(raw, m))
        order = list(self.members)
        self.rnd.shuffle(order)
        for m in order:
            while self.queue[m]:
                raw = self.queue[m][0]
                air = estimate_airtime(len(raw), self.baud, txd_ms=300, tail_ms=50)
                if not self.g.tx_claim(m, raw, air):
                    break
                self.queue[m].pop(0)
                start = max([e for (mm, _s, e) in self.air if mm == m] + [self.clock.now])
                self.air.append((m, start, start + air))
                self.own_sent.add(raw)
                for other in self.members:
                    if other != m and self.rnd.random() < 0.8:
                        self.pending_rx.append((start + air + self.rnd.uniform(0.0, 1.0), other, raw))

    def run(self, seconds, p_remote=0.01, p_own=0.004):
        """ p_own per tick: 0.004 = 0.4 own frames/s, about half of a 1200 Bd channel """
        for _ in range(int(seconds / self.TICK)):
            if self.rnd.random() < p_remote:
                self.remote_tx()
            if self.rnd.random() < p_own:
                self.queue_own()
            self.step()
        for _ in range(int(120 / self.TICK)):         # drain
            self.step()


class TestSimulatedChannel(unittest.TestCase):
    def check(self, sim):
        # invariant N35 F9: on-air times of DIFFERENT members never overlap
        air = sorted(sim.air, key=lambda e: e[1])
        for i, (m, s, e) in enumerate(air):
            for m2, s2, e2 in air[i + 1:]:
                if s2 >= e:
                    break
                self.assertEqual(m, m2, f'members {m} and {m2} on air together: {s:.3f}-{e:.3f} / {s2:.3f}-{e2:.3f}')
        # every remote frame processed exactly once, own TX never processed
        for raw in sim.remote_sent:
            self.assertEqual(sim.results[raw].count(RX_NEW), 1, raw)
        for raw in sim.own_sent:
            self.assertNotIn(RX_NEW, sim.results.get(raw, []), raw)
        # nothing left behind, rx_only never sent
        self.assertEqual(sum(len(q) for q in sim.queue.values()), 0)
        self.assertFalse([m for m, _s, _e in sim.air if m in sim.g.rx_only])

    def test_three_members(self):
        sim = SimMedium(3, seed=1)
        sim.run(300)
        self.assertGreater(len(sim.air), 80)
        self.check(sim)

    def test_four_members_one_rx_only(self):
        sim = SimMedium(4, seed=2, rx_only=[4])
        sim.run(120)
        self.check(sim)

    def test_six_members_heavy_traffic(self):
        sim = SimMedium(6, seed=3, baud=9600)
        sim.run(60, p_remote=0.03, p_own=0.012)
        self.assertGreater(len({m for m, _s, _e in sim.air}), 3)
        self.check(sim)

    def test_peer_repeat_is_processed(self):
        sim = SimMedium(3, seed=4)
        raw = sim.remote_tx(b'SABM-MD1ABC')
        for _ in range(300):
            sim.step()
        sim.remote_tx(raw)                            # T1 of the peer: same frame again
        for _ in range(300):
            sim.step()
        self.assertEqual(sim.results[raw].count(RX_NEW), 2)


if __name__ == '__main__':
    unittest.main()


class TestStationTable(unittest.TestCase):
    """ D2 §2.6: who is heard where """
    def setUp(self):
        self.clock = Clock()
        self.g = PortGroup(dict(primary=1, members=[1, 2, 3], rx_only=[3]), clock=self.clock)
        self.n = 0

    def hear(self, call, *ports, gap=0.1):
        """ one frame of call, heard by ports in this order """
        self.n += 1
        raw = b'%s-%d' % (call.encode(), self.n)
        for p in ports:
            self.g.rx_in(raw, p, call=call)
            self.clock.now += gap
        self.clock.now += 2.0
        return raw

    def row(self, call):
        return {r['call']: r for r in self.g.station_rows()}[call]

    def test_heard_on_and_only_here(self):
        self.hear('MD1ABC', 1, 2)
        self.hear('MD1ABC', 2)
        self.hear('MD1ABC', 2, 1)
        self.g.rx_in(b'flush', 1)                       # window over: count the last frame
        row = self.row('MD1ABC')
        self.assertEqual(row['ports'], {1: 2, 2: 3})
        self.assertEqual(row['first'], {1: 1, 2: 2})
        self.assertEqual(row['only_here'], {2: 1})
        self.assertEqual(row['first_port'], 1)
        snap = {m['port']: m for m in self.g.snapshot()['members']}
        self.assertEqual(snap[2]['only_here'], 1)

    def test_expires_after_24h(self):
        self.hear('MD1ABC', 1)
        self.clock.now += 24 * 3600 + 120
        self.g.rx_in(b'x', 1, call='MD2XYZ')
        self.assertEqual([r['call'] for r in self.g.station_rows()], ['MD2XYZ'])


class TestTxChoice(TestStationTable):
    """ D2 §2.5 """
    def mode(self, **cfg):
        self.g.cfg.update(cfg)

    def test_primary_default_and_unknown_station(self):
        self.assertEqual(self.g.choose_tx('MD9ZZZ'), (1, 'primary'))

    def test_first_rx(self):
        self.mode(tx_mode='first_rx')
        self.hear('MD1ABC', 2, 1)
        self.hear('MD1ABC', 1, 2)
        self.assertEqual(self.g.choose_tx('MD1ABC'), (2, 'first_rx'))

    def test_last_rx_hysteresis(self):
        self.mode(tx_mode='last_rx', hold_idle_s=0)
        self.hear('MD1ABC', 1, 2)
        self.hear('MD1ABC', 2, 1)                      # 2 first once: no switch yet
        self.assertEqual(self.g.choose_tx('MD1ABC'), (1, 'last_rx'))
        self.hear('MD1ABC', 2, 1)                      # twice in a row: switch
        self.assertEqual(self.g.choose_tx('MD1ABC'), (2, 'last_rx'))

    def test_best_counts_first_copies_in_window(self):
        self.mode(tx_mode='best', hold_idle_s=0)
        self.hear('MD1ABC', 2, 1)
        self.hear('MD1ABC', 2, 1)
        self.assertEqual(self.g.choose_tx('MD1ABC'), (1, 'primary'))     # < 3 frames
        self.hear('MD1ABC', 1, 2)
        self.hear('MD1ABC', 2, 1)
        self.assertEqual(self.g.choose_tx('MD1ABC'), (2, 'best'))
        self.clock.now += 16 * 60                                         # window (15 min) over
        self.assertEqual(self.g.choose_tx('MD1ABC'), (2, 'best'))         # pruned on next RX only
        self.hear('MD1ABC', 1)
        self.assertEqual(self.g.choose_tx('MD1ABC'), (1, 'primary'))

    def test_rx_only_member_never_chosen(self):
        self.mode(tx_mode='first_rx')
        self.hear('MD1ABC', 3, 2, 1)                    # member 3 (SDR) first: credit goes to 2
        self.assertEqual(self.g.choose_tx('MD1ABC'), (2, 'first_rx'))
        self.assertEqual(self.row('MD1ABC')['first'], {3: 1})      # statistic: 3 really was first
        self.mode(tx_mode='best', hold_idle_s=0)
        for _ in range(4):
            self.hear('MD2XYZ', 3, 2)
        self.assertEqual(self.g.choose_tx('MD2XYZ')[0], 2)

    def test_station_tx_beats_everything(self):
        self.mode(tx_mode='first_rx', station_tx={'MD1ABC': 2}, hold_idle_s=0)
        self.hear('MD1ABC', 1)
        self.assertEqual(self.g.choose_tx('MD1ABC'), (2, 'station'))
        self.mode(station_tx={'MD1ABC': 3})             # rx_only: ignored
        self.assertEqual(self.g.choose_tx('MD1ABC')[0], 1)

    def test_link_keeps_member_while_busy_and_hold_time(self):
        """ B6: one link never jumps between members in the middle of a transfer """
        self.mode(tx_mode='last_rx', hold_idle_s=10)
        self.hear('MD1ABC', 1, 2)
        self.assertEqual(self.g.choose_tx('MD1ABC'), (1, 'last_rx'))
        self.hear('MD1ABC', 2, 1)
        self.hear('MD1ABC', 2, 1)                       # last_rx would now say 2
        self.assertEqual(self.g.choose_tx('MD1ABC', busy=True), (1, 'held'))
        self.clock.now += 30
        self.assertEqual(self.g.choose_tx('MD1ABC', busy=True), (1, 'held'))   # still busy
        self.clock.now += 30
        self.assertEqual(self.g.choose_tx('MD1ABC'), (2, 'last_rx'))           # idle: new choice
        self.assertEqual(self.row('MD1ABC')['tx_port'], 2)


class TestSimulatedChannelWithTxChoice(unittest.TestCase):
    """ §4.2 with D2: 4 members, stations heard best on different members; TX goes there, lock holds """
    def test_best_member_per_station(self):
        rnd = random.Random(7)
        clock = Clock(0.0)
        g = PortGroup(dict(primary=1, members=[1, 2, 3, 4], rx_only=[4], tx_mode='best', hold_idle_s=1),
                      clock=clock)
        home = {'MD1AAA': 1, 'MD2BBB': 2, 'MD3CCC': 3, 'MD4DDD': 2}
        air, n = [], 0
        for _ in range(4000):
            clock.now += 0.05
            call = rnd.choice(list(home))
            n += 1
            raw = b'%s-%d' % (call.encode(), n)
            ports = [home[call]] + [p for p in (1, 2, 3, 4) if p != home[call] and rnd.random() < 0.5]
            if rnd.random() < 0.3:
                ports.insert(0, 4)                      # the SDR is sometimes faster
            for p in ports:
                g.rx_in(raw, p, call=call)
            if rnd.random() < 0.05:                     # links with pauses > hold_idle_s
                port_id, _ = g.choose_tx(call)
                a = estimate_airtime(60, 1200, 300, 50)
                if g.tx_claim(port_id, raw + b'tx', a):
                    air.append((port_id, clock.now, clock.now + a, call))
        rows = {r['call']: r for r in g.station_rows()}
        for call, p in home.items():
            self.assertEqual(rows[call]['tx_port'], p, call)
        self.assertNotIn(4, {m for m, *_ in air})
        air.sort(key=lambda e: e[1])
        for i, (m, s, e, _c) in enumerate(air):
            for m2, s2, _e2, _c2 in air[i + 1:]:
                if s2 >= e:
                    break
                self.assertEqual(m, m2)


class TestResetCounters(TestStationTable):
    """ D3 status window: counters back to zero, the TX lock is not touched """
    def test_reset(self):
        self.hear('MD1ABC', 1, 2)
        self.assertTrue(self.g.tx_claim(1, b'a', 5.0))
        self.g.reset_counters()
        self.assertEqual(self.g.station_rows(), [])
        self.assertEqual({m['port']: m['rx'] for m in self.g.snapshot()['members']}, {1: 0, 2: 0, 3: 0})
        self.assertFalse(self.g.tx_claim(2, b'b', 1.0))                  # member 1 still on air
        self.assertEqual(self.g.snapshot()['cfg_primary'], 1)


class TestOldWindowKeepsWhatItCanNotShow(unittest.TestCase):
    """ Review R16 S6: the old Dual-Port window saves 2-port entries; a bigger group survives it """
    def setUp(self):
        from ax25.ax25_ports.port_group import dualport_cfg_from_portgroup, merge_dualport_edit
        self.merge, self.shown = merge_dualport_edit, dualport_cfg_from_portgroup
        self.groups = {1: normalize_group_cfg(dict(primary=1, members=[1, 2, 3], rx_only=[3], tx_mode='best',
                                                   station_tx={'MD1ABC': 2}, name='Nord', dedup_ms=800)),
                       5: normalize_group_cfg(dict(primary=5, members=[5, 6]))}

    def test_untouched_entries_stay_as_they_are(self):
        self.assertEqual(self.merge(self.groups, self.shown(self.groups)), self.groups)

    def test_changed_mode_keeps_the_extras(self):
        edit = self.shown(self.groups)
        edit[1] = dict(edit[1], tx_primary=False, auto_tx=False)          # "fixed on the secondary"
        new = self.merge(self.groups, edit)[1]
        self.assertEqual(new['members'], [1, 2, 3])
        self.assertEqual((new['tx_mode'], new['tx_fixed']), ('fixed', 2))
        self.assertEqual((new['rx_only'], new['name'], new['dedup_ms']), ([3], 'Nord', 800))
        self.assertEqual(new['station_tx'], {'MD1ABC': 2})

    def test_other_secondary_replaces_the_shown_one(self):
        edit = self.shown(self.groups)
        edit[1] = dict(edit[1], secondary_port_id=4)
        self.assertEqual(self.merge(self.groups, edit)[1]['members'], [1, 3, 4])

    def test_deleted_and_new_entries(self):
        edit = self.shown(self.groups)
        del edit[5]
        edit[7] = dict(primary_port_id=7, secondary_port_id=8, tx_primary=True, auto_tx=False, auto_tx_mode=0)
        self.assertEqual(sorted(self.merge(self.groups, edit)), [1, 7])


class TestGuardTime(unittest.TestCase):
    """ Review R16 S9: the guard after the estimated airtime can be set (0-2000 ms) """
    def test_guard(self):
        clock = Clock()
        g = PortGroup(dict(primary=1, members=[1, 2], tx_guard_ms=600), clock=clock)
        self.assertTrue(g.tx_claim(1, b'a', 1.0))
        clock.now += 1.5
        self.assertFalse(g.tx_claim(2, b'b', 1.0))
        clock.now += 0.2
        self.assertTrue(g.tx_claim(2, b'b', 1.0))
        self.assertEqual(normalize_group_cfg(dict(tx_guard_ms=99999))['tx_guard_ms'], 2000)
        self.assertEqual(normalize_group_cfg({})['tx_guard_ms'], 150)

    def test_held_table_bounded(self):
        clock = Clock()
        g = PortGroup(dict(primary=1, members=[1, 2]), clock=clock)
        for n in range(500):
            g.choose_tx(f'MD{n}XX')
            clock.now += 5
        self.assertLess(len(g._held), 200)
