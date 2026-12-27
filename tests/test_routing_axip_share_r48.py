"""
NETROM-107 (KOORDINATION, operation 2.127.63): two node programs of one sysop behind the same IP and UDP port.
Detection (only neighbours that send broadcasts themselves), warning, lock of the auto links after 3 anomalies,
rechecks at growing intervals, release by hand; configured links only get the warning (lock_fixed off).
Counter-checks (condition a): node + box of one PoPT instance on one address, two SSIDs of one base call, NAT with
a changing source port, different UDP ports, detection off.
Addresses: RFC 5737; calls are free inventions.
"""
import sys
import time
import unittest
import unittest.mock
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec
from core.routing.axip_share import HINT_EN
from core.routing.config import norm_share_addr, normalize_axip_share_cfg, normalize_routing_cfg, getNew_routing_cfg
from tests import test_routing_sim as rsim

ADDR = ('192.0.2.10', 10093)
NODE1, NODE2 = 'MD2AAA', 'MD3BBB'
T0 = time.time()           # the second tick of the engine uses the real clock; set again before each test
#                            (a broad run imports the module long before it runs: a stale T0 falls out of the window)


class _Base(unittest.TestCase):
    auto = True
    cfg = dict(lock=True)          # the lock is off by default (R48); these tests check it switched on

    def setUp(self):
        global T0
        T0 = time.time()
        mod = sys.modules.get(type(self).__module__)
        if mod is not None and getattr(mod, 'T0', None) is not None:
            mod.T0 = T0                 # a module that imported T0 (from ... import T0) reads the fresh one
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [(NODE1, rsim.INP), (NODE2, rsim.INP)])
        for peer in self.eng.db.peers:
            peer.auto = self.auto
        self.share = self.eng.axip_share
        self.share.configure(self.cfg)

    def peer(self, call):
        return self.eng.db.find_peer(call, 0)

    def both_broadcast(self, now=None, addr2=ADDR, call2=NODE2):
        now = T0 if now is None else now
        self.share.broadcast(NODE1, 0, ADDR, now)
        self.share.broadcast(call2, 0, addr2, now + 1)

    def anomalies(self, num, now=None, crossing=True):
        """num anomalies, the last one a crossing one (L3 frame of the other call) unless crossing is False"""
        now = T0 + 10 if now is None else now
        for i in range(num):
            kind = 'foreign_l3' if crossing and i == num - 1 else 'l3rtt_timeout'
            self.share.anomaly(NODE1 if i % 2 else NODE2, 0, kind, now + i)

    def changes(self):
        return [x for _t, k, x in self.eng.db.changes if k == 'link']


class TestDetectAndLock(_Base):

    def test_warning_without_lock_below_three_anomalies(self):
        self.both_broadcast()
        self.anomalies(2)
        self.assertTrue(any('same AXIP address' in x and HINT_EN in x for x in self.changes()))
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], 'warn')

    def test_lock_after_three_anomalies(self):
        self.peer(NODE1).conn = rsim.FakeConn(self.eng, 'MD1NOD', NODE1)
        self.peer(NODE1).set_link_state('up')
        self.eng.links._requests.clear()
        self.both_broadcast()
        self.anomalies(3)
        for call in (NODE1, NODE2):
            self.assertTrue(self.share.locked(self.peer(call)))
            self.assertFalse(self.eng.links.needs_l2_link(self.peer(call)))
        self.assertEqual([a for a, _c in self.eng.links._requests], ['disconnect'])
        self.assertIn(HINT_EN, self.peer(NODE1).conn.l3_disco_why)
        snap = self.share.snapshot(self.peer(NODE2))
        self.assertEqual((snap['share_state'], snap['share_calls']), ('locked', [NODE1, NODE2]))
        self.assertEqual(snap['share_next_check'], T0 + 12 + 10 * 60)

    def test_down_failed_alone_does_not_count(self):
        self.both_broadcast()
        for i in range(5):
            self.share.link_down(NODE1, 0, T0 + 100 * i)        # one link, minutes apart: no cross down
        self.assertFalse(self.share.locked(self.peer(NODE1)))

    def test_cross_down_counts(self):
        self.both_broadcast()
        for i in range(3):
            self.share.link_down(NODE1, 0, T0 + 300 * i)
            self.share.link_down(NODE2, 0, T0 + 300 * i + 20)
        self.assertTrue(self.share.locked(self.peer(NODE1)))

    def test_foreign_l3_counts(self):
        self.peer(NODE1).conn = SimpleNamespace(axip_add=ADDR)     # the frames come on NODE1's link from ADDR
        self.both_broadcast()
        for i in range(3):
            self.share.foreign_l3(self.peer(NODE1), NODE2, T0 + 5 + i)
        self.assertTrue(self.share.locked(self.peer(NODE1)))

    def test_rechecks_and_release(self):
        self.both_broadcast()
        self.anomalies(3)
        lock = dict(self.share.locks[(0,) + ADDR])
        # first check: both still sent there -> next step, 30 min
        self.share.heard(NODE1, 0, ADDR, lock['next_check'] - 5)
        self.share.heard(NODE2, 0, ADDR, lock['next_check'] - 4)
        self.share.tick(lock['next_check'])
        lock2 = self.share.locks[(0,) + ADDR]
        self.assertEqual((lock2['stage'], lock2['next_check']), (1, lock['next_check'] + 30 * 60))
        # second check: only one call -> free
        self.share.heard(NODE1, 0, ADDR, lock2['next_check'] - 5)
        self.share.tick(lock2['next_check'])
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertTrue(any('lock ended' in x for x in self.changes()))

    def test_relapse_goes_on_with_the_next_step(self):
        self.both_broadcast()
        self.anomalies(3)
        self.share.tick(T0 + 11 * 60)               # nothing heard since: free (stage 0)
        self.both_broadcast(T0 + 20 * 60)
        self.anomalies(3, T0 + 21 * 60)
        self.assertEqual(self.share.locks[(0,) + ADDR]['stage'], 1)

    def test_release_by_hand(self):
        self.both_broadcast()
        self.anomalies(3)
        self.eng._gui_action('axip_unlock', NODE2, None)
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertTrue(any('released by sysop' in x for x in self.changes()))

    def test_locked_auto_caller_is_refused_and_ended(self):
        self.both_broadcast()
        self.anomalies(3)
        self.eng.links._requests.clear()
        conn = SimpleNamespace(is_incoming_conn=True, my_call_str='MD1NOD', to_call_str=NODE1, port_id=0,
                               axip_add=ADDR, l3_disco_why='')
        self.assertIs(self.eng.claim_auto_link(conn, 0xCF, b'\xff'), False)
        self.assertEqual(self.eng.links._requests[-1], ('disconnect_conn', conn))
        self.assertIn('locked', conn.l3_disco_why)

    def test_snapshot_fields_in_the_peer_row(self):
        self.both_broadcast()
        self.anomalies(3)
        self.eng._axip_share_tick()
        rows = {p['call']: p for p in self.eng.db.snapshot(with_nodes=False)['peers']}
        self.assertEqual(rows[NODE1]['share_state'], 'locked')
        self.assertTrue(rows[NODE1]['share_hint'])


class TestBridgeAndNat(_Base):
    """KOORDINATION 23.12.: L3RTT timeouts alone never lock; allowed addresses (bridges); NAT without a fixed port"""

    def test_bridge_two_nodes_only_l3rtt_does_not_lock(self):
        self.both_broadcast()
        self.anomalies(8, crossing=False)
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], 'warn')

    def test_counter_check_one_crossing_anomaly_locks(self):
        self.both_broadcast()
        self.anomalies(3, crossing=True)
        self.assertTrue(self.share.locked(self.peer(NODE1)))

    def test_allowed_address_neither_warns_nor_locks(self):
        self.share.configure(dict(lock=True, allow=['192.0.2.10:10093']))
        self.both_broadcast()
        self.anomalies(5)
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], '')
        self.assertFalse(self.changes())

    def test_allowing_ends_a_lock(self):
        self.both_broadcast()
        self.anomalies(3)
        self.assertTrue(self.share.locked(self.peer(NODE1)))
        self.share.configure(dict(lock=True, allow=['192.0.2.10:10093']))
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertTrue(any('address allowed' in x for x in self.changes()))

    def test_other_address_allowed_still_locks(self):
        self.share.configure(dict(lock=True, allow=['192.0.2.10:10094']))
        self.both_broadcast()
        self.anomalies(3)
        self.assertTrue(self.share.locked(self.peer(NODE1)))

    def test_nat_call_that_moved_never_counts_as_shared(self):
        # CGNAT: NODE1 gets a new source port, NODE2 gets NODE1's old public address
        self.share.broadcast(NODE1, 0, ADDR, T0)
        self.share.broadcast(NODE1, 0, ('192.0.2.10', 10095), T0 + 60)
        self.share.broadcast(NODE2, 0, ADDR, T0 + 120)
        self.share.broadcast(NODE1, 0, ADDR, T0 + 180)       # and back again: still not stable
        self.anomalies(5, T0 + 200)
        self.assertFalse([x for x in self.changes() if 'same AXIP address' in x])
        self.assertFalse(self.share.locked(self.peer(NODE2)))


class TestSecurityR48(unittest.TestCase):
    """SECURITY>NETROM-15: calls are bound to an address only over their own L2 link from there; a NODES UI with
    any source call and any (forged) source address binds nothing. Scenarios of the hunt, with real links."""
    VICTIM, VICTIM_ADDR = 'MD2VIC', ('192.0.2.10', 10093)
    ATT1, ATT2, ATT_ADDR = 'MD6ATK', 'MD7ATK', ('203.0.113.66', 10094)
    OTHER, OTHER_ADDR = 'MD3OTH', ('198.51.100.20', 10095)

    def setUp(self):
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [(c, rsim.INP) for c in (self.VICTIM, self.ATT1, self.ATT2,
                                                                                  self.OTHER)])
        for peer in self.eng.db.peers:
            peer.auto = True
        self.share = self.eng.axip_share
        self.share.configure(dict(lock=True))      # off by default in R48; the hardening is checked switched on

    def peer(self, call):
        return self.eng.db.find_peer(call, 0)

    def link(self, call, addr):
        conn = rsim.FakeConn(self.eng, 'MD1NOD', call)
        conn.axip_add = addr
        self.peer(call).conn = conn
        return conn

    def ui(self, call, addr):
        self.eng._handle(('ui', 0, dict(from_call_str=call, to_call_str='NODES', via_calls_str='', axip_add=addr,
                                        payload=codec.encode_nodes_broadcast(call[:6], []))))

    def l3rtt(self, call, origin, num=3):
        frame = codec.build_l3(origin, codec.L3RTT_CALL, 2, codec.l4_header(0, 0, 0, 0, codec.OP_INFO) + b'BROAD')
        for _ in range(num):
            self.eng.l3.rx_frame(self.peer(call), frame)

    def two_programs(self, call1, call2, addr):
        """a real case: both links from one address, both broadcast, L3 frames of the other on a link"""
        self.link(call1, addr)
        self.link(call2, addr)
        self.ui(call1, addr)
        self.ui(call2, addr)
        self.l3rtt(call1, call2)
        self.assertIn((0,) + addr, self.share.locks)

    def test_forged_ui_with_own_call_from_victim_address_binds_nothing(self):
        self.link(self.VICTIM, self.VICTIM_ADDR)
        self.link(self.ATT1, self.ATT_ADDR)
        self.ui(self.VICTIM, self.VICTIM_ADDR)
        self.ui(self.ATT1, self.VICTIM_ADDR)            # forged UDP sender
        self.l3rtt(self.ATT1, self.VICTIM)              # on the attacker's own link
        self.assertFalse(self.share.locked(self.peer(self.VICTIM)))
        self.assertFalse(self.share.locks)

    def test_counter_check_real_second_program_locks(self):
        self.two_programs(self.VICTIM, self.ATT1, self.VICTIM_ADDR)
        self.assertTrue(self.share.locked(self.peer(self.VICTIM)))

    def test_victim_call_from_locked_address_is_not_taken_into_the_lock(self):
        self.link(self.OTHER, self.OTHER_ADDR)
        self.ui(self.OTHER, self.OTHER_ADDR)
        self.two_programs(self.ATT1, self.ATT2, self.ATT_ADDR)
        self.ui(self.OTHER, self.ATT_ADDR)              # NODES UI with the victim's call from the locked address
        self.assertFalse(self.share.locked(self.peer(self.OTHER)))
        self.peer(self.OTHER).conn = None
        conn = SimpleNamespace(is_incoming_conn=True, my_call_str='MD1NOD', to_call_str=self.OTHER, port_id=0,
                               axip_add=self.OTHER_ADDR, l3_disco_why='')
        self.eng.claim_auto_link(conn, 0xCF, b'\xff')
        self.assertNotIn('locked', conn.l3_disco_why)          # not refused for the lock (auto rules aside)
        self.assertFalse(self.share.locked_call(self.OTHER, 0, self.OTHER_ADDR))

    def test_lock_stays_and_unlock_hits_after_ui_from_elsewhere(self):
        self.two_programs(self.VICTIM, self.ATT1, self.VICTIM_ADDR)
        self.ui(self.VICTIM, self.ATT_ADDR)
        self.assertTrue(self.share.locked(self.peer(self.VICTIM)))
        self.eng._gui_action('axip_unlock', self.VICTIM, None)
        self.assertFalse(self.share.locks)

    def test_unlock_by_address(self):
        self.two_programs(self.VICTIM, self.ATT1, self.VICTIM_ADDR)
        self.eng._gui_action('axip_unlock', '192.0.2.10:10093', None)
        self.assertFalse(self.share.locks)

    def test_forged_heard_keeps_the_lock_only_until_the_trial(self):
        self.two_programs(self.VICTIM, self.ATT1, self.VICTIM_ADDR)
        key = (0,) + self.VICTIM_ADDR
        for _ in range(4):
            lock = self.share.locks.get(key)
            if lock is None:
                break
            self.share.heard(self.VICTIM, 0, self.VICTIM_ADDR, lock['next_check'] - 60)
            self.share.heard(self.ATT1, 0, self.VICTIM_ADDR, lock['next_check'] - 30)
            self.share.tick(lock['next_check'])
        self.assertNotIn(key, self.share.locks)
        self.assertTrue(any('free on trial' in x for _t, k, x in self.eng.db.changes if k == 'link'))

    def test_blind_link_variant_b_victim_held_not_ended(self):
        """SECURITY>NETROM-16: a blind L2 link with a forged sender at the victim's address and L3 frames of the
        victim on it: only the attacker's call is locked; the victim's running link stays (held: no new one)"""
        self.link(self.VICTIM, self.VICTIM_ADDR)
        self.peer(self.VICTIM).set_link_state('up')
        self.link(self.ATT1, self.VICTIM_ADDR)
        self.eng.links._requests.clear()
        self.ui(self.VICTIM, self.VICTIM_ADDR)
        self.ui(self.ATT1, self.VICTIM_ADDR)
        self.l3rtt(self.ATT1, self.VICTIM)
        victim, att = self.peer(self.VICTIM), self.peer(self.ATT1)
        self.assertFalse(self.share.locked(victim))
        self.assertTrue(self.share.held(victim) and self.share.locked(att))
        self.assertEqual([c.to_call_str for a, c in self.eng.links._requests if a == 'disconnect'], [self.ATT1])
        self.assertFalse(self.eng.links.needs_l2_link(victim))
        snap = self.share.snapshot(victim)
        self.assertEqual((snap['share_state'], snap['share_reason']), ('warn', 'address locked, link kept'))

    def test_crossing_down_locks_both(self):
        self.link(self.VICTIM, self.VICTIM_ADDR)
        self.link(self.ATT1, self.VICTIM_ADDR)
        self.ui(self.VICTIM, self.VICTIM_ADDR)
        self.ui(self.ATT1, self.VICTIM_ADDR)
        now = time.time()
        for i in range(3):
            self.share.link_down(self.VICTIM, 0, now + 300 * i, axip=self.VICTIM_ADDR)
            self.share.link_down(self.ATT1, 0, now + 300 * i + 20, axip=self.VICTIM_ADDR)
        self.assertTrue(self.share.locked(self.peer(self.VICTIM)) and self.share.locked(self.peer(self.ATT1)))

    def test_tables_bounded_against_unsolicited_uis(self):
        for i in range(3000):
            self.ui(f'MD{i % 10}X{i % 1000:03d}'[:6], (f'198.51.100.{i % 250 + 1}', 10093 + i // 250))
            self.share.heard(f'MD{i % 10}Y{i % 1000:03d}'[:6], 0, self.VICTIM_ADDR)
        self.assertEqual((len(self.share._heard), len(self.share._calls), len(self.share._addr_of)), (0, 0, 0))


class TestHostNamesAndWarnEnd(_Base):
    """Testwache H48-CORE-3/4: a host name counts by its IP from the port cache; the warning ends with its cause"""

    def test_host_name_counts_as_its_ip(self):
        self.share.resolve = lambda port_id, host: '192.0.2.10' if host == 'node.example.net' else ''
        self.share.broadcast(NODE1, 0, ('node.example.net', 10093), T0)
        self.share.broadcast(NODE2, 0, ADDR, T0 + 1)
        self.assertTrue(any('same AXIP address' in x for x in self.changes()))

    def test_counter_check_unknown_host_gives_no_key(self):
        self.share.broadcast(NODE1, 0, ('node.example.net', 10093), T0)
        self.share.broadcast(NODE2, 0, ADDR, T0 + 1)
        self.assertFalse(self.changes())

    def test_warning_ends_when_the_second_call_is_gone(self):
        self.both_broadcast()
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], 'warn')
        self.share.broadcast(NODE1, 0, ADDR, T0 + 40 * 60)      # NODE2 silent longer than the window
        with unittest.mock.patch('core.routing.axip_share.time.time', return_value=T0 + 40 * 60):
            self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], '')

    def test_warning_ends_when_detection_is_switched_off(self):
        self.both_broadcast()
        self.share.configure(dict(enabled=False))
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], '')


class TestConfiguredLinks(_Base):
    """condition c: links in the config only get the warning, unless lock_fixed"""
    auto = False

    def test_only_warning(self):
        self.both_broadcast()
        self.anomalies(5)
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertTrue(self.eng.links.needs_l2_link(self.peer(NODE1)))
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], 'warn')

    def test_lock_fixed_switch(self):
        self.share.configure(dict(lock=True, lock_fixed=True))
        self.both_broadcast()
        self.anomalies(3)
        self.assertTrue(self.share.locked(self.peer(NODE1)))


class TestCounterChecks(_Base):

    def test_node_and_box_on_one_address(self):
        # PoPT instance: the node broadcasts, the box only connects (heard, no broadcast)
        self.share.broadcast(NODE1, 0, ADDR, T0)
        self.share.heard('MD3BOX', 0, ADDR, T0 + 1)
        self.anomalies(5)
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertFalse([x for x in self.changes() if 'same AXIP address' in x])

    def test_two_ssids_of_one_base_call(self):
        self.share.broadcast('MD2AAA-1', 0, ADDR, T0)
        self.share.broadcast('MD2AAA-7', 0, ADDR, T0 + 1)
        self.anomalies(5)
        self.assertFalse([x for x in self.changes() if 'same AXIP address' in x])

    def test_nat_changing_source_port(self):
        for i in range(5):
            self.share.broadcast(NODE1, 0, ('192.0.2.10', 10093 + i), T0 + i)
        self.assertFalse([x for x in self.changes() if 'same AXIP address' in x])

    def test_different_udp_ports(self):
        self.both_broadcast(addr2=('192.0.2.10', 10094))
        self.anomalies(5)
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertFalse([x for x in self.changes() if 'same AXIP address' in x])

    def test_old_broadcast_outside_the_window(self):
        self.share.broadcast(NODE1, 0, ADDR, T0)
        self.share.broadcast(NODE2, 0, ADDR, T0 + 31 * 60)
        self.assertFalse([x for x in self.changes() if 'same AXIP address' in x])

    def test_detection_off(self):
        self.share.configure(dict(enabled=False))
        self.both_broadcast()
        self.anomalies(5)
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertFalse(self.changes())


class TestFactoryLock(_Base):
    """R48: lock on by default again (Security accepted the hardening with variant b)"""
    cfg = {}

    def test_factory_locks(self):
        self.both_broadcast()
        self.anomalies(3)
        self.assertTrue(self.share.locks)

    def test_counter_check_switched_off_only_warns(self):
        self.share.configure(dict(lock=False))
        self.both_broadcast()
        self.anomalies(5)
        self.assertFalse(self.share.locks)
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], 'warn')


class TestConfig(unittest.TestCase):

    def test_defaults_and_limits(self):
        cfg = normalize_routing_cfg(getNew_routing_cfg())['axip_share']
        self.assertEqual(cfg, dict(enabled=True, lock=True, lock_fixed=False, anomalies=3, window=30,
                                   recheck_1=10, recheck_2=30, recheck_3=120, allow=[]))
        bad = normalize_axip_share_cfg(dict(anomalies=0, window=10000, recheck_1='x', lock='yes'))
        self.assertEqual((bad['anomalies'], bad['window'], bad['recheck_1'], bad['lock']), (1, 240, 10, True))

    def test_allow_list(self):
        cfg = normalize_axip_share_cfg(dict(allow=['192.0.2.1:10093', ' 192.0.2.1:10093', 'host:1', '192.0.2.2',
                                                   '192.0.2.3:70000', '[2001:db8::1]:10093', 5]))
        self.assertEqual(cfg['allow'], ['192.0.2.1:10093', '[2001:db8::1]:10093'])
        self.assertEqual(norm_share_addr('2001:db8::1:10093'), '[2001:db8::1]:10093')


class TestShareCli(unittest.TestCase):
    """ROUTING SHARE [ALLOW|DENY <ip:port>] (sysop) and the admin change of routing.axip_share.allow"""

    def _cli(self, sysop):
        from cli.cli_commands.cli_cmd_routing import CliCmdRouting
        cli_ = SimpleNamespace(_is_sysop=lambda: sysop, SYSOP_REQUIRED=CliCmdRouting.SYSOP_REQUIRED,
                               _logTag='', _to_call_str='MD5SYS')
        stored = dict(axip_share=dict(allow=['192.0.2.9:10093']))

        def change(fnc):
            return fnc(stored)
        from core.routing.admin import RoutingAdmin
        admin = SimpleNamespace(_change=change)
        admin.share_allow = lambda text, allow: RoutingAdmin.share_allow(admin, text, allow)
        engine = SimpleNamespace(admin=admin, axip_share=SimpleNamespace(cfg=stored['axip_share']))
        return (lambda *words: CliCmdRouting._share(cli_, engine, list(words))), stored

    def test_allow_and_deny(self):
        share, stored = self._cli(True)
        self.assertIn('several nodes allowed', share('ALLOW', '192.0.2.10:10093'))
        self.assertEqual(stored['axip_share']['allow'], ['192.0.2.9:10093', '192.0.2.10:10093'])
        self.assertIn('192.0.2.10:10093', share())
        share('deny', '192.0.2.9:10093')
        self.assertEqual(stored['axip_share']['allow'], ['192.0.2.10:10093'])

    def test_bad_address_and_not_sysop(self):
        from core.routing.admin import AdminError
        share, stored = self._cli(True)
        with self.assertRaises(AdminError):
            share('ALLOW', 'host:10093')
        share, stored = self._cli(False)
        self.assertIn('Sysop', share('ALLOW', '192.0.2.10:10093'))
        self.assertIn('Sysop', share())
        self.assertEqual(stored['axip_share']['allow'], ['192.0.2.9:10093'])


if __name__ == '__main__':
    unittest.main()
