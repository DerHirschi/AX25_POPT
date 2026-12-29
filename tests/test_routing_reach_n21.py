"""
P181 (PRP-122/123, doc/protokolle/ROUTING_GEGENRICHTUNG.md): an N- (THENET) link and an autorouting neighbour count
only once they proved that they hear US - their NODES name us with us as best neighbour, or an L2 frame of theirs
answers us. routing['reach']: off / observe / soft / strict, lost_min, ports, exempt, probe. Invented calls only.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec
from ax25.ax25_ports import ax25Port
from core.routing import config as C
from core.routing.reach import RoutingReach
from core.routing.routing_db import RoutingDB
from tests import test_routing_sim as rsim

NODE, NBR, OTHER, FAR = 'MD1NOD', 'MD2NBR', 'MD3OTH', 'MD9FAR'


class Clock:
    def __init__(self):
        self.t = 5000.0

    def __call__(self):
        return self.t


def bake(alias, entries):
    return codec.encode_nodes_broadcast(alias, [dict(dest_call=d, dest_alias=a, best_neighbor_call=b, quality=q)
                                                for d, a, b, q in entries])


class Base(unittest.TestCase):
    mode = 'observe'

    def setUp(self):
        self.eng = rsim.make_engine(NODE, 'NODA', [(NBR, rsim.NETROM), (OTHER, rsim.NETROM)])
        self.clock = Clock()
        self.eng.reach = RoutingReach(clock=self.clock)
        self.eng.reach.configure(dict(mode=self.mode, auto_mode='strict', lost_min=90))
        self.nbr = self.eng.db.find_peer(NBR, 0)
        self.other = self.eng.db.find_peer(OTHER, 0)

    def hear(self, peer, named=True, via=None, quality=200, extra=()):
        entries = [(FAR, 'FAR', peer.call, 150)] + list(extra)
        if named:
            entries.append((NODE, 'NODA', via or NODE, quality))
        self.eng.l3.rx_ui_broadcast(peer, bake(peer.call[:6], entries))

    def update(self):
        return self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change)

    def best(self, call=FAR):
        return self.eng.db.find_best(call)


class TestProofFromNodes(Base):
    def test_named_us_proves(self):
        self.hear(self.nbr)
        self.update()
        self.assertTrue(self.nbr.reach_ok)
        self.assertEqual(self.nbr.reach_mode, 'observe')

    def test_not_named_no_proof(self):
        self.hear(self.nbr, named=False)
        self.update()
        self.assertFalse(self.nbr.reach_ok)
        self.assertEqual(self.nbr.reach_reason, 'no answer to us')

    def test_named_via_another_is_no_proof(self):
        """ it reaches us over a third node: it may not hear us at all """
        self.hear(self.nbr, via=OTHER)
        self.update()
        self.assertFalse(self.nbr.reach_ok)

    def test_split_horizon_quality_zero_still_proves(self):
        self.hear(self.nbr, quality=0)
        self.update()
        self.assertTrue(self.nbr.reach_ok)

    def test_runs_out(self):
        self.hear(self.nbr)
        self.update()
        self.clock.t += 90 * 60 + 1
        self.update()
        self.assertFalse(self.nbr.reach_ok)
        self.assertEqual(self.nbr.reach_reason, 'proof expired')

    def test_observe_has_no_effect(self):
        self.hear(self.nbr, named=False)
        self.update()
        self.assertEqual(self.best()[1], self.nbr)
        self.assertFalse(self.other.export_blocked(self.nbr, FAR))

    def test_change_is_logged(self):
        self.hear(self.nbr, named=False)
        self.update()
        self.assertTrue(any(NBR in str(c) and 'no answer to us' in str(c) for c in self.eng.db.changes))


class TestStrict(Base):
    mode = 'strict'

    def test_unproven_counts_unreachable(self):
        self.hear(self.nbr, named=False)
        self.update()
        self.assertTrue(self.nbr.reach_block)
        self.assertEqual(RoutingDB.getquality(150, self.nbr), 0)
        self.assertIsNone(self.best()[1])

    def test_proven_counts(self):
        self.hear(self.nbr)
        self.update()
        self.assertFalse(self.nbr.reach_block)
        self.assertEqual(self.best()[1], self.nbr)

    def test_back_after_the_next_proof(self):
        self.hear(self.nbr)
        self.update()
        self.clock.t += 91 * 60
        self.assertIn(self.nbr, self.update())
        self.assertIsNone(self.best()[1])
        self.hear(self.nbr)
        self.assertIn(self.nbr, self.update())
        self.assertEqual(self.best()[1], self.nbr)


class TestSoft(Base):
    mode = 'soft'

    def test_only_way_stays_usable(self):
        self.hear(self.nbr, named=False)
        self.update()
        self.assertTrue(self.nbr.reach_soft)
        self.assertEqual(self.best()[1], self.nbr)

    def test_proven_way_wins_even_if_worse(self):
        self.hear(self.nbr, named=False)                 # quality 150 for FAR
        self.eng.l3.rx_ui_broadcast(self.other, bake('OTH', [(FAR, 'FAR', OTHER, 60), (NODE, 'NODA', NODE, 200)]))
        self.update()
        self.assertFalse(self.other.reach_soft)
        self.assertEqual(self.best()[1], self.other)

    def test_never_reported_on(self):
        self.hear(self.nbr, named=False)
        self.update()
        self.assertTrue(self.other.export_blocked(self.nbr, FAR))
        self.hear(self.nbr)
        self.update()
        self.assertFalse(self.other.export_blocked(self.nbr, FAR))


class TestWhichLinks(Base):
    mode = 'strict'

    def test_exempt(self):
        self.eng.reach.configure(dict(mode='strict', exempt=[NBR.lower()]))
        self.hear(self.nbr, named=False)
        self.update()
        self.assertEqual(self.nbr.reach_mode, 'off')
        self.assertFalse(self.nbr.reach_block)

    def test_port_off(self):
        self.eng.reach.configure(dict(mode='strict', ports={'0': False}))
        self.hear(self.nbr, named=False)
        self.update()
        self.assertEqual(self.nbr.reach_mode, 'off')

    def test_measured_link_never_checked(self):
        eng = rsim.make_engine(NODE, 'NODA', [(NBR, rsim.INP)])
        eng.reach.configure(dict(mode='strict'))
        eng.reach.update(eng.db.peers, eng.db.log_change)
        peer = eng.db.find_peer(NBR, 0)
        self.assertEqual(peer.reach_mode, 'off')
        self.assertFalse(peer.reach_block)

    def test_off_as_before(self):
        self.eng.reach.configure(dict(mode='off'))
        self.hear(self.nbr, named=False)
        self.update()
        self.assertEqual(self.best()[1], self.nbr)
        self.assertEqual(self.eng.reach.index, {})


class TestL2Proof(Base):
    def conf(self, **kw):
        conf = dict(from_call_str=NBR, to_call_str=NODE, ctl_flag='RR', via_calls_str_c_bit=[])
        conf.update(kw)
        return conf

    def ready(self):
        self.hear(self.nbr, named=False)
        self.update()
        self.assertIn((NBR, 0), self.eng.reach.index)

    def test_answer_to_us_proves(self):
        self.ready()
        self.eng.heard_peer((0,), self.conf())
        self.update()
        self.assertTrue(self.nbr.reach_ok)

    def test_not_to_us(self):
        self.ready()
        self.eng.heard_peer((0,), self.conf(to_call_str='MD7XYZ'))
        self.update()
        self.assertFalse(self.nbr.reach_ok)

    def test_ui_or_sabm_no_proof(self):
        self.ready()
        for flag in ('UI', 'SABM'):
            self.eng.heard_peer((0,), self.conf(ctl_flag=flag))
        self.update()
        self.assertFalse(self.nbr.reach_ok)

    def test_over_a_digi_no_proof(self):
        self.ready()
        self.eng.heard_peer((0,), self.conf(via_calls_str_c_bit=[('MD8DIG', True)]))
        self.update()
        self.assertFalse(self.nbr.reach_ok)

    def test_other_port_no_proof(self):
        self.ready()
        self.eng.heard_peer((5,), self.conf())
        self.update()
        self.assertFalse(self.nbr.reach_ok)

    def test_port_hook_runs_with_reach_links_only(self):
        """ ax25Port._rx_gate_heard: before, it returned at once without L+ gate links """
        self.ready()
        self.assertFalse(self.eng.rx_gate_index)
        port = SimpleNamespace(_popt_handler=SimpleNamespace(get_routing_engine=lambda: self.eng), port_id=0,
                               portname='P0')
        ax25Port.AX25Port._rx_gate_heard(port, self.conf(), -1)
        self.update()
        self.assertTrue(self.nbr.reach_ok)


class TestProbe(Base):
    mode = 'strict'

    def test_probe_once_per_lost_time(self):
        self.eng.reach.configure(dict(mode='strict', probe=True, lost_min=90))
        self.hear(self.nbr, named=False)
        calls = []
        for _ in range(5):
            self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, calls.append)
            self.clock.t += 60
        self.assertEqual([p.call for p in calls], [NBR, OTHER] if self.other.typ == rsim.THENET else [NBR])
        self.clock.t += 90 * 60
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, calls.append)
        self.assertEqual([p.call for p in calls].count(NBR), 2)

    def test_probe_off_by_default(self):
        self.assertFalse(C.getNew_reach_cfg()['probe'])
        self.hear(self.nbr, named=False)
        calls = []
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, calls.append)
        self.assertEqual(calls, [])

    def test_ua_after_the_probe(self):
        self.eng.reach.configure(dict(mode='strict', probe=True))
        self.hear(self.nbr, named=False)
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, lambda peer: None)
        self.eng.heard_peer((0,), dict(from_call_str=NBR, to_call_str=NODE, ctl_flag='UA', via_calls_str_c_bit=[]))
        snap = {s['call']: s for s in self.eng.reach.proofs.snapshot()}
        self.assertEqual(snap[NBR]['kind'], 'probe')


class TestAutorouting(unittest.TestCase):
    def setUp(self):
        self.eng = rsim.make_engine(NODE, 'NODA', [])
        auto = C.getNew_auto_cfg()
        auto.update(enabled=True, unknown=True, ports={0: 4})
        self.eng.auto.configure(auto)
        self.eng.reach.configure(dict(auto_mode='strict'))

    def nodes(self, named):
        entries = [(FAR, 'FAR', 'MD4NEW', 150)] + ([(NODE, 'NODA', NODE, 200)] if named else [])
        return dict(from_call_str='MD4NEW', payload=bake('NEW', entries), via_calls_str=[])

    def test_strict_stranger_refused_without_proof(self):
        self.assertIsNone(self.eng._auto_from_nodes(0, self.nodes(named=False)))
        self.assertEqual(self.eng.auto.refused[('MD4NEW', 0)]['reason'], 'no answer to us')

    def test_strict_stranger_taken_when_it_names_us(self):
        peer = self.eng._auto_from_nodes(0, self.nodes(named=True))
        self.assertIsNotNone(peer)
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change)
        self.assertEqual(peer.reach_mode, 'strict')
        self.assertTrue(peer.reach_ok)

    def test_observe_takes_it_as_before(self):
        self.eng.reach.configure(dict(auto_mode='observe'))
        self.assertIsNotNone(self.eng._auto_from_nodes(0, self.nodes(named=False)))

    def test_incoming_link_brings_the_proof(self):
        conn = SimpleNamespace(to_call_str='MD5LNK', port_id=0)
        with mock.patch.object(self.eng.auto, 'add', return_value=None):
            self.eng._handle(('auto_link', conn, rsim.NETROM, None))
        self.assertTrue(self.eng.reach.proofs.state('MD5LNK', 0)[0])


class TestPoptToPopt(unittest.TestCase):
    """ user decision 4 (PRP-123): PoPT names the receiver in its N- bake (TNN AddNodes) - two PoPT prove each other """
    def setUp(self):
        self.a = rsim.make_engine('MD1AAA', 'AAA', [('MD2BBB', rsim.NETROM)])
        self.b = rsim.make_engine('MD2BBB', 'BBB', [('MD1AAA', rsim.NETROM)])
        for eng in (self.a, self.b):
            eng.reach.configure(dict(mode='strict'))

    def bake_to(self, src, dst):
        sent = []
        src.send_nodes_ui = lambda peer, payload, to_peer=False: sent.append(bytes(payload))
        src.l3._send_bake(src.db.find_peer(dst.node_call, 0), with_nodes=True)
        for payload in sent:
            dst.l3.rx_ui_broadcast(dst.db.find_peer(src.node_call, 0), payload)

    def state(self, eng, call):
        return eng.reach.proofs.state(call, 0)[0]

    def test_each_names_the_other(self):
        self.bake_to(self.b, self.a)                    # A hears B: A has a route to B
        self.assertFalse(self.state(self.b, 'MD1AAA'))
        self.bake_to(self.a, self.b)                    # A's bake names B (via B): B knows A hears it
        self.assertTrue(self.state(self.b, 'MD1AAA'))
        self.bake_to(self.b, self.a)
        self.assertTrue(self.state(self.a, 'MD2BBB'))

    def test_one_way_no_proof(self):
        """ B never hears A: A's bakes reach B, but B's never reach A - A has no route to B and cannot name it """
        for _ in range(3):
            self.bake_to(self.a, self.b)
        self.assertFalse(self.state(self.b, 'MD1AAA'))


class TestConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = C.getNew_reach_cfg()
        self.assertEqual(cfg, dict(mode='observe', auto_mode='observe', probe=False, lost_min=90, ports={},
                                   exempt=[]))
        self.assertEqual(C.getNew_routing_cfg()['reach'], cfg)
        self.assertEqual(C.normalize_routing_cfg({})['reach'], cfg)

    def test_bad_values(self):
        cfg = C.normalize_reach_cfg(dict(mode='hard', auto_mode='off', probe='yes', lost_min=2, ports={'x': False,
                                    '3': True, '4': False, 999: False}, exempt=['md1aaa', 'MD1AAA', '', 5,
                                    'X' * 12]))
        self.assertEqual(cfg['mode'], 'observe')
        self.assertEqual(cfg['auto_mode'], 'observe')     # auto has no 'off': autorouting itself is the switch
        self.assertFalse(cfg['probe'])
        self.assertEqual(cfg['lost_min'], 90)
        self.assertEqual(cfg['ports'], {4: False})
        self.assertEqual(cfg['exempt'], ['MD1AAA'])
        self.assertEqual(C.normalize_reach_cfg('x'), C.getNew_reach_cfg())

    def test_engine_takes_the_config(self):
        eng = rsim.make_engine(NODE, 'NODA', [])
        eng.reach.configure(dict(lost_min=30))
        self.assertEqual(eng.reach.proofs.lost_s, 1800)

    def test_snapshot(self):
        eng = rsim.make_engine(NODE, 'NODA', [(NBR, rsim.NETROM)])
        eng.reach.update(eng.db.peers, eng.db.log_change)
        snap = eng.db.find_peer(NBR, 0).snapshot()
        self.assertIn('reach_ok', snap)
        self.assertIn('cfg', eng.reach.snapshot())



class TestRemoteChange(unittest.TestCase):
    """ net_admin.routing_widened (PRP-123): a remote change that weakens the reach proof counts as wider """
    def widened(self, **reach):
        from core.ui_port import net_admin as na
        old = C.getNew_routing_cfg()
        old['reach'].update(mode='soft', auto_mode='soft')
        new = C.getNew_routing_cfg()
        new['reach'].update(dict(mode='soft', auto_mode='soft'), **reach)
        return na.routing_widened(old, new)

    def test_weaker(self):
        self.assertEqual(self.widened(mode='observe'), ['reach.mode'])
        self.assertEqual(self.widened(auto_mode='observe'), ['reach.auto_mode'])
        self.assertEqual(self.widened(lost_min=600), ['reach.lost_min'])
        self.assertEqual(self.widened(ports={3: False}), ['reach.ports.3'])
        self.assertEqual(self.widened(exempt=['MD1AAA']), ['reach.exempt'])
        self.assertEqual(self.widened(probe=True), ['reach.probe'])

    def test_out_of_range_compared_as_run(self):
        """ SECURITY>PRP-104 SOLL 1: lost_min 1 or '10' becomes 90 in the core - longer than 30 """
        from core.ui_port import net_admin as na
        for bad in (1, '10', None, 99999):
            old, new = C.getNew_routing_cfg(), C.getNew_routing_cfg()
            old['reach']['lost_min'] = 30
            new['reach']['lost_min'] = bad
            with self.subTest(bad=bad):
                self.assertEqual(na.routing_widened(old, new), ['reach.lost_min'])
                self.assertEqual(na._reach_wider(old['reach'], new['reach']), ['reach.lost_min'])

    def test_stronger_is_free(self):
        self.assertEqual(self.widened(mode='strict', auto_mode='strict', lost_min=30), [])


class TestTeil2(Base):
    """ P181 Teil 2 (PRP-127 Testnetz): the start window, the probe kind, axip_watch finding C """
    mode = 'strict'

    def setUp(self):
        super().setUp()
        self.nbr.typ = self.other.typ = rsim.THENET     # N- links as configured (a NODES broadcast makes N into N-)

    def test_prime_starts_unproven_without_a_log(self):
        log = mock.Mock()
        self.eng.db.log_change = log
        self.eng.reach.prime(self.eng.db.peers)
        self.assertFalse(self.nbr.reach_ok)
        self.assertTrue(self.nbr.reach_block)
        self.assertEqual(self.nbr.reach_reason, 'never heard')
        log.assert_not_called()

    def test_first_round_logs_once_and_returns_no_change(self):
        log = mock.Mock()
        self.eng.reach.prime(self.eng.db.peers)
        changed = self.eng.reach.update(self.eng.db.peers, log)
        self.assertEqual(changed, [])              # prime already took the effect
        self.assertEqual(log.call_count, 2)        # one line per unproven link
        self.eng.reach.update(self.eng.db.peers, log)
        self.assertEqual(log.call_count, 2)

    def test_proven_at_the_first_round_logs_nothing(self):
        self.hear(self.nbr)
        log = mock.Mock()
        self.eng.reach.update(self.eng.db.peers, log)
        self.assertTrue(self.nbr.reach_ok)
        self.assertNotIn(NBR, ' '.join(str(c) for c in log.call_args_list))

    def test_load_config_primes(self):
        from core.routing import engine as E
        cfg = C.getNew_routing_cfg() if hasattr(C, 'getNew_routing_cfg') else {}
        cfg = dict(cfg, enabled=True, reach=dict(mode='strict'))
        peers = list(self.eng.db.peers)
        with mock.patch.object(E.local_link, 'node_routing_cfg', return_value=cfg), \
                mock.patch.object(E, 'resolve_node_call', return_value=NODE), \
                mock.patch.object(self.eng, '_find_virtual_ports', return_value={}), \
                mock.patch.object(self.eng.links, 'build_peers', return_value=peers), \
                mock.patch.object(self.eng.links, 'setup_static_routes'), \
                mock.patch.object(self.eng, '_auto_recheck'):
            self.eng.load_config()
        self.assertTrue(self.nbr.reach_block)

    def test_probe_kind_only_for_the_ua_to_the_probe(self):
        self.eng.reach.configure(dict(mode='strict', probe=True))
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, lambda peer: None)
        ua = dict(from_call_str=NBR, to_call_str=NODE, ctl_flag='UA', via_calls_str_c_bit=[])
        self.eng.heard_peer((0,), ua)
        self.assertEqual({s['call']: s for s in self.eng.reach.proofs.snapshot()}[NBR]['kind'], 'probe')
        self.clock.t += 300
        self.eng.heard_peer((0,), ua)              # a later link set up for traffic
        self.assertEqual({s['call']: s for s in self.eng.reach.proofs.snapshot()}[NBR]['kind'], 'l2')

    def test_probe_ua_too_late_is_l2(self):
        self.eng.reach.configure(dict(mode='strict', probe=True))
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, lambda peer: None)
        self.clock.t += 600
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, lambda peer: None)
        self.eng.heard_peer((0,), dict(from_call_str=NBR, to_call_str=NODE, ctl_flag='UA', via_calls_str_c_bit=[]))
        self.assertEqual({s['call']: s for s in self.eng.reach.proofs.snapshot()}[NBR]['kind'], 'l2')

    def test_axip_finding_c_takes_the_proof(self):
        self.hear(self.nbr)
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, None, lambda peer: peer is self.nbr)
        self.assertFalse(self.nbr.reach_ok)
        self.assertTrue(self.nbr.reach_block)
        self.assertEqual(self.nbr.reach_reason, 'axip: reachable only after its own transmission')
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, None, lambda peer: False)
        self.assertTrue(self.nbr.reach_ok)        # finding over: the proof counts again

    def test_axip_finding_c_ignored_when_off(self):
        self.eng.reach.configure(dict(mode='off'))
        self.eng.reach.update(self.eng.db.peers, self.eng.db.log_change, None, lambda peer: True)
        self.assertTrue(self.nbr.reach_ok)

    def test_engine_axip_query(self):
        self.nbr.axip = ('192.0.2.7', 10093)
        asked = []
        port = SimpleNamespace(axip_unreachable=lambda ip='', call='': asked.append((ip, call)) or True)
        with mock.patch.object(self.eng, 'get_port', return_value=port):
            self.assertTrue(self.eng._axip_lost(self.nbr))
        self.assertEqual(asked, [('192.0.2.7', NBR)])
        with mock.patch.object(self.eng, 'get_port', return_value=SimpleNamespace()):
            self.assertFalse(self.eng._axip_lost(self.nbr))       # no AXIP port

        def broken(ip='', call=''):
            raise RuntimeError('x')
        with mock.patch.object(self.eng, 'get_port', return_value=SimpleNamespace(axip_unreachable=broken)):
            self.assertFalse(self.eng._axip_lost(self.nbr))

    def test_new_auto_link_primed(self):
        eng = rsim.make_engine(NODE, 'NODA', [])
        auto = C.getNew_auto_cfg()
        auto.update(enabled=True, unknown=True, ports={0: 4})
        eng.auto.configure(auto)
        eng.reach.configure(dict(auto_mode='soft'))
        nodes = dict(from_call_str='MD4NEW', payload=bake('NEW', [(FAR, 'FAR', 'MD4NEW', 150)]), via_calls_str=[])
        peer = eng._auto_from_nodes(0, nodes)
        self.assertIsNotNone(peer)
        self.assertEqual(peer.reach_mode, 'soft')  # before any 10 s round
        self.assertTrue(peer.reach_soft)


if __name__ == '__main__':
    unittest.main()
