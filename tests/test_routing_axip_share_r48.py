"""
NETROM-107 (KOORDINATION, operation 2.127.63): two node programs of one sysop behind the same IP and UDP port.
Detection (only neighbours that send broadcasts themselves), warning, lock of the auto links after 3 anomalies,
rechecks at growing intervals, release by hand; configured links only get the warning (lock_fixed off).
Counter-checks (condition a): node + box of one PoPT instance on one address, two SSIDs of one base call, NAT with
a changing source port, different UDP ports, detection off.
Addresses: RFC 5737; calls are free inventions.
"""
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from core.routing.axip_share import HINT_EN
from core.routing.config import norm_share_addr, normalize_axip_share_cfg, normalize_routing_cfg, getNew_routing_cfg
from tests import test_routing_sim as rsim

ADDR = ('192.0.2.10', 10093)
NODE1, NODE2 = 'MD2AAA', 'MD3BBB'
T0 = time.time()           # the second tick of the engine uses the real clock


class _Base(unittest.TestCase):
    auto = True
    cfg = dict(lock=True)          # the lock is off by default (R48); these tests check it switched on

    def setUp(self):
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [(NODE1, rsim.INP), (NODE2, rsim.INP)])
        for peer in self.eng.db.peers:
            peer.auto = self.auto
        self.share = self.eng.axip_share
        self.share.configure(self.cfg)

    def peer(self, call):
        return self.eng.db.find_peer(call, 0)

    def both_broadcast(self, now=T0, addr2=ADDR, call2=NODE2):
        self.share.broadcast(NODE1, 0, ADDR, now)
        self.share.broadcast(call2, 0, addr2, now + 1)

    def anomalies(self, num, now=T0 + 10, crossing=True):
        """num anomalies, the last one a crossing one (L3 frame of the other call) unless crossing is False"""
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


class TestFactoryOnlyWarns(_Base):
    """R48 (SECURITY>KOORDINATION-231): factory settings only warn, the lock is a switch of the sysop"""
    cfg = {}

    def test_factory_warns_and_does_not_lock(self):
        self.both_broadcast()
        self.anomalies(5)
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.assertFalse(self.share.locks)
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], 'warn')

    def test_counter_check_switched_on_locks(self):
        self.share.configure(dict(lock=True))
        self.both_broadcast()
        self.anomalies(3)
        self.assertTrue(self.share.locked(self.peer(NODE1)))


class TestConfig(unittest.TestCase):

    def test_defaults_and_limits(self):
        cfg = normalize_routing_cfg(getNew_routing_cfg())['axip_share']
        self.assertEqual(cfg, dict(enabled=True, lock=False, lock_fixed=False, anomalies=3, window=30,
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
