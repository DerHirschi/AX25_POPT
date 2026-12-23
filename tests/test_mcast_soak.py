"""MCast soak run (DEV-Multicast, bug hunt 22.12.): several stations with real L2 connections (SimConn, R42 state
machine) talk through ONE real MCast server (ax25Multicast: address learning, member timeout, duplicate filter,
forwarding). The network between stations and server loses and duplicates datagrams; a member drops out and comes
back (same or new address). Virtual clock, no sockets, no threads.

Calls MD<n>xxx, RFC 5737 addresses, UDP ports 10093+n.
"""
import random
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports import ax25Multicast as mcast_mod
from mcast_fake import IP_A, IP_B, IP_C, IP_D, McastEnv, mcast_cfg
from test_ax25_l2_two_station_sim import TICK, Clock, SimConn, _data

SRV = 'SRV'


class Station:
    def __init__(self, name, call, add):
        self.name = name
        self.call = call
        self.add = add
        self.online = True
        self.conns = {}         # peer call -> SimConn
        self.rx_raw = []        # (tick, raw) every datagram that reached the station
        self.foreign = 0        # frames not addressed to this station (normal on a MCast channel)


class Mesh:
    """ Stations <-> one MCast server. Every datagram: station -> server, server -> each channel member. """

    def __init__(self, env, stations, seed=1, loss=0.0, dup=0.0, dup_delay=(1, 30), delay=1,
                 dup_legs=('up', 'down')):
        self.env = env
        self.clock = Clock()
        self.tick = 0
        self.rng = random.Random(seed)
        self.loss = loss
        self.dup = dup
        self.dup_delay = dup_delay
        self.dup_legs = dup_legs
        self.down_dup = None     # (probability, delay range) extra for server -> station
        self.delay = delay
        self.st = {s.name: s for s in stations}
        self.queue = []         # (tick, dst, raw, src_add)  dst = SRV or station name
        self.to_offline = 0     # server copies that went to an address nobody listens on
        self.server_tx = []     # (tick, call, add)
        self.ui = []
        srv = env.srv
        # server clocks -> virtual time
        srv._dup._clock = self.clock.time
        for lim in (srv._welcome, srv._new_report, srv._spoof_limit, srv._ip_change_limit,
                    srv._member_rate, srv._rate_report):
            lim._clock = self.clock.time
        self._patches = [mock.patch.object(mcast_mod, 'time', SimpleNamespace(time=self.clock.time))]
        env.port.tx_multicast = self._srv_tx
        env.port.send_UI_frame = self._srv_ui

    # --- context
    def __enter__(self):
        from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT
        self._patches += [mock.patch.object(m, 'time', SimpleNamespace(time=self.clock.time))
                          for m in (ax25Connection, ax25_L3_StateTab, ax25RTT)]
        for p in self._patches:
            p.start()
        import logging
        logging.disable(logging.WARNING)
        return self

    def __exit__(self, *exc):
        import logging
        for p in self._patches:
            p.stop()
        logging.disable(logging.NOTSET)
        return False

    # --- network
    def _send(self, dst, raw, src_add=None, delay=None):
        if self.rng.random() < self.loss:
            return
        d = self.delay if delay is None else delay
        self.queue.append((self.tick + d, dst, raw, src_add))
        leg = 'up' if dst == SRV else 'down'
        if self.dup and leg in self.dup_legs and self.rng.random() < self.dup:
            self.queue.append((self.tick + d + self.rng.randint(*self.dup_delay), dst, raw, src_add))
        elif self.down_dup and leg == 'down' and self.rng.random() < self.down_dup[0]:
            self.queue.append((self.tick + d + self.rng.randint(*self.down_dup[1]), dst, raw, src_add))

    def _srv_tx(self, frame):
        add = tuple(frame.axip_add)
        self.server_tx.append((self.tick, frame.from_call.call_str, add))
        for st in self.st.values():
            if st.add == add:
                if not st.online:
                    self.to_offline += 1
                self._send(st.name, bytes(frame.data_bytes))
                return
        self.to_offline += 1

    def _srv_ui(self, own_call, add_str, text, axip_add=None, **_kw):
        self.ui.append((self.tick, own_call, add_str, tuple(axip_add or ()), bytes(text)))
        return True

    # --- stations
    def connect(self, a, b, **kw):
        sa, sb = self.st[a], self.st[b]
        conn = SimConn(sa.call, sb.call, incoming=False, **kw)
        conn.own_port = SimpleNamespace(port_id=0, port_typ='AXIP')
        sa.conns[sb.call] = conn
        return conn

    def conn(self, a, b):
        return self.st[a].conns.get(self.st[b].call)

    def _station_rx(self, st, raw):
        st.rx_raw.append((self.tick, raw))
        frame = AX25Frame()
        frame.decode_ax25frame(raw)
        if frame.to_call.call_str != st.call:
            st.foreign += 1
            return
        peer = frame.from_call.call_str
        conn = st.conns.get(peer)
        if conn is None or conn.closed:
            if frame.get_frame_conf()['ctl_mon_str'].startswith('SABM'):
                conn = SimConn(st.call, peer, incoming=True)
                conn.own_port = SimpleNamespace(port_id=0, port_typ='AXIP')
                st.conns[peer] = conn
                conn.set_T1()
                conn.set_T3()
            else:
                return
        conn.handle_rx(frame)

    def _station_tx(self, st, conn):
        if self.clock.now < conn.t2:
            return
        snd = list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)
        if not snd:
            return
        conn.tx_buf_ctl = []
        conn.tx_buf_2send = []
        conn.REJ_is_set = False
        for frame in snd:
            frame.encode_ax25frame()
            if st.online:
                self._send(SRV, bytes(frame.data_bytes), src_add=st.add)

    def step(self):
        due = [q for q in self.queue if q[0] <= self.tick]
        self.queue = [q for q in self.queue if q[0] > self.tick]
        for _t, dst, raw, src_add in due:
            if dst == SRV:
                frame = AX25Frame()
                frame.decode_ax25frame(raw)
                frame.axip_add = src_add
                self.env.rx(frame)
            else:
                st = self.st[dst]
                if st.online:
                    self._station_rx(st, raw)
        for st in self.st.values():
            for conn in list(st.conns.values()):
                if conn.closed:
                    continue
                conn.exec_cron()
                self._station_tx(st, conn)
        self.tick += 1
        self.clock.now += TICK

    def run_until(self, cond, max_s):
        end = self.tick + int(max_s / TICK)
        while not cond():
            if self.tick >= end:
                return False
            self.step()
        return True

    def run_for(self, seconds):
        end = self.tick + int(seconds / TICK)
        while self.tick < end:
            self.step()


NAMES = {'A': ('MD1AAA', (IP_A, 10094)), 'B': ('MD2BBB', (IP_B, 10095)),
         'C': ('MD3CCC', (IP_C, 10096)), 'D': ('MD4DDD', (IP_D, 10097)),
         'E': ('MD5EEE', ('192.0.2.50', 10100)), 'F': ('MD6FFF', ('192.0.2.60', 10101))}
CHANNELS = {0: ['MD1AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD'], 1: ['MD5EEE', 'MD6FFF']}
REALISTIC = dict(dup_delay=(1, 5), dup_legs=('down',))   # network duplicates arrive shortly after the original


class SoakBase(McastEnv):
    anti_spam = 2               # factory value
    timeout_min = 2             # mcast_member_timeout, short for the dropout cases

    def make_mesh(self, **kw):
        cfg = mcast_cfg(members={call: add for call, add in NAMES.values()}, channels=CHANNELS,
                        mcast_member_timeout=self.timeout_min)
        self.make_server(cfg)
        self.wake_all()
        mesh = Mesh(self, [Station(n, c, a) for n, (c, a) in NAMES.items()], **kw)
        for call in self.store.cfg['mcast_axip_list']:
            self.srv._mcast_member_timeout[call] = mesh.clock.now
        return mesh

    @staticmethod
    def linked(mesh, a, b):
        ca, cb = mesh.conn(a, b), mesh.conn(b, a)
        return ca is not None and cb is not None and ca.l3_state_id == 5 and cb.l3_state_id == 5

    def transfer(self, mesh, a, b, data, max_s):
        ca = mesh.conn(a, b)
        ca.tx_raw += data
        ok = mesh.run_until(lambda: bytes(mesh.conn(b, a).rx_data).endswith(data), max_s)
        return ok


class TestSoak(SoakBase):
    def test_two_pairs_lossy_with_duplicates(self):
        """ A->B and C->D at the same time, 5 % loss and 5 % duplicates (delayed 0.1-3 s) on every leg """
        with self.make_mesh(seed=7, loss=0.05, dup=0.05, **REALISTIC) as mesh:
            mesh.connect('A', 'B')
            mesh.connect('C', 'D')
            ok = mesh.run_until(lambda: self.linked(mesh, 'A', 'B') and self.linked(mesh, 'C', 'D'), 300)
            self.assertTrue(ok, 'no links')
            total_ab, total_cd = b'', b''
            for rnd in range(6):
                d1, d2 = _data(2000, rnd), _data(1500, rnd + 50)
                mesh.conn('A', 'B').tx_raw += d1
                mesh.conn('C', 'D').tx_raw += d2
                mesh.conn('D', 'C').tx_raw += d1[:300]
                total_ab += d1
                total_cd += d2
                ok = mesh.run_until(lambda: bytes(mesh.conn('B', 'A').rx_data) == total_ab
                                    and bytes(mesh.conn('D', 'C').rx_data) == total_cd, 3600)
                self.assertTrue(ok, f'round {rnd}: AB {len(mesh.conn("B", "A").rx_data)}/{len(total_ab)} '
                                    f'CD {len(mesh.conn("D", "C").rx_data)}/{len(total_cd)}')
            self.assertEqual(bytes(mesh.conn('C', 'D').rx_data), b''.join(_data(2000, r)[:300] for r in range(6)))
            snap = self.srv.mcast_snapshot()
            print(f'\n soak: {round(mesh.tick * TICK)} s virtual, server rx {snap["rx_pkts"]} tx {snap["tx_pkts"]} '
                  f'dups {snap["dups"]}, to offline {mesh.to_offline}, foreign B {mesh.st["B"].foreign}')
            self.assertEqual(mesh.to_offline, 0)
            self.assertEqual(snap['spoofed'], 0)


class TestSoakSeeds(SoakBase):
    seeds = range(30)

    def test_many_seeds(self):
        """ 3 links in 2 channels, 10 % loss on every leg, duplicates on the way up (any delay up to 1.9 s, the
            server filter's job) and on the way down (0.1-0.5 s): every transfer exact, no frame crosses into the
            other channel, nothing goes to an address nobody listens on """
        stats = []
        for seed in self.seeds:
            with self.subTest(seed=seed):
                with self.make_mesh(seed=100 + seed, loss=0.10, dup=0.10, dup_delay=(1, 19),
                                    dup_legs=('up',)) as mesh:
                    mesh.down_dup = (0.10, (1, 5))
                    mesh.connect('A', 'B')
                    mesh.connect('C', 'D')
                    mesh.connect('E', 'F')
                    ok = mesh.run_until(lambda: all(self.linked(mesh, a, b) for a, b in ('AB', 'CD', 'EF')), 600)
                    self.assertTrue(ok, 'no links')
                    d1, d2, d3 = _data(4000, seed), _data(3000, seed + 9), _data(2500, seed + 17)
                    want = {('B', 'A'): d1, ('A', 'B'): d2, ('D', 'C'): d2, ('C', 'D'): d3, ('F', 'E'): d3}
                    for (rx, tx), data in want.items():
                        mesh.conn(tx, rx).tx_raw += data
                    ok = mesh.run_until(lambda: all(len(mesh.conn(r, s).rx_data) >= len(d)
                                                    for (r, s), d in want.items()), 7200)
                    self.assertTrue(ok, f'seed {seed} incomplete')
                    for (rx, tx), data in want.items():
                        self.assertEqual(bytes(mesh.conn(rx, tx).rx_data), data, f'{tx}->{rx}')
                    self.assertEqual(mesh.to_offline, 0)
                    for name in 'EF':
                        self.assertEqual(mesh.st[name].foreign, 0, f'{name} got frames of channel 0')
                    stats.append((seed, round(mesh.tick * TICK), self.srv.mcast_snapshot()['dups']))
        print('\n seeds (seed, s, dups):', stats)


class TestDropout(SoakBase):
    def _pair(self, mesh):
        mesh.connect('C', 'D')
        self.assertTrue(mesh.run_until(lambda: self.linked(mesh, 'C', 'D'), 300), 'no link')

    def test_short_dropout_transfer_completes(self):
        """ C (sender) offline 40 s inside the member timeout: link survives, data exact """
        with self.make_mesh(seed=3) as mesh:
            self._pair(mesh)
            data = _data(30000, 1)
            mesh.conn('C', 'D').tx_raw += data
            mesh.run_for(5)
            self.assertLess(len(mesh.conn('D', 'C').rx_data), len(data), 'transfer already done')
            mesh.st['C'].online = False
            mesh.run_for(40)
            mesh.st['C'].online = True
            ok = mesh.run_until(lambda: bytes(mesh.conn('D', 'C').rx_data) == data, 1800)
            self.assertTrue(ok, f'{len(mesh.conn("D", "C").rx_data)}/{len(data)}')

    def test_receiver_dropout_and_back_new_port(self):
        """ D (receiver) offline 40 s, comes back from another UDP port (NAT): the server learns the new port
            from D's next frame and the transfer completes """
        with self.make_mesh(seed=4) as mesh:
            self._pair(mesh)
            data = _data(30000, 2)
            mesh.conn('C', 'D').tx_raw += data
            mesh.run_for(5)
            self.assertLess(len(mesh.conn('D', 'C').rx_data), len(data), 'transfer already done')
            mesh.st['D'].online = False
            mesh.run_for(40)
            mesh.st['D'].add = (IP_D, 10099)
            mesh.st['D'].online = True
            ok = mesh.run_until(lambda: bytes(mesh.conn('D', 'C').rx_data) == data, 1800)
            self.assertTrue(ok, f'{len(mesh.conn("D", "C").rx_data)}/{len(data)}')
            self.assertEqual(self.srv.get_member_ip('MD4DDD'), (IP_D, 10099))

    def test_long_dropout_server_stops_sending(self):
        """ D offline longer than the member timeout: after the timeout the server sends nothing more to D """
        with self.make_mesh(seed=5) as mesh:
            self._pair(mesh)
            mesh.conn('A', 'B') or mesh.connect('A', 'B')
            mesh.st['D'].online = False
            mesh.conn('C', 'D').tx_raw += _data(500, 3)
            mesh.run_for(self.timeout_min * 60 + 5)
            before = mesh.to_offline
            mesh.conn('A', 'B').tx_raw += _data(500, 4)
            mesh.run_for(120)
            to_d = [s for s in mesh.server_tx if s[2] == NAMES['D'][1] and s[0] > mesh.tick - 1150]
            self.assertEqual(to_d, [], 'server still sends to the timed out member')
            self.assertEqual(mesh.to_offline, before)

    def test_long_dropout_restart_new_address(self):
        """ C gone longer than the timeout (its PoPT restarts, new IP): D gave up the link; C connects again from
            the new address and the transfer works both ways """
        with self.make_mesh(seed=6) as mesh:
            self._pair(mesh)
            mesh.st['C'].online = False
            mesh.conn('D', 'C').tx_raw += _data(400, 5)
            mesh.run_for(self.timeout_min * 60 + 30)
            self.assertNotEqual(mesh.conn('D', 'C').l3_state_id, 5, 'D still linked to a gone station')
            c = mesh.st['C']
            c.conns.clear()
            c.add = ('198.51.100.33', 10098)
            c.online = True
            mesh.connect('C', 'D')
            ok = mesh.run_until(lambda: self.linked(mesh, 'C', 'D'), 600)
            self.assertTrue(ok, f'no new link, C state {mesh.conn("C", "D").l3_state_id}')
            data = _data(2000, 6)
            mesh.conn('C', 'D').tx_raw += data
            mesh.conn('D', 'C').tx_raw += data
            # D still had 400 bytes queued for the old link: they arrive first
            ok = mesh.run_until(lambda: bytes(mesh.conn('D', 'C').rx_data).endswith(data)
                                and bytes(mesh.conn('C', 'D').rx_data) == _data(400, 5) + data, 1800)
            self.assertTrue(ok)
            self.assertEqual(self.srv.get_member_ip('MD3CCC'), ('198.51.100.33', 10098))


if __name__ == '__main__':
    unittest.main()
