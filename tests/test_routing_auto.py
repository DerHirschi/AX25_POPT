"""Autorouting (TNN L4AUTO) with distance filter and unknown-distance switch."""
import time
import unittest

from ax25.ax25_netrom import codec
from core.routing.config import normalize_auto_cfg, normalize_routing_cfg
from core.routing.constants import INP, THENET, NETROM, FLEXNET
from tests.test_routing_sim import RoutingSimBase, FakeConn

OWN = 'JO31NK'
LOCS = {'NEAR1': 'JO31NL', 'FAR1': 'IO91WM'}       # a few km / about 500 km


def drain(eng):
    while not eng._q.empty():
        eng._handle(eng._q.get())


class TestAutoConfig(unittest.TestCase):
    def test_normalize(self):
        cfg = normalize_auto_cfg(dict(ports={'0': 4, 1: 9, 2: 0, -1: 2}, max_km=99999, unknown=1))
        self.assertEqual(cfg['ports'], {0: 4})
        self.assertEqual(cfg['max_km'], 20000)
        self.assertTrue(cfg['unknown'])
        self.assertEqual(normalize_routing_cfg({'version': 2})['auto']['ports'], {})


class TestAutoRoute(RoutingSimBase):
    def setUp(self):
        super().setUp()
        self.a.auto.locate = lambda call: (OWN, LOCS.get(call.split('-')[0], ''))

    def set_auto(self, **cfg):
        self.a.auto.configure(dict(dict(ports={0: 4}, max_km=100, unknown=False), **cfg))

    def incoming(self, call):
        conn = FakeConn(self.a, 'AAA', call)
        conn.is_incoming_conn = True
        return conn

    def test_modes(self):
        auto = self.a.auto
        for mode, typ in ((1, THENET), (2, INP), (4, NETROM)):
            self.set_auto(ports={0: mode})
            self.assertEqual(auto.link_type(0, 0xCF), typ)
        self.set_auto(ports={0: 3})
        self.assertIsNone(auto.link_type(0, 0xCF))
        self.assertEqual(auto.link_type(0, 0xCE), FLEXNET)
        self.assertIsNone(auto.link_type(1, 0xCF))          # port without mode

    def test_distance_filter(self):
        self.set_auto()
        self.assertEqual(self.a.auto.decide('NEAR1', 0, 0xCF)[:2], (NETROM, ''))
        typ, reason, km = self.a.auto.decide('FAR1', 0, 0xCF)
        self.assertEqual((typ, reason), (None, 'too_far'))
        self.assertGreater(km, 100)
        self.set_auto(max_km=0)                               # no limit
        self.assertEqual(self.a.auto.decide('FAR1', 0, 0xCF)[1], '')

    def test_unknown_distance(self):
        self.set_auto()
        self.assertEqual(self.a.auto.decide('NOLOC', 0, 0xCF)[:2], (None, 'unknown_distance'))
        self.set_auto(unknown=True)
        self.assertEqual(self.a.auto.decide('NOLOC', 0, 0xCF)[:2], (NETROM, ''))
        # no own locator: every distance is unknown
        self.a.auto.locate = lambda call: ('', 'JO31NL')
        self.set_auto(unknown=False)
        self.assertEqual(self.a.auto.decide('NEAR1', 0, 0xCF)[1], 'unknown_distance')

    def test_configured_link_wins(self):
        self.set_auto(max_km=0, unknown=True)
        self.assertEqual(self.a.auto.decide('BBB', 0, 0xCF)[:2], (None, 'configured'))

    def test_incoming_link_becomes_interlink(self):
        self.set_auto()
        conn = self.incoming('NEAR1')
        self.assertIs(self.a.claim_auto_link(conn, 0xCF), self.a)
        drain(self.a)
        peer = self.a.db.find_peer('NEAR1', 0)
        self.assertTrue(peer.auto and peer.is_up)
        self.assertIs(peer.conn, conn)
        self.assertEqual(peer.auto_source, 'link')
        self.assertFalse(self.a.links.needs_l2_link(peer))   # never a permanent link from us
        self.assertIn(('NEAR1', 0), self.a._claim_map)        # its next connect is claimed at once
        self.assertEqual(self.a.auto.snapshot()['links'][0]['call'], 'NEAR1')

    def test_refused_link_stays_cli(self):
        self.set_auto()
        conn = self.incoming('FAR1')
        # refused: False = the frame is dropped by the connection (never given to the CLI)
        self.assertIs(self.a.claim_auto_link(conn, 0xCF), False)
        drain(self.a)
        self.assertIsNone(self.a.db.find_peer('FAR1', 0))
        refused = self.a.auto.snapshot()['refused']
        self.assertEqual((refused[0]['call'], refused[0]['reason']), ('FAR1', 'too_far'))

    def test_outgoing_not_claimed(self):
        self.set_auto()
        conn = self.incoming('NEAR1')
        conn.is_incoming_conn = False
        self.assertIsNone(self.a.claim_auto_link(conn, 0xCF))

    def test_mode_off_drops_netrom_data(self):
        # port mode 0: NET/ROM binary data to the node call is logged and dropped, not for the CLI
        self.set_auto(ports={})
        conn = self.incoming('NEAR1')
        self.assertIs(self.a.claim_auto_link(conn, 0xCF, b'\xffL3RTT'), False)
        drain(self.a)
        self.assertIsNone(self.a.db.find_peer('NEAR1', 0))
        self.assertEqual(self.a.auto.snapshot()['refused'][0]['reason'], 'mode')
        conn.l3_state_id = 5
        self.set_auto(ports={0: 2}, max_km=0)           # switched on later: recheck takes it
        self.assertEqual([(c, t) for c, _, _, t, _ in self.a.auto.recheck()], [(conn, INP)])

    def test_mode_off_other_call_untouched(self):
        self.set_auto(ports={})
        conn = self.incoming('NEAR1')
        conn.my_call_str = 'MD9XYZ'                     # not the node call: normal CLI connection
        self.assertIsNone(self.a.claim_auto_link(conn, 0xCF))

    def test_lock_options(self):
        self.set_auto(lock_export=True, lock_transit=True)
        conn = self.incoming('NEAR1')
        self.assertIs(self.a.claim_auto_link(conn, 0xCF), self.a)
        drain(self.a)
        auto, other = self.a.db.find_peer('NEAR1', 0), self.a.db.find_peer('BBB')
        self.assertTrue(auto.lock_export_all and auto.lock_transit_all)
        self.assertTrue(self.a.transit_blocked(auto, other))
        self.assertTrue(self.a.transit_blocked(other, auto))
        self.assertTrue(other.export_blocked(auto))     # its nodes are announced to no other link
        self.assertTrue(auto.export_blocked(other))     # it gets nothing learned from other links
        self.assertFalse(other.export_blocked(other))
        other.internal = True                           # PoPT-own station: part of the own node
        self.assertFalse(self.a.transit_blocked(auto, other) or auto.export_blocked(other))
        other.internal = False
        self.assertTrue(self.a.auto.snapshot()['links'][0]['lock_export'])
        # setting switched off: existing auto links follow on the next config load
        self.set_auto()
        self.a.auto.merge([])
        self.assertFalse(auto.lock_export_all or auto.lock_transit_all)
        self.assertFalse(self.a.transit_blocked(auto, other))
        self.assertFalse(other.export_blocked(auto))

    def test_without_locks(self):
        self.set_auto()
        self.a.claim_auto_link(self.incoming('NEAR1'), 0xCF)
        drain(self.a)
        auto, other = self.a.db.find_peer('NEAR1', 0), self.a.db.find_peer('BBB')
        self.assertFalse(self.a.transit_blocked(auto, other) or other.export_blocked(auto))

    def test_nodes_broadcast_adds_link(self):
        self.set_auto(ports={0: 1})
        payload = codec.encode_nodes_broadcast('NEAR', [])
        self.a._handle(('ui', 0, dict(from_call_str='NEAR1', to_call_str='NODES', payload=payload)))
        peer = self.a.db.find_peer('NEAR1', 0)
        self.assertTrue(peer.auto)
        self.assertEqual(peer.soll_typ, THENET)
        self.assertEqual(peer.auto_source, 'nodes')
        # digipeated broadcasts never add a link
        self.a._handle(('ui', 0, dict(from_call_str='NOLOC', to_call_str='NODES', payload=payload,
                                      via_calls_str=['DIGI'])))
        self.assertIsNone(self.a.db.find_peer('NOLOC', 0))

    def test_reload_keeps_or_drops(self):
        self.set_auto()
        self.a.claim_auto_link(self.incoming('NEAR1'), 0xCF)
        drain(self.a)
        configured = [p for p in self.a.db.peers if not p.auto]
        self.assertEqual(len(self.a.auto.merge(configured)), len(configured) + 1)
        self.set_auto(ports={})
        self.assertEqual(len(self.a.auto.merge(configured)), len(configured))
        self.assertFalse(self.a.auto.peers)

    def test_idle_removed(self):
        self.set_auto(idle_min=1)
        self.a.claim_auto_link(self.incoming('NEAR1'), 0xCF)
        drain(self.a)
        peer = self.a.db.find_peer('NEAR1', 0)
        peer.set_link_state('down')
        peer.conn = None
        now = time.time()
        self.a.auto.tick(now)
        self.assertIsNotNone(self.a.db.find_peer('NEAR1', 0))
        self.a.auto.tick(now + 61)
        self.assertIsNone(self.a.db.find_peer('NEAR1', 0))
        self.assertNotIn(('NEAR1', 0), self.a._claim_map)

    def _l3rtt_from(self, call):
        return codec.encode_l3rtt(origin=call, tic10=1234, srtt=0, rtt=0, ident=1, alias='TST',
                                  version='TNN', inp=True, maxtime=0)

    def test_recheck_after_config_change(self):
        """Log 2026-12-18 17:25: TEST01 refused (unknown distance), the switch was turned on
        afterwards. TNN sends only one L3RTT and waits 180 s: the kept frame must be processed."""
        self.set_auto(max_km=0, unknown=False)
        conn = self.incoming('NOLOC')
        conn.l3_state_id = 5
        conn.l3_link = None
        sent = []
        conn.send_l3_frame = lambda payload, pid=0xCF: sent.append(bytes(payload)) or True
        frame = self._l3rtt_from('NOLOC')
        self.assertIs(self.a.claim_auto_link(conn, 0xCF, frame), False)
        drain(self.a)
        self.assertIn(('NOLOC', 0), self.a.auto.waiting)
        self.a._auto_recheck()                                  # nothing changed: still refused
        self.assertIsNone(self.a.db.find_peer('NOLOC', 0))
        self.set_auto(max_km=0, unknown=True)
        self.a._auto_recheck()
        peer = self.a.db.find_peer('NOLOC', 0)
        self.assertTrue(peer.auto and peer.is_up)
        self.assertIs(conn.l3_link, self.a)
        self.assertFalse(self.a.auto.waiting)
        self.assertNotIn(('NOLOC', 0), self.a.auto.refused)
        # the kept L3RTT was answered (echoed back like TNN)
        self.assertTrue(any(f[:7] == frame[:7] for f in sent))

    def test_recheck_forgets_closed_connection(self):
        self.set_auto(max_km=0, unknown=False)
        conn = self.incoming('NOLOC')
        conn.l3_state_id = 0                                    # disconnected meanwhile
        conn.l3_link = None
        self.a.claim_auto_link(conn, 0xCF, b'')
        drain(self.a)
        self.set_auto(max_km=0, unknown=True)
        self.a._auto_recheck()
        self.assertIsNone(self.a.db.find_peer('NOLOC', 0))
        self.assertFalse(self.a.auto.waiting)

    def test_max_links(self):
        self.set_auto(max_km=0, unknown=True, max_links=1)
        self.a.claim_auto_link(self.incoming('NEAR1'), 0xCF)
        drain(self.a)
        self.assertEqual(self.a.auto.decide('XXX', 0, 0xCF)[1], 'max_links')


if __name__ == '__main__':
    unittest.main()


class TestAutoTakeOver(TestAutoRoute):
    """GUI 'take over' / 'switch off' of an auto link: it becomes a configured link
    (admin.link_put + config reload = build_peers() + auto.merge())."""

    def reload(self, near_enabled: bool, typ: str = 'I'):
        links = [dict(call='BBB', typ='I', port_id=0),
                 dict(call='NEAR1', typ=typ, port_id=0, enabled=near_enabled,
                      no_export_via=['BBB'])]
        peers = self.a.auto.merge(self.a.links.build_peers(dict(links=links)))
        for peer in self.a.db.peers:
            if peer not in peers and peer.conn is not None:
                self.a.links.disconnect(peer)
        self.a.db.set_peers(peers)
        self.a.refresh_claim_map()
        return self.a.db.find_peer('NEAR1', 0)

    def claim(self):
        self.set_auto(ports={0: 2}, lock_export=True, lock_transit=True)    # INP (N: L4NOBAKE)
        conn = self.incoming('NEAR1')
        self.assertIs(self.a.claim_auto_link(conn, 0xCF), self.a)
        drain(self.a)
        peer = self.a.db.find_peer('NEAR1', 0)
        self.assertTrue(peer.auto and peer.lock_export_all and peer.is_up)
        self.assertEqual(peer.soll_typ, INP)
        return peer, conn

    def test_take_over_enabled(self):
        auto, conn = self.claim()
        peer = self.reload(True)
        self.assertIs(peer, auto)                      # runtime state kept: same object, connection
        self.assertIs(peer.conn, conn)
        self.assertTrue(peer.is_up)
        self.assertFalse(peer.auto)
        self.assertEqual((peer.auto_km, peer.auto_source, peer.auto_since), (None, '', 0.0))
        self.assertFalse(peer.lock_export_all or peer.lock_transit_all)
        self.assertEqual(peer.no_export_via, frozenset({'BBB'}))   # its own filter applies
        self.assertTrue(self.a.links.needs_l2_link(peer))          # PoPT connects it itself again
        self.assertNotIn(('NEAR1', 0), self.a.auto.peers)
        self.assertEqual(self.a.auto.snapshot()['links'], [])
        self.assertFalse(peer.snapshot()['auto'])
        other = self.a.db.find_peer('BBB')
        self.assertFalse(self.a.transit_blocked(peer, other))
        # autorouting setting changed later: no autorouting lock for the configured link
        self.set_auto(ports={0: 2}, lock_export=True, lock_transit=True)
        self.a.auto.merge(list(self.a.db.peers))
        self.assertFalse(peer.lock_export_all or peer.lock_transit_all)

    def test_take_over_disabled(self):
        auto, conn = self.claim()
        self.a.links._requests.clear()
        peer = self.reload(False)
        self.assertIs(peer, auto)
        self.assertFalse(peer.auto or peer.enabled)
        self.assertFalse(self.a.links.needs_l2_link(peer))
        self.a.links.tick()                            # switched off: the link is disconnected
        self.assertIn(('disconnect', conn), list(self.a.links._requests))
        self.assertNotIn(('NEAR1', 0), self.a._claim_map)
        # the neighbour connects again: the switched-off configured link wins
        self.assertEqual(self.a.auto.decide('NEAR1', 0, 0xCF)[:2], (None, 'configured'))
        self.assertIs(self.a.claim_auto_link(self.incoming('NEAR1'), 0xCF), False)
        drain(self.a)
        self.assertEqual(self.a.auto.snapshot()['refused'][0]['reason'], 'configured')
        self.assertFalse(self.a.db.find_peer('NEAR1', 0).auto)

    def test_configured_link_deleted_frees_station(self):
        self.claim()
        self.reload(False)
        peers = self.a.auto.merge(self.a.links.build_peers(dict(links=[dict(call='BBB', typ='I', port_id=0)])))
        self.a.db.set_peers(peers)
        self.assertIsNone(self.a.db.find_peer('NEAR1', 0))
        self.assertEqual(self.a.auto.decide('NEAR1', 0, 0xCF)[1], '')   # autorouting may take it again

    def test_type_changed_new_peer(self):
        auto, _conn = self.claim()
        peer = self.reload(True, typ='F')              # other type than the auto link (I): new link
        self.assertIsNot(peer, auto)
        self.assertFalse(peer.auto or peer.lock_export_all)
