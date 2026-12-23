"""MCast server under load over real UDP on 127.0.0.1 (DEV-Multicast, bug hunt 22.12.): the real AXIP receive code
(UdpServer of test_mcast_udp) runs in its own thread like the port thread; members send unique frames and some
duplicates; one member comes back from a new UDP port; meanwhile other threads do what GUI, CLI and remote admin
do (snapshot, rows, config copy, reinit, channel move, SETAXIP). Ports from the OS (bind to port 0)."""
import random
import threading
import time

from mcast_fake import McastEnv, mcast_cfg
from test_mcast_udp import Member, UdpServer, ui_bytes, with_crc

CALLS = ('MD1AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD')
RUN_S = 6.0


class TestMcastUdpStress(McastEnv):
    anti_spam = 2

    def setUp(self):
        self.m = {c: Member(c) for c in CALLS}
        # ~250 frames/s per member on purpose: the rate limit per member (mcast_member_max_pps, test_mcast_member_rate)
        # would drop most of them and the final frame of the check; this test is about threads and duplicates
        cfg = mcast_cfg(members={c: m.addr for c, m in self.m.items()}, mcast_member_max_pps=0)
        self.server = UdpServer(self, cfg)
        self.wake_all()
        self.errors = []
        self.stop = threading.Event()

    def tearDown(self):
        self.stop.set()
        self.server.close()
        for m in self.m.values():
            m.close()

    def _guard(self, name, fn):
        def run():
            try:
                fn()
            except Exception as ex:     # noqa: collected and asserted below
                self.errors.append((name, repr(ex)))
        t = threading.Thread(target=run, name=name, daemon=True)
        t.start()
        return t

    def _port_thread(self):
        while not self.stop.is_set():
            self.server.pump(0.05)

    def _admin(self, seed):
        rng = random.Random(seed)
        srv = self.server.srv
        while not self.stop.is_set():
            op = rng.randrange(7)
            if op == 0:
                srv.mcast_snapshot()
            elif op == 1:
                srv.mcast_member_rows()
                srv.mcast_channel_rows()
            elif op == 2:
                with srv.cfg_lock():
                    cfg = srv.get_mcast_cfgs()
                    self.store.set(cfg)
                    srv.reinit_mcast_cfgs()
            elif op == 3:
                srv.move_member_to_channel(rng.choice(CALLS), 0)
            elif op == 4:
                srv.get_mcast_timeout_list()
                srv.get_channels()
            elif op == 5:
                call = rng.choice(CALLS)
                add = srv.get_member_ip(call)
                if add:
                    srv.set_member_ip(call, add, fixed=False)
            else:
                srv.get_channel_info_fm_member(rng.choice(CALLS))
            time.sleep(0.001)

    def _drain(self, members, into):
        while not self.stop.is_set():
            for call, m in list(members.items()):
                try:
                    raws = m.received()
                except OSError:
                    continue        # the old socket of the rejoining member was just closed
                into.setdefault(call, []).extend(raws)

    def test_load_with_admin_threads_and_rejoin(self):
        received = {}
        sent = {c: [] for c in CALLS}
        arrived = []                # bytes of every frame that reached mcast_rx (slow hosts lose datagrams)
        mcast_rx = self.server.srv.mcast_rx

        def counting_rx(ax25frame):
            arrived.append(bytes(ax25frame.data_bytes))
            mcast_rx(ax25frame=ax25frame)
        self.server.srv.mcast_rx = counting_rx
        threads = [self._guard('port', self._port_thread)]
        threads += [self._guard(f'admin{i}', lambda i=i: self._admin(i)) for i in range(3)]
        threads.append(self._guard('drain', lambda: self._drain(self.m, received)))
        n = 0
        dups_sent = 0
        end = time.time() + RUN_S
        rejoined = False
        while time.time() < end:
            for call, m in self.m.items():
                n += 1
                text = f'{call} {n}'.encode()
                m.sock.sendto(with_crc(ui_bytes(call, 'MD9ALL', text)), self.server.addr)
                sent[call].append(text)
                if n % 17 == 0:
                    m.sock.sendto(with_crc(ui_bytes(call, 'MD9ALL', text)), self.server.addr)
                    dups_sent += 1
            if not rejoined and time.time() > end - RUN_S / 2:
                # MD4DDD comes back from a new UDP port (NAT / restart)
                old = self.m['MD4DDD']
                new = Member('MD4DDD')
                self.m['MD4DDD'] = new
                old.close()
                rejoined = True
            time.sleep(0.004)
        time.sleep(0.5)
        self.stop.set()
        for t in threads:
            t.join(5)
            self.assertFalse(t.is_alive(), f'{t.name} hangs (deadlock?)')
        self.assertEqual(self.errors, [])
        srv = self.server.srv
        snap = srv.mcast_snapshot()
        self.assertEqual(srv.get_member_ip('MD4DDD'), self.m['MD4DDD'].addr, 'new port not learned')
        # every frame at most once per receiver: duplicates of the senders were dropped
        for call, raws in received.items():
            self.assertEqual(len(raws), len(set(raws)), f'{call} got a frame twice')
        # every duplicate that reached the server (both copies, back to back) was dropped
        dups_arrived = len(arrived) - len(set(arrived))
        self.assertGreater(dups_arrived, 0)
        self.assertGreaterEqual(snap['dups'], dups_arrived * 0.95)
        self.assertLessEqual(snap['dups'], dups_arrived)
        # after the load: one frame of each member reaches exactly the others
        for m in self.m.values():
            m.received()
        self.stop.clear()
        port = self._guard('port2', self._port_thread)
        for call, m in self.m.items():
            m.sock.sendto(with_crc(ui_bytes(call, 'MD9ALL', b'final ' + call.encode())), self.server.addr)
        got = {call: [] for call in CALLS}
        want = {call: sorted(with_crc(ui_bytes(o, 'MD9ALL', b'final ' + o.encode())) for o in CALLS if o != call)
                for call in CALLS}
        # slow hosts (pi1): load frames still queued in the server may arrive now as well; only the final ones count
        def finals(raws):
            return [r for r in raws if b'final ' in r]
        deadline = time.time() + 10         # loaded test hosts: wait until all arrived, not a fixed time
        while time.time() < deadline and any(len(got[c]) < len(want[c]) for c in CALLS):
            for call, m in self.m.items():
                got[call] += finals(m.received())
        time.sleep(0.2)
        for call, m in self.m.items():
            got[call] += finals(m.received())
        self.stop.set()
        port.join(5)
        for call in CALLS:
            self.assertEqual(sorted(got[call]), want[call], call)
        print(f'\n stress: {n} frames sent, {dups_sent} duplicates ({dups_arrived} arrived), server rx {snap["rx_pkts"]} '
              f'tx {snap["tx_pkts"]} dups {snap["dups"]}, received {sum(len(v) for v in received.values())}')

