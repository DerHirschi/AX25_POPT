"""Route audit B14: the routing delivers the neighbour table 'suspect_neighbours' (route_findings.NEIGHBOUR_COLUMNS)
- history: link attempts, ups (outgoing), downs, link flaps and echo targets per neighbour in the hour record;
- engine / link manager / NODES receive count them;
- route_stat_provider: table() sums the hours of the range (files, memory, running hour), ping-pong from the
  'best' events, last event and port; route_findings marks a dead neighbour from these rows."""
import unittest
from types import SimpleNamespace

from ax25.ax25_netrom import codec
from core.routing import history as H
from core.routing import route_stat_provider as R
from core.routing.constants import NETROM, INP
from core.statistics import route_findings as rf
from tests.test_routing_sim import WIRE, ENGINES, make_engine, link

T0 = 1800000000.0 - (1800000000.0 % 3600)     # a clock hour start


class TestHistoryCounters(unittest.TestCase):
    def setUp(self):
        self.hist = H.RoutingHistory('', enabled=False)
        self.hist.hour = H.HourStats(T0)

    def test_tries_ups_downs_and_link_flap(self):
        h = self.hist
        for _ in range(3):
            h.link_try('MD2NBR')
        h.link_up('MD2NBR', outgoing=True, now=T0 + 10)
        h.link_down('MD2NBR', now=T0 + 20)
        h.link_up('MD2NBR', outgoing=False, now=T0 + 20 + H.FLAP_WINDOW)          # within the window: flap
        h.link_down('MD2NBR', now=T0 + 1000)
        h.link_up('MD2NBR', outgoing=True, now=T0 + 1001 + H.FLAP_WINDOW)          # too late: no flap
        h.echo('MD2NBR', 'MD4FAR')
        h.echo('MD2NBR', 'MD4FAR')                                                  # distinct targets
        h.echo('MD2NBR', 'MD5XYZ')
        counts = h.hour.neighbour_counts()
        self.assertEqual(counts['MD2NBR'], dict(l_try=3, l_up=3, l_up_out=2, l_down=2, l_flap=1, echo=2))
        rec = h.hour.record(T0 + 3600, 1, 1, {}, {})
        self.assertEqual(rec['echo'], {'MD2NBR': 2})
        self.assertEqual(rec['links']['MD2NBR']['l_try'], 3)

    def test_other_link_counters_are_not_neighbour_counts(self):
        self.hist.hour.count('rtt', 'MD2NBR')
        self.assertEqual(self.hist.hour.neighbour_counts(), {})


class TestEngineHooks(unittest.TestCase):
    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.a = make_engine('MD1AAA', 'NODEA', [('MD2BBB', INP)])
        self.b = make_engine('MD2BBB', 'NODEB', [('MD1AAA', INP)])
        for eng in (self.a, self.b):
            ENGINES[eng.node_call] = eng

    def test_link_up_down_and_try(self):
        pa = self.a.db.find_peer('MD2BBB')
        self.a.links.tick()                                     # PoPT starts an attempt
        ca, _cb = link(self.a, self.b)
        self.a._link_down(ca)
        counts = self.a.history.hour.neighbour_counts()['MD2BBB']
        self.assertEqual((counts['l_try'], counts['l_up'], counts['l_up_out'], counts['l_down']), (1, 1, 1, 1))
        self.assertEqual(self.b.history.hour.neighbour_counts()['MD1AAA'].get('l_up_out', 0), 0)   # incoming
        self.assertEqual(pa.link_state, 'down')

    def test_nodes_entry_naming_us_counts_echo(self):
        eng = make_engine('MD1AAA', 'NODEA', [('MD3CCC', NETROM)])
        peer = eng.db.find_peer('MD3CCC')
        data = (codec.encode_nodes_entry('MD4FAR', 'FAR', 'MD1AAA', 150)        # its best way runs over us
                + codec.encode_nodes_entry('MD5OWN', 'OWN', 'MD3CCC', 150))     # its own way: no echo
        eng.l3.rx_broadcast(peer, data)
        self.assertEqual(eng.history.hour.neighbour_counts(), {'MD3CCC': {'echo': 1}})


class _Engine:
    def __init__(self, history, peers=()):
        self.history = history
        self.peers = list(peers)
        self.check = SimpleNamespace(paths={})

    def want_snapshot(self, *parts):
        pass

    def latest_snapshot(self):
        return dict(peers=self.peers, nodes=[])


def provider(history, peers=(), files=(), events=()):
    eng = _Engine(history, peers)
    ports = {0: SimpleNamespace(portname='AXIP')}
    files, events = list(files), list(events)

    def loader(path, since, until, events_too=True, **_kw):
        return dict(hours=list(files), events=list(events))
    return R.NetRomRoutesProvider(get_engine=lambda: eng, get_ports=lambda: ports, loader=loader)


class TestProviderTable(unittest.TestCase):
    def test_table_declared_with_the_columns_of_route_findings(self):
        prov = provider(H.RoutingHistory('', enabled=False))
        tdef = next(t for t in prov.tables() if t.id == rf.NEIGHBOUR_TABLE)
        self.assertEqual(tuple(c.id for c in tdef.columns), rf.NEIGHBOUR_COLUMNS)
        self.assertFalse(tdef.public)

    def test_rows_sum_memory_file_and_running_hour(self):
        hist = H.RoutingHistory('/nonexistent', enabled=True)
        old = dict(t=T0 - 7200, links={'MD2NBR': dict(l_try=12, l_up_out=0)}, echo={})        # file, out of range
        file_hour = dict(t=T0 - 3600, links={'MD2NBR': dict(l_try=5, l_up=1, l_up_out=1, l_down=1),
                                             'MD9RTT': dict(rtt=4)}, echo={'MD2NBR': 3})
        hist.recent.append(dict(t=T0 - 3600, links=file_hour['links'], echo=file_hour['echo']))  # same hour
        hist.hour = H.HourStats(T0)
        hist.link_try('MD2NBR')
        hist.link_down('MD2NBR', now=T0 + 5)
        hist.link_up('MD2NBR', outgoing=False, now=T0 + 65)
        events = [dict(t=T0 + 65, k='link', x='MD2NBR port 0 up (in)', l='MD2NBR'),
                  dict(t=T0 + 30, k='link', x='MD7OLD port 0 down', l='MD7OLD')]
        prov = provider(hist, peers=[dict(call='MD2NBR', port_id=0), dict(call='MD3IDL', port_id=0)],
                        files=[old, file_hour], events=events)
        rows = prov.table(rf.NEIGHBOUR_TABLE, T0 - 3600, T0 + 3600).rows
        by = {r[0]: rf.as_dict(r) for r in rows}
        self.assertEqual([r[0] for r in rows], ['MD2NBR', 'MD3IDL'])        # MD9RTT: no neighbour counters
        nbr = by['MD2NBR']
        self.assertEqual((nbr['port'], nbr['tries'], nbr['tries_failed'], nbr['ups'], nbr['downs'], nbr['flaps'],
                          nbr['echo'], nbr['p11'], nbr['last'], nbr['peak_h']),
                         ('0 AXIP', 6, 5, 2, 2, 1, 3, None, T0 + 65, 1))
        self.assertEqual(by['MD3IDL']['tries'], 0)                          # configured, nothing happened
        self.assertEqual(rf.neighbour_findings(by['MD2NBR'], 2.0), ())

    def test_dead_neighbour_is_a_finding(self):
        hist = H.RoutingHistory('', enabled=False)
        hist.hour = H.HourStats(T0)
        for _ in range(rf.DEAD_MIN_TRIES):
            hist.link_try('MD6DED')
        prov = provider(hist, peers=[dict(call='MD6DED', port_id=0)])
        row = prov.table(rf.NEIGHBOUR_TABLE, T0 - 3600, T0 + 3600).rows[0]
        self.assertEqual(rf.neighbour_findings(row, 2.0), ('dead',))
        hist.link_up('MD6DED', outgoing=True, now=T0 + 1)                   # counter check: one up, not dead
        row = prov.table(rf.NEIGHBOUR_TABLE, T0 - 3600, T0 + 3600).rows[0]
        self.assertEqual(rf.neighbour_findings(row, 2.0), ())

    def test_pingpong_between_two_neighbours(self):
        events = [dict(t=T0 + 10, k='best', x='MD4FAR MD2NBR>MD3ALT', l=''),
                  dict(t=T0 + 700, k='best', x='MD4FAR MD3ALT>MD2NBR +1', l=''),             # 3 changes
                  dict(t=T0 + 20, k='best', x='MD5TWO MD2NBR>MD3ALT', l=''),
                  dict(t=T0 + 800, k='best', x='MD5TWO MD3ALT>MD2NBR', l=''),                # only 2
                  dict(t=T0 + 30, k='best', x='MD6GON MD2NBR>- +5', l='')]                    # unreachable
        self.assertEqual(R.NetRomRoutesProvider.pingpong_counts(events), {'MD2NBR': 1, 'MD3ALT': 1})
        hist = H.RoutingHistory('', enabled=True)
        hist.path = '/nonexistent'
        prov = provider(hist, events=events)
        rows = {r[0]: rf.as_dict(r) for r in prov.table(rf.NEIGHBOUR_TABLE, T0, T0 + 3600).rows}
        self.assertEqual(rows['MD3ALT']['pingpong'], 1)
        self.assertEqual(rf.neighbour_findings(rows['MD3ALT'], 1.0), ('echo',))

    def test_other_table_and_no_engine(self):
        prov = provider(H.RoutingHistory('', enabled=False))
        self.assertIsNone(prov.table('routes_x', 0, 1))
        self.assertIsNone(R.NetRomRoutesProvider(get_engine=lambda: None).table(rf.NEIGHBOUR_TABLE, 0, 1))


if __name__ == '__main__':
    unittest.main()
