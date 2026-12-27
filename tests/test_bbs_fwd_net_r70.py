"""PRIO 101 (c), BBS part: the facade query bbs.fwd_net and its data (bbs/bbs_fwd_net.py, bbs_main.get_fwd_net),
spec bbs_forward.md 3.20. Sums and weighted medians over the days, order, partner filter, maxima and byte budget
with more, reachable asked only for the boxes sent, the partner values, argument checks, BBS off, only plain
wire data without BIDs or user calls. Fake core and fake DB, no Tk. Calls invented (MD<n>xxx)."""
import json
import threading
import unittest
from unittest import mock

import cli  # noqa: F401
from bbs import bbs_fwd_net as fn
from bbs import bbs_net_data as nd
from bbs import bbs_ui_port_paths as port
from bbs.bbs_status import BBSStatus
from core.ui_port import QUERIES
from core.ui_port.queries import QueryRefused
from core.ui_port.plain import thaw
from bbs_facade_world import FacadeWorld

OWN = 'MD1BBS'
NOW = 1_800_000_000.0           # 2027-01-15 08:00 UTC
DAY = nd.utc_day(NOW)


def edge(src, dst, n, med, day=DAY, n_bl=0):
    return {'day': day, 'src_call': src, 'dst_call': dst, 'n': n, 'n_pn': n - n_bl, 'n_bl': n_bl, 'med_s': med,
            'max_s': med}


def origin(org, via, n, hops, day=DAY):
    return {'day': day, 'origin_call': org, 'via_call': via, 'n': n, 'med_hops': hops, 'med_s': 60, 'max_s': 60}


def node(call, address='', last='2027-01-15 07:00:00', src='r'):
    return {'callsign': call, 'address': address, 'first_seen': '2027-01-01 00:00:00', 'last_seen': last,
            'src': src}


class Build(unittest.TestCase):
    def test_sum_and_weighted_median(self):
        rows = [edge('MD2BBS', OWN, 10, 600, '2027-01-14', n_bl=4), edge('MD2BBS', OWN, 30, 60),
                edge('MD3BBS', 'MD2BBS', 5, 7200)]
        out = fn.sum_edges(rows)
        self.assertEqual(out[0], {'src': 'MD2BBS', 'dst': OWN, 'n': 40, 'n_bl': 4, 'med_s': 60, 'last_day': DAY})
        self.assertEqual([e['src'] for e in out], ['MD2BBS', 'MD3BBS'])           # most mails first
        self.assertEqual(fn.weighted_median([(10, 1), (20, 1)]), 10)
        self.assertIsNone(fn.weighted_median([(10, 0), (None, 3)]))
        org = fn.sum_origins([origin('MD5BBS', 'MD2BBS', 3, 4), origin('MD5BBS', 'MD2BBS', 1, 2, '2027-01-14')])
        self.assertEqual(org, [{'origin': 'MD5BBS', 'via': 'MD2BBS', 'n': 4, 'med_hops': 4}])

    def test_nodes_partners_first_reachable_only_for_sent(self):
        asked = []
        nodes = [node('MD5BBS', 'MD5BBS.#ABC.DEU.EU', last='2027-01-15 07:59:00', src='passive'),
                 node('MD2BBS', 'MD2BBS.#XYZ.DEU.EU', last='2027-01-10 00:00:00')]
        out = fn.build(OWN, 30, nodes, [], [], {'MD2BBS': {'bps': 100}},
                       reachable=lambda c: asked.append(c) or ('mh' if c == 'MD5BBS' else ''))
        self.assertEqual([n['call'] for n in out['nodes']], ['MD2BBS', 'MD5BBS'])
        first = out['nodes'][1]
        self.assertEqual((first['region'], first['passive'], first['reachable'], first['partner']),
                         ('ABC.DEU.EU', True, 'mh', False))
        self.assertEqual(first['last'], NOW - 60)
        self.assertEqual(sorted(asked), ['MD2BBS', 'MD5BBS'])
        with mock.patch.object(fn, 'NODES_MAX', 1):
            asked.clear()
            out = fn.build(OWN, 30, nodes, [], [], {}, reachable=lambda c: asked.append(c) or '')
        self.assertTrue(out['more'])
        self.assertEqual(asked, ['MD5BBS'])                                       # never for a box left out

    def test_reachable_error_stays_empty(self):
        out = fn.build(OWN, 30, [node('MD5BBS')], [], [], {}, reachable=lambda c: 1 / 0)
        self.assertEqual(out['nodes'][0]['reachable'], '')

    def test_partner_filter(self):
        edges = [edge('MD2BBS', OWN, 5, 60), edge('MD3BBS', 'MD2BBS', 4, 60), edge('MD7BBS', OWN, 9, 60)]
        origins = [origin('MD5BBS', 'MD2BBS', 3, 2), origin('MD6BBS', 'MD7BBS', 3, 2)]
        nodes = [node(c) for c in ('MD2BBS', 'MD3BBS', 'MD5BBS', 'MD6BBS', 'MD7BBS')]
        out = fn.build(OWN, 30, nodes, edges, origins, {'MD2BBS': {}, 'MD7BBS': {}}, partner='md2bbs')
        self.assertEqual({(e['src'], e['dst']) for e in out['edges']}, {('MD2BBS', OWN), ('MD3BBS', 'MD2BBS')})
        self.assertEqual([o['origin'] for o in out['origins']], ['MD5BBS'])
        self.assertEqual(sorted(n['call'] for n in out['nodes']), ['MD2BBS', 'MD3BBS', 'MD5BBS'])
        self.assertEqual(list(out['partners']), ['MD2BBS'])

    def test_maxima_and_byte_budget(self):
        edges = [edge(f'MD{i % 9 + 1}X{i}', OWN, 1 + i % 7, 60) for i in range(fn.EDGES_MAX + 10)]
        out = fn.build(OWN, 30, [], edges, [], {})
        self.assertTrue(out['more'])
        self.assertLessEqual(len(out['edges']), fn.EDGES_MAX)
        many = [node(f'MD{i % 9 + 1}Y{i}', 'MD1Y.#' + 'A' * 40 + '.DEU.EU') for i in range(fn.NODES_MAX)]
        edges = [edge(f'MD{i % 9 + 1}X{i}', f'MD{i % 9 + 1}Z{i}', 1, 60) for i in range(fn.EDGES_MAX)]
        origins = [origin(f'MD{i % 9 + 1}Q{i}', f'MD{i % 9 + 1}R{i}', 1, 2) for i in range(fn.ORIGINS_MAX)]
        out = fn.build(OWN, 30, many, edges, origins, {})
        self.assertLessEqual(len(json.dumps(out, separators=(',', ':'))), fn.RESULT_BUDGET)
        self.assertTrue(out['more'])
        self.assertLess(len(out['edges']), fn.EDGES_MAX)                         # the edges go first

    def test_only_known_fields(self):
        rows = [dict(node('MD5BBS'), bid='4711_MD2BBS', subject='Geheim')]
        out = fn.build(OWN, 30, rows, [dict(edge('MD5BBS', OWN, 1, 1), bid='x')], [], {})
        text = json.dumps(out)
        self.assertNotIn('4711', text)
        self.assertNotIn('Geheim', text)
        self.assertEqual(set(out['nodes'][0]), {'call', 'haddr', 'region', 'first', 'last', 'partner',
                                                'reachable', 'passive'})

    def test_haddr_for_a_network_client(self):
        """ R71: 'haddr', not 'address' - a network client below admin sees the H address; what is no H address
            (an IP, a host name, junk) never reaches the answer, since the key no longer redacts it """
        from core.ui_port import leaks
        rows = [node('MD5BBS', 'md5bbs.#nrw.deu.eu'), node('MD6BBS', '10.0.0.7'), node('MD7BBS', 'box.example.org'),
                node('MD8BBS', 'MD8BBS.192.0.2.4'), node('MD9BBS', 'MD9BBS.DEU.EU'), node('MD2BBA', 'MD2 BBA')]
        out = fn.build(OWN, 30, rows, [], [], {})
        got = {n['call']: (n['haddr'], n['region']) for n in out['nodes']}
        self.assertEqual(got['MD5BBS'], ('MD5BBS.#NRW.DEU.EU', got['MD5BBS'][1]))
        self.assertTrue(got['MD5BBS'][1])
        for call in ('MD6BBS', 'MD7BBS', 'MD8BBS', 'MD2BBA'):
            self.assertEqual(got[call][0], '', call)
        self.assertEqual(got['MD9BBS'][0], 'MD9BBS.DEU.EU')
        seen = leaks.redact_result(out)
        self.assertEqual(seen['nodes'], out['nodes'])                   # nothing redacted: the view shows it
        self.assertEqual([p for p, why in leaks.find_secrets(out) if why != 'host name'], [])
        self.assertNotIn('10.0.0.7', json.dumps(seen))
        self.assertNotIn('EXAMPLE', json.dumps(seen))
        self.assertEqual(leaks.redact_result({'address': '10.0.0.7'}), {'address': '***'})   # the key still does

    def test_the_network_view_reads_haddr(self):
        """ the consumer moves along (GUI-2, gui/netmap/model.parse_fwd_net): the station name from 'haddr' """
        from gui.netmap.model import parse_fwd_net
        out = fn.build(OWN, 30, [node('MD5BBS', 'MD5BBS.#NRW.DEU.EU')], [], [], {})
        self.assertEqual(parse_fwd_net(out).graph.stations['MD5BBS'].alias, 'MD5BBS.#NRW.DEU.EU')


class FakeNetDB:
    def __init__(self):
        self.since = []

    def bbs_net_edges_upsert(self, rows):
        pass

    def bbs_net_origins_upsert(self, rows):
        pass

    def bbs_net_node_upsert(self, *a, **k):
        pass

    def bbs_net_nodes(self):
        return [node('MD2BBS', 'MD2BBS.#XYZ.DEU.EU')]

    def bbs_net_edges_since(self, day):
        self.since.append(day)
        return [edge('MD2BBS', OWN, 5, 120)]

    def bbs_net_origins_since(self, day):
        return [origin('MD5BBS', 'MD2BBS', 5, 3)]


class Wiring(unittest.TestCase):
    def box(self, db):
        from bbs.bbs_main import BBS
        b = object.__new__(BBS)
        b._logTag = 'test: '
        b._pms_cfg = {'user': OWN, 'fwd_balance_fail_h': 6}
        b._fwd_cfg = {'MD2BBS': {'fwd_balance_pn': True}, 'MD3BBS': {}}
        b._db = db
        b._net = nd.NetDayStore(OWN)
        b._net_lock = threading.Lock()
        b._port_handler = mock.Mock(spec=['get_routing_engine', 'get_mh'])
        b._port_handler.get_routing_engine.return_value = None
        b._port_handler.get_mh.return_value = None
        b._mb_rx_sender_known = lambda call: call == 'MD2BBS'
        b._status = BBSStatus()
        b._fwd_BBS_q = {}
        return b

    def test_get_fwd_net(self):
        db = FakeNetDB()
        b = self.box(db)
        b._status.note_error('MD3BBS', 'timeout', now=NOW - 7 * 3600)
        out = b.get_fwd_net(7, '', now=NOW)
        self.assertEqual(db.since, [nd.utc_day(NOW - 6 * 86400)])                 # 7 days including today
        self.assertEqual((out['own'], out['days'], out['edges'][0]['n']), (OWN, 7, 5))
        self.assertEqual(out['nodes'][0]['reachable'], 'beacon')
        self.assertTrue(out['partners']['MD2BBS']['balance_pn'])
        self.assertTrue(out['partners']['MD3BBS']['down'])
        self.assertEqual(out['partners']['MD3BBS']['fail_since'], NOW - 7 * 3600)
        self.assertEqual(out['partners']['MD2BBS']['bl_group'], '')

    def test_partner_held_and_queue(self):
        """ R71 (GUI-2>BBS-20): held = the sysop block, queue {n, oldest} = the open entries (flag F, S=, ...) """
        b = self.box(FakeNetDB())
        b._status.block('MD3BBS')
        b._fwd_BBS_q = {'MD2BBS': {'bbs_fwd_q': {'1': {'fwd_id': '1', 'flag': 'F', 'trys': 2},
                                                 '2': {'fwd_id': '2', 'flag': 'S=', 'trys': 0},
                                                 '3': {'fwd_id': '3', 'flag': 'S+', 'trys': 0}}}}
        b._fwd_q_seen = {'1': NOW - 600, '2': NOW - 60, '3': NOW - 9000}
        out = b.get_fwd_net(30, '', now=NOW)['partners']
        self.assertEqual((out['MD2BBS']['held'], out['MD3BBS']['held']), (False, True))
        self.assertEqual(out['MD2BBS']['queue'], {'n': 2, 'oldest': NOW - 600})     # S+ is sent, not open
        self.assertEqual(out['MD3BBS']['queue'], {'n': 0, 'oldest': None})
        json.dumps(out)

    def test_queue_not_readable_left_out_with_a_warning(self):
        from cfg.logger_config import BBS_LOG
        b = self.box(FakeNetDB())
        b._fwd_BBS_q = {'MD2BBS': 'kaputt'}
        with self.assertLogs(BBS_LOG, level='WARNING'):
            out = b.get_fwd_net(30, '', now=NOW)['partners']
        self.assertEqual(out['MD2BBS']['queue'], {'n': 0, 'oldest': None})

    def test_without_net_tables_only_partners(self):
        b = self.box(object())
        out = b.get_fwd_net(30, '', now=NOW)
        self.assertEqual((out['nodes'], out['edges'], out['origins']), ([], [], []))
        self.assertEqual(sorted(out['partners']), ['MD2BBS', 'MD3BBS'])


class Facade(unittest.TestCase):
    def ask(self, bbs, **args):
        world = FacadeWorld(self, bbs, role='operator')
        seen = []
        sub = world.client.subscribe(lambda kind, fields: seen.append(dict(fields)), kinds={'job_done'})
        try:
            job = world.client.query('bbs.fwd_net', **args)
        except QueryRefused as ex:                  # refused at once (types of the registration)
            return {'ok': False, 'error': str(ex)}
        world.pump()
        sub.drain()
        [got] = [f for f in seen if f['id'] == job]
        return got

    def bbs(self):
        bbs = mock.MagicMock()
        bbs.get_fwd_net.side_effect = lambda days, partner: fn.build(OWN, days, [node('MD2BBS')],
                                                                    [edge('MD2BBS', OWN, 1, 1)], [], {})
        return bbs

    def test_registered(self):
        q = QUERIES['bbs.fwd_net']
        self.assertEqual((q.role, q.slow, q.local_only), ('operator', True, True))

    def test_answer_plain(self):
        bbs = self.bbs()
        got = self.ask(bbs, days=7, partner='md2bbs')
        self.assertTrue(got['ok'], got)
        res = thaw(got['result'])
        self.assertEqual((res['own'], res['days'], res['edges'][0]['src']), (OWN, 7, 'MD2BBS'))
        bbs.get_fwd_net.assert_called_once_with(7, 'MD2BBS')

    def test_bad_args_refused(self):
        for args in ({'days': 0}, {'days': 91}, {'days': '30'}, {'days': True}, {'partner': 'MD2BBS-1'},
                     {'partner': 'X' * 10}, {'partner': 5}):
            with self.subTest(args):
                bbs = self.bbs()
                got = self.ask(bbs, **args)
                self.assertFalse(got['ok'], got)
                bbs.get_fwd_net.assert_not_called()

    def test_bbs_off(self):
        got = self.ask(None)
        self.assertEqual((got['ok'], got['error']), (False, port.OFF))


if __name__ == '__main__':
    unittest.main()
