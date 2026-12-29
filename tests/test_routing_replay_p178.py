""" PRIO 178 (KOORDINATION>PRP-105): NET/ROM NODES, INP3 and L3RTT of a capture into the routing layer
(tests/routing_replay_p178.py): no exception, no ERROR in the log, tables bounded and plausible, the best route of a
destination does not flap under steady reports.

The replay corpus stays outside the repository: TestCorpus runs only where replay.corpus.corpus_dir finds its
folders (cb_net_72h/, cb_net_tcp24h/); POPT_FUNK_REPLAY_LIMIT limits the frames per folder (default 200000, 0 = all).
Without it a small synthetic excerpt (MD<n>xxx) runs. """
import json
import os
import unittest

from replay import corpus
from routing_replay_p178 import RoutingReplay

NODE = 'MD9NOD'
LIMIT = int(os.environ.get('POPT_FUNK_REPLAY_LIMIT', '200000') or 0) or None
FOLDERS = ('cb_net_72h', 'cb_net_tcp24h')
# measured (R80, mx-popt-dev and ws2): (folder, frame limit) -> values; the corpus test asks for at least 90 %
MEASURED = {('cb_net_72h', 100000): dict(nodes=158, aliases=137, routes=1782, nodes_routes=551),
            ('cb_net_72h', None): dict(nodes=163, aliases=138, routes=2222),
            ('cb_net_tcp24h', 100000): dict(nodes=150, aliases=125, routes=1473, nodes_routes=487),
            ('cb_net_tcp24h', None): dict(nodes=160, aliases=136, routes=1888)}


def _nodes(t, src, alias, dests):
    return {'dir': 'in', 't': t, 'svc': 'axudp', 'peer': 'peer0', 'frame': {'ax25': {
        'src': [src, 0], 'dst': ['NODES', 0], 'type': 'UI', 'pid': 207,
        'netrom': {'kind': 'nodes', 'alias': alias, 'dest': [
            {'alias': a, 'call': [c, 0], 'q': q, 'via': [v, 0]} for a, c, v, q in dests]}}}}


def _inp3(t, src, rips, dst=NODE, ui=False):
    return {'dir': 'in', 't': t, 'svc': 'axudp', 'peer': 'peer1', 'frame': {'ax25': {
        'src': [src, 0], 'dst': [dst, 0], 'type': 'UI' if ui else 'I', 'pid': 207,
        'netrom': {'kind': 'inp3', 'rip': rips}}}}


def _l3rtt(t, src, origin, ttl=2):
    return {'dir': 'in', 't': t, 'svc': 'axudp', 'peer': 'peer1', 'frame': {'ax25': {
        'src': [src, 0], 'dst': [NODE, 0], 'type': 'I', 'pid': 207,
        'netrom': {'kind': 'l3', 'dest': ['L3RTT', 0], 'origin': [origin, 0], 'ttl': ttl,
                   'l3rtt': {'len': 120}}}}}


def synthetic(hours: float = 2.0):
    """ MD1INP (INP3 every 120 s, an L3RTT every 60 s), MD2NRM (NODES every 300 s); steady values; one broken RIP
    (hops 160, time 25732, like the capture) and a UI to another node in between """
    lines = []
    for t in range(0, int(hours * 3600), 60):
        if t % 120 == 0:
            lines.append(_inp3(t, 'MD1INP', [
                {'call': ['MD3AAA', 0], 'hops': 2, 'tt': 40, 'opt': [{'type': 0, 'alias': 'AAA', 'len': 5}]},
                {'call': ['MD3BBB', 0], 'hops': 3, 'tt': 60, 'opt': []}]))
        if t % 300 == 0:
            lines.append(_nodes(t + 5, 'MD2NRM', 'NRM', [('CCC', 'MD3CCC', 'MD2NRM', 200),
                                                        ('AAA', 'MD3AAA', 'MD2NRM', 150)]))
        lines.append(_l3rtt(t + 7, 'MD1INP', 'MD1INP'))
        lines.append({'dir': 'out', 't': t + 8, 'frame': {'ax25': {'src': [NODE, 0], 'dst': ['NODES', 0]}}})
    lines.append(_inp3(3000.5, 'MD1INP', [{'call': ['MD3BAD', 1], 'hops': 160, 'tt': 25732, 'opt': [],
                                           'bad': 'option'}]))
    lines.append(_inp3(3001.5, 'MD1INP', [{'call': ['MD3ZZZ', 0], 'hops': 1, 'tt': 10, 'opt': []}],
                       dst='MD4OTH', ui=True))
    return sorted(lines, key=lambda d: d['t'])


class TestSynthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rr = RoutingReplay(NODE)
        cls.st = cls.rr.run(iter(synthetic()))

    def test_no_exception_no_error_log(self):
        self.assertEqual(self.st['errors'], {})
        self.assertEqual(self.st['log'].get('ERROR', 0) + self.st['log'].get('CRITICAL', 0), 0, self.rr.log.first)

    def test_fed_and_counted(self):
        self.assertEqual(self.st['inp3'], 61)           # 60 RIFs + the broken one; the UI to MD4OTH is not ours
        self.assertEqual(self.st['nodes_ui'], 24)
        self.assertEqual(self.st['l3rtt'], 120)
        self.assertEqual(self.st['peers'], 2)

    def test_tables_plausible(self):
        nodes = set(self.rr.e.db.nodes)
        self.assertTrue({'MD3AAA', 'MD3BBB', 'MD3CCC'} <= nodes, nodes)
        self.assertNotIn('MD3ZZZ', nodes, 'a UI to another node is not taken')
        self.assertLessEqual(self.st['nodes'], 8)       # 3 reported, the 2 peers, at most the broken one and L3RTT
        self.assertLessEqual(self.st['routes_per_peer_max'], 6)

    def test_nodes_every_entry_and_its_quality(self):
        """ Testwache P178 R1 / R2: a NODES broadcast with several entries gives exactly that many ways over the
        neighbour, each with its own quality in the order reported (not only the first entry, not a wrong byte) """
        dests = [('D1', 'MD6AAA', 'MD2NRM', 250), ('D2', 'MD6BBB', 'MD2NRM', 200), ('D3', 'MD6CCC', 'MD2NRM', 150),
                 ('D4', 'MD6DDD', 'MD2NRM', 100), ('D5', 'MD6EEE', 'MD2NRM', 60)]
        rr = RoutingReplay(NODE, tick=False)
        rr.run(iter([_nodes(1.0, 'MD2NRM', 'NRM', dests)]))
        peer = rr.e.db.find_peer('MD2NRM')
        got = {call: peer.routes[call].quality for _a, call, _v, _q in dests if call in peer.routes}
        self.assertEqual(sorted(got), sorted(call for _a, call, _v, _q in dests), 'every entry of the broadcast')
        order = [call for _a, call, _v, _q in dests]
        # stored as a transport time: the best reported quality is the lowest time
        self.assertEqual(sorted(got, key=lambda c: got[c]), order, f'times in the reported order: {got}')
        self.assertEqual(len(set(got.values())), len(dests), got)

    def test_no_flapping_under_steady_reports(self):
        self.assertEqual(self.st['best_changes'], 0, self.rr.best_changes)

    def test_flap_count_sees_a_change(self):
        """ counter-check of the measure: two neighbours report the same node, better and worse in turn """
        lines = []
        for i, t in enumerate(range(0, 7200, 300)):
            high, low = (250, 100) if i % 2 else (100, 250)
            lines.append(_nodes(t, 'MD2NRM', 'NRM', [('AAA', 'MD3AAA', 'MD2NRM', high)]))
            lines.append(_nodes(t + 1, 'MD2OTH', 'OTH', [('AAA', 'MD3AAA', 'MD2OTH', low)]))
        rr = RoutingReplay(NODE)
        self.assertGreater(rr.run(iter(lines))['best_changes'], 10)

    def test_clock_ran(self):
        self.assertGreaterEqual(self.st['seconds_sim'], 7000)


def _probe(t, direction, nb):
    """ the station's own L3RTT probe to nb (out) or its return from nb (in) """
    src, dst = (NODE, nb) if direction == 'out' else (nb, NODE)
    return {'dir': direction, 't': t, 'svc': 'axudp', 'peer': 'peer1', 'frame': {'ax25': {
        'src': [src, 0], 'dst': [dst, 0], 'type': 'I', 'pid': 207,
        'netrom': {'kind': 'l3', 'dest': ['L3RTT', 0], 'origin': [NODE, 0], 'ttl': 2, 'l3rtt': {'len': 120}}}}}


class TestRttAndAuto(unittest.TestCase):
    """ part 2 and 3 (KOORDINATION, PRIO 178): link times from the capture's own probes; AutoRoute on """
    def test_rtt_from_own_probes(self):
        lines = synthetic(0.5)
        lines += [_probe(t, 'out', 'MD1INP') for t in range(30, 1800, 120)]
        lines += [_probe(t + 0.5, 'in', 'MD1INP') for t in range(30, 1800, 120)]
        rr = RoutingReplay(NODE, rtt=True)
        st = rr.run(iter(sorted(lines, key=lambda d: d['t'])))
        self.assertEqual(st['rtt'], 15)
        self.assertLess(rr.e.db.find_peer('MD1INP').quality, 100, 'the measured link time, not the replay default')
        self.assertEqual(st['errors'], {})

    def _auto(self, **cfg):
        from core.routing.config import getNew_auto_cfg
        rr = RoutingReplay(NODE, auto=dict(getNew_auto_cfg(), **cfg))
        return rr, rr.run(iter(synthetic()))

    def test_auto_adds_the_neighbours(self):
        rr, st = self._auto(unknown=True)
        self.assertEqual(st['auto_added'], 2)
        self.assertEqual(st['errors'], {})
        self.assertTrue({'MD3AAA', 'MD3BBB', 'MD3CCC'} <= set(rr.e.db.nodes))
        self.assertEqual(st['log'].get('ERROR', 0), 0, rr.log.first)

    def test_auto_refuses_by_its_rules(self):
        _rr, st = self._auto()                          # default: unknown distance refused (no locator here)
        self.assertEqual((st['auto_added'], st['peers']), (0, 0))
        self.assertIn('unknown_distance', st['refused'])
        _rr, st = self._auto(unknown=True, max_links=1)
        self.assertEqual(st['auto_added'], 1)
        self.assertIn('max_links', st['refused'])


@unittest.skipUnless(any(corpus.corpus_dir(f) for f in FOLDERS), 'replay corpus not found (replay.corpus.corpus_dir)')
class TestCorpus(unittest.TestCase):
    """ the real capture (anonymised): numbers against head.json of each folder """
    def _run(self, folder):
        path = corpus.corpus_dir(folder)
        if path is None:
            self.skipTest(f'{folder} not found')
        head = corpus.head(path)
        self.assertTrue(head, 'head.json of the folder')
        rr = RoutingReplay('MD5AAA')
        st = rr.run(corpus.iter_lines(os.path.join(path, 'axudp.jsonl'), limit=LIMIT))
        print(f'\n{folder}: {json.dumps(st)}')
        self.assertEqual(st['errors'], {})
        self.assertEqual(st['log'].get('ERROR', 0) + st['log'].get('CRITICAL', 0), 0, rr.log.first)
        self.assertLessEqual(st['nodes'], head['stations'])
        self.assertLessEqual(st['aliases'], head['aliases'])
        self.assertLessEqual(st['peers'], head['peers'])
        per_100k = st['wall_s'] * 100_000 / max(1, st['frames'])
        self.assertLess(per_100k, 120, 'seconds per 100k frames')
        self.assertLess(st['peak_kb'], 200_000)
        # Testwache P178 (R1/R2): lower bounds - 90 % of what the replay measured (local, R80), and NODES qualities
        # of many values (a decoder that reads one entry or a wrong byte stays far below)
        low = MEASURED.get((folder, LIMIT))
        if low is not None:
            for key, value in low.items():
                self.assertGreaterEqual(st[key], int(0.9 * value), f'{key}: {st[key]} < 90 % of {value}')
        self.assertGreaterEqual(st['nodes_quals'], 20, 'NODES qualities: too few different values')
        # every NODES broadcast decodes to its JSON entries with their qualities (R1: one entry, R2: wrong byte)
        self.assertEqual(st['nodes_decoded'], st['nodes_entries'], 'NODES entries decoded')
        self.assertEqual(st['nodes_same'], st['nodes_ui'], 'NODES broadcasts decoded unchanged')
        self.assertGreater(st['nodes_ui'], 0)
        return st

    def test_cb_net_72h(self):
        self._run('cb_net_72h')

    def test_cb_net_tcp24h(self):
        self._run('cb_net_tcp24h')


if __name__ == '__main__':
    unittest.main()
