"""
NETROM-105 (KOORDINATION, operation 2.127.63, about 16 AXIP links): four findings of the routing.
1) statistics tab: hour records with rtt entries of 4 values (min added) broke link_availability (ValueError)
2) a link went 'down' without a reason in the log: every down now says why (DISC/DM of the neighbour, our own DISC
   and why, no answer to polls)
3) during a port restart a link connect failed with 'Invalid Port' and counted as a failed try: the link now waits
   for the port
4) a second L2 link of the same neighbour (both sides set up at once): routes were dropped. Now like a link reset
   (routes kept), one of the two links ends - the same one on both sides
Calls are free inventions.
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from core.routing import history_stats as hs
from core.routing.link_manager import link_end_cause, mark_disco
from tests import test_routing_sim as rsim
from tests import test_ax25_l2_two_station_sim as l2sim


def _changes(eng, kind='link'):
    return [text for _t, k, text in eng.db.changes if k == kind]


class TestStatsRttFormats(unittest.TestCase):
    """1) R2 records: rtt [sum, count, max]; later ones [sum, count, max, min]"""

    def test_both_formats_and_broken_entries(self):
        hours = [dict(t=3600, hour='2026-12-23 10', link_min={'MD1AAA': [50, 60]}, rtt={'MD1AAA': [40, 4, 20]}),
                 dict(t=7200, hour='2026-12-23 11', link_min={'MD1AAA': [60, 60], 'MD2BBB': [1, 2, 3]},
                      rtt={'MD1AAA': [60, 2, 35, 25], 'MD2BBB': [10, 1, 10, 10], 'MD3CCC': [1], 'MD4DDD': None})]
        rows = {r['link']: r for r in hs.link_availability(hours)}
        self.assertEqual(rows['MD1AAA']['up_min'], 110)
        self.assertEqual(rows['MD1AAA']['rtt_num'], 6)
        self.assertAlmostEqual(rows['MD1AAA']['rtt_mean'], 10.0 * 100 / 6)
        self.assertEqual(rows['MD1AAA']['rtt_max'], 350.0)
        self.assertEqual(rows['MD2BBB']['rtt_num'], 1)
        self.assertNotIn('MD3CCC', rows)

    def test_merged_hours_mixed_formats(self):
        hours = [dict(t=3600, hour='2026-12-23 10', rtt={'MD1AAA': [40, 4, 20]}),
                 dict(t=3700, hour='2026-12-23 10', rtt={'MD1AAA': [60, 2, 35, 25]})]
        rows = hs.link_availability(hs.merge_hours(hours))
        self.assertEqual((rows[0]['rtt_num'], rows[0]['rtt_max']), (6, 350.0))


class _FakeConnL2(rsim.FakeConn):
    l3_state_id = 5
    l2_end_cause = ''
    l3_disco_why = ''


class TestDownReason(rsim.RoutingSimBase):
    """2) the 'down' line always says why"""
    typ_ab = rsim.NETROM
    typ_bc = rsim.NETROM

    def test_down_with_cause_of_the_connection(self):
        conn = self.a.db.find_peer('BBB').conn
        self.a._handle(('link_down', conn, '', 'DM from neighbour'))
        self.assertIn('BBB port 0 down (DM from neighbour)', _changes(self.a))

    def test_down_without_cause(self):
        conn = self.a.db.find_peer('BBB').conn
        self.a._handle(('link_down', conn, ''))
        self.assertIn('BBB port 0 down (L2 link ended)', _changes(self.a))

    def test_failed_keeps_its_reason(self):
        conn = self.a.db.find_peer('BBB').conn
        self.a._handle(('link_down', conn, 'failed', 'no answer to 10 polls'))
        self.assertIn('BBB port 0 down (failed, no answer to 10 polls)', _changes(self.a))

    def test_own_disconnect_says_why(self):
        peer = self.a.db.find_peer('BBB')
        peer.conn.l3_disco_why = ''
        self.a.links.disconnect(peer, 'by sysop')
        self.assertEqual(link_end_cause(peer.conn), 'own DISC: by sysop')

    def test_engine_event_carries_the_cause(self):
        conn = SimpleNamespace(l2_end_reason='', l2_end_cause='DISC from neighbour')
        self.a.on_l3_link_down(conn)
        self.assertEqual(self.a._q.get_nowait(), ('link_down', conn, '', 'DISC from neighbour'))


class TestDownCauseL2(unittest.TestCase):
    """2) the L2 connection knows who ended it (real AX25Conn, two-station simulation)"""

    def _sim(self):
        sim = l2sim.Sim(baud=19200)
        sim.__enter__()
        self.addCleanup(sim.__exit__, None, None, None)
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.b.l3_state_id == 5
                                      and sim.a.l3_state_id == 5))
        return sim

    def test_disc_of_the_other_side(self):
        sim = self._sim()
        mark_disco(sim.a, 'no L3 activity for 900 s')
        sim.a.conn_disco()
        sim.run_until(lambda: not sim.b.l3_state_id or sim.b.l3_state_id == 1)
        self.assertEqual(sim.a.l2_end_cause, 'own DISC: no L3 activity for 900 s')
        self.assertEqual(sim.b.l2_end_cause, 'DISC from neighbour')
        self.assertEqual(link_end_cause(sim.b), 'DISC from neighbour')


class _Port:
    def __init__(self, up=True):
        self.up = up

    def device_up(self):
        return self.up


class TestPortRestart(unittest.TestCase):
    """3) no connect while the port is not running, no failed try"""

    def setUp(self):
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [('MD2NOD', rsim.INP)])
        self.ports = {}
        self.eng.popt = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=self.ports))
        self.peer = self.eng.db.find_peer('MD2NOD')
        self.peer.next_connect = 0.0
        self.eng.l3.send_mini_beacon = lambda peer: None

    def _connects(self):
        return [a for a, _o in self.eng.links._requests if a == 'connect']

    def test_waits_for_the_port(self):
        self.eng.links.tick()
        self.assertEqual(self._connects(), [])
        self.assertEqual(self.peer.connect_tries, 0)
        self.ports[0] = _Port(up=False)             # restarting: there, the device not up yet
        self.eng.links.tick()
        self.assertEqual(self._connects(), [])
        self.ports[0].up = True
        self.eng.links.tick()
        self.assertEqual(len(self._connects()), 1)
        self.assertEqual(self.peer.connect_tries, 1)

    def test_port_gone_before_the_connect(self):
        self.ports[0] = _Port()
        self.eng.links.tick()
        self.assertEqual(len(self._connects()), 1)
        del self.ports[0]
        self.eng.links._requests.clear()
        self.eng.links._connect(self.peer)
        self.eng._handle(self.eng._q.get_nowait())
        self.assertEqual((self.peer.connect_tries, self.peer.link_state, self.peer.next_connect), (0, 'down', 0.0))
        self.assertTrue(self.peer.port_wait)
        self.assertEqual(self.eng.history.hour.links.get('MD2NOD', {}).get('l_try', 0), 0)   # audit: no attempt


class TestSecondLink(rsim.RoutingSimBase):
    """4) the neighbour calls while our link to it stands"""
    typ_ab = rsim.INP
    typ_bc = rsim.INP

    def setUp(self):
        super().setUp()
        self.advance(15)
        self.assertIsNotNone(self.a.db.iscall('CCC')[1])

    def _second(self, eng, other, incoming):
        conn = _FakeConnL2(eng, eng.node_call, other.node_call)
        conn.other = other.db.find_peer(eng.node_call).conn
        conn.is_incoming_conn = incoming
        eng.links._requests.clear()
        eng._handle(('link_up', conn))
        return conn

    def _disconnected(self, eng):
        return [c for a, c in eng.links._requests if a in ('disconnect', 'disconnect_conn')]

    def test_new_link_of_the_higher_caller_ends_old_one_stays(self):
        # A (AAA) called B; B calls A again: caller BBB > AAA - on A the old link (A's) stays
        peer = self.a.db.find_peer('BBB')
        old = peer.conn
        new = self._second(self.a, self.b, incoming=True)
        self.assertIs(peer.conn, old)
        self.assertEqual(self._disconnected(self.a), [new])
        self.assertIsNotNone(self.a.db.iscall('CCC')[1])        # routes kept
        self.assertTrue(peer.is_up)

    def test_same_caller_twice_new_one_stays(self):
        # on B: A's link is incoming (caller AAA); A calls again: the new one replaces it, routes kept
        peer = self.b.db.find_peer('AAA')
        old = peer.conn
        routes = dict(peer.routes)
        new = self._second(self.b, self.a, incoming=True)
        self.assertIs(peer.conn, new)
        self.assertEqual(self._disconnected(self.b), [old])
        self.assertEqual(set(peer.routes), set(routes))
        self.assertTrue(any('replaces the old one, routes kept' in t for t in _changes(self.b)))
        # the old one ends later: no 'down', the link stays up
        self.b._handle(('link_down', old, ''))
        self.assertTrue(peer.is_up)

    def test_frames_on_the_second_link_do_not_move_the_link(self):
        peer = self.a.db.find_peer('BBB')
        old = peer.conn
        new = _FakeConnL2(self.a, 'AAA', 'BBB')
        new.is_incoming_conn = True
        self.a._handle(('rx', new, 0xCF, b'\xff' + b'NODEB '))
        self.assertIs(peer.conn, old)

    def test_counter_check_link_after_a_real_down_clears(self):
        # TNN connect after a down: the routes are new (netrom_status L2MCONNT), unchanged
        peer = self.a.db.find_peer('BBB')
        self.a._handle(('link_down', peer.conn, ''))
        new = self._second(self.a, self.b, incoming=True)
        self.assertIs(peer.conn, new)
        self.assertFalse(peer.routes)


if __name__ == '__main__':
    unittest.main()
