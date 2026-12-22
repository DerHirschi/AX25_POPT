"""
APRS tracer T1 (DEV-APRS SKIZZE_APRS_TRACER): beacon runs and echoes, ways, digi roles, limits, persistence,
old data. Synthetic lines in the real format (there are no recorded tracer echoes, TESTWACHE>APRS-1); nothing
is sent, the beacon itself is not touched.
"""
import cli  # noqa: F401  (import order: avoids circular imports)

import pickle
import unittest
from collections import deque

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, make_aprs_main
from ax25aprs.aprs_dec import parse_aprs_fm_aprsframe
from ax25aprs.aprs_tracer_model import (DAY_S, ECHO_WAIT_S, TracerModel, igate_fm_path, path_digis,
                                        tracer_limits, tracer_stamp)

T0 = 1766370000.0
POS = '=5000.00N/00800.00E%'


def beacon(ts, loc='JO40'):
    return f'{POS}PoPT-Tracer #{loc}#{ts}#'


def line(ts, path, loc='JO40', src='MD1TRC'):
    """ TNC2 line as it comes from APRS-IS / the monitor """
    pack = parse_aprs_fm_aprsframe(f'{src}>APZPOP,{path}:{beacon(ts, loc)}')
    assert pack, path
    return pack


def rf(ts, path, port='1', **kw):
    pack = line(ts, path, **kw)
    pack['port_id'] = port
    return pack


def is_(ts, path, **kw):
    pack = line(ts, path, **kw)
    pack['port_id'] = 'I-NET'
    return pack


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now


STATIONS = {
    'MD2DIG': {'pos': (50.1, 8.1), 'symbol': ('/', '#')},
    'MD4DIG': {'pos': (50.6, 8.4), 'symbol': ('S', '#')},
    'MD3IG': {'pos': (49.0, 7.0), 'symbol': ('I', '&')},
    'MD6GW': {'pos': None, 'symbol': ('/', '&')},
}


def model(clock=None, **kw):
    return TracerModel(clock=clock or Clock(), station=STATIONS.get, home=lambda: (50.0, 8.0), **kw)


class TestParse(unittest.TestCase):
    def test_stamp(self):
        self.assertEqual(tracer_stamp(f'PoPT-Tracer #JO40#{T0 + 0.25}#'), T0 + 0.25)
        self.assertEqual(tracer_stamp('PoPT-Tracer ##1766370000#'), T0)          # no locator
        self.assertEqual(tracer_stamp('PoPT-Tracer #JO40ab#1766370000.5# 73'), T0 + 0.5)
        for bad in ('', None, 'PoPT-Tracer #JO40#abc#', 'PoPT-Tracer #JO40#123#', 'Tracer #JO40#1766370000#',
                    'PoPT-Tracer #' + 'X' * 40 + '#1766370000#'):
            self.assertIsNone(tracer_stamp(bad), bad)

    def test_digi_roles(self):
        """ user wish 22.12.: repeating digi, fill-in, IGate, unknown - never guessed """
        roles = lambda path, st=None: [(d['call'], d['role']) for d in path_digis(path, st)]  # noqa: E731
        self.assertEqual(roles(['MD2DIG', 'WIDE1*']), [('MD2DIG', 'fillin')])
        self.assertEqual(roles(['MD2DIG*', 'WIDE1*']), [('MD2DIG', 'fillin')])
        self.assertEqual(roles(['MD2DIG', 'WIDE1', 'MD4DIG', 'WIDE2*']), [('MD2DIG', 'fillin'), ('MD4DIG', 'digi')])
        self.assertEqual(roles(['MD2DIG', 'WIDE1', 'MD4DIG*', 'WIDE2-1']), [('MD2DIG', 'fillin'), ('MD4DIG', 'unknown')])
        self.assertEqual(roles(['MD4DIG', 'WIDE2*', 'WIDE2-1']), [('MD4DIG', 'digi')])
        self.assertEqual(roles(['MD8XYZ*']), [('MD8XYZ', 'unknown')])                    # explicit via
        self.assertEqual(roles(['MD8XYZ*'], STATIONS.get), [('MD8XYZ', 'unknown')])        # not in the list
        self.assertEqual(roles(['MD4DIG*'], STATIONS.get), [('MD4DIG', 'digi')])          # digi symbol
        self.assertEqual(roles(['MD6GW*'], STATIONS.get), [('MD6GW', 'igate')])          # IGate symbol only
        self.assertEqual(roles(['WIDE1-1', 'WIDE2-1']), [])                                # not repeated
        self.assertEqual(roles(['WIDE1*', 'WIDE2-1']), [])                                 # untraced: no call
        self.assertEqual(roles(['MD2DIG', 'WIDE1*', 'qAR', 'MD3IG']), [('MD2DIG', 'fillin')])   # IS part ignored
        self.assertEqual(roles(['TCPIP*', 'qAC', 'MD5SRV']), [])

    def test_more_real_paths(self):
        """ TESTWACHE>APRS-2: qAO counts as IGate, qAS/qAX have none; three digis """
        self.assertEqual(igate_fm_path(['MD2DIG', 'WIDE1*', 'qAO', 'MD3IG-10']), ('qAO', 'MD3IG-10'))
        self.assertEqual(igate_fm_path(['MD2DIG', 'WIDE1*', 'qAS', 'MD5SRV']), ('qAS', ''))
        self.assertEqual(igate_fm_path(['MD2DIG', 'WIDE1*', 'qAX', 'MD5SRV']), ('qAX', ''))
        digis = path_digis(['MD2DIG-2', 'WIDE1', 'MD4DIG', 'MD6DIG', 'WIDE2*'])
        self.assertEqual([(d['call'], d['role']) for d in digis],
                         [('MD2DIG-2', 'fillin'), ('MD4DIG', 'unknown'), ('MD6DIG', 'digi')])

    def test_igate(self):
        self.assertEqual(igate_fm_path(['MD2DIG', 'WIDE1*', 'qAR', 'MD3IG']), ('qAR', 'MD3IG'))
        self.assertEqual(igate_fm_path(['WIDE1-1', 'qAo', 'MD3IG']), ('qAo', 'MD3IG'))
        self.assertEqual(igate_fm_path(['TCPIP*', 'qAC', 'MD5SRV']), ('qAC', ''))
        self.assertEqual(igate_fm_path(['MD2DIG*']), ('', ''))
        self.assertEqual(igate_fm_path('MD2DIG,WIDE1*,qAR,MD3IG', via='MD3IG'), ('qAR', 'MD3IG'))

    def test_real_parser_line(self):
        pack = line(T0, 'MD2DIG,WIDE1*,qAR,MD3IG')
        self.assertEqual(pack['path'], ['MD2DIG', 'WIDE1*', 'qAR', 'MD3IG'])
        self.assertEqual(tracer_stamp(pack['comment']), T0)


class TestRuns(unittest.TestCase):
    def test_echo_of_older_beacon_counts(self):
        """ F1: the echo of beacon 1 after beacon 2 went out still belongs to beacon 1 """
        clock = Clock()
        m = model(clock)
        r1 = m.sent(T0, '1', ['WIDE1-1'])
        clock.now = T0 + 300
        r2 = m.sent(T0 + 300, '1', ['WIDE1-1'])
        clock.now = T0 + 302
        self.assertEqual(m.echo(rf(T0, 'MD2DIG,WIDE1*')), r1)
        self.assertEqual(m.echo(rf(T0 + 300, 'MD2DIG,WIDE1*')), r2)
        runs = m.runs()
        self.assertEqual([r['id'] for r in runs], [r2, r1])                 # newest first
        self.assertEqual(runs[1]['rf'][0]['rtt'], 302.0)
        self.assertEqual(runs[0]['rf'][0]['rtt'], 2.0)

    def test_changed_locator(self):
        """ F2: the own locator changed between beacon and echo """
        clock = Clock(T0 + 1)
        m = model(clock)
        rid = m.sent(T0)
        self.assertEqual(m.echo(rf(T0, 'MD2DIG,WIDE1*', loc='JO41ab')), rid)

    def test_rf_and_is_apart(self):
        clock = Clock(T0 + 2)
        m = model(clock)
        rid = m.sent(T0, '1', ['WIDE1-1'])
        m.echo(rf(T0, 'MD2DIG,WIDE1*'))
        clock.now = T0 + 3
        m.echo(is_(T0, 'MD2DIG,WIDE1*,qAR,MD3IG'))
        run = m.runs()[0]
        self.assertEqual(run['id'], rid)
        self.assertEqual(run['result'], 'rf+is')
        rf_copy, is_copy = run['rf'][0], run['is'][0]
        self.assertEqual((rf_copy['channel'], rf_copy['last_digi'], rf_copy['igate']), ('rf', 'MD2DIG', ''))
        self.assertEqual((is_copy['channel'], is_copy['igate'], is_copy['q']), ('is', 'MD3IG', 'qAR'))
        self.assertEqual(rf_copy['way'], 'MD2DIG | RF')
        self.assertEqual(is_copy['way'], 'MD2DIG | MD3IG')
        self.assertEqual(rf_copy['digis'][0]['role'], 'fillin')
        self.assertAlmostEqual(rf_copy['dist_km'], 13.6, delta=0.5)
        kinds = [h['kind'] for h in is_copy['route']]
        self.assertEqual(kinds, ['sender', 'digi', 'igate', 'aprs-is', 'own'])
        self.assertEqual(run['way'], 'MD2DIG | RF')                            # first echo = main way

    def test_channel_from_path(self):
        m = model(Clock(T0 + 2))
        m.sent(T0)
        pack = line(T0, 'MD2DIG,WIDE1*,qAR,MD3IG')
        pack['port_id'] = '1'                                                 # IS line without I-NET port
        m.echo(pack)
        self.assertEqual(len(m.runs()[0]['is']), 1)

    def test_not_an_echo(self):
        m = model(Clock(T0 + 2))
        m.sent(T0)
        self.assertIsNone(m.echo(rf(T0, 'WIDE1-1')))                         # our own frame, not repeated
        self.assertIsNone(m.echo({'from': 'MD1TRC', 'comment': 'hallo', 'path': ['MD2DIG*']}))
        self.assertIsNone(m.echo(None))
        self.assertIsNone(m.echo(rf(T0 + 3600, 'MD2DIG,WIDE1*')))             # stamp in the future
        self.assertIsNone(m.echo(rf(T0 - 2 * DAY_S, 'MD2DIG,WIDE1*')))        # far too old
        self.assertEqual(m.runs()[0]['rf'], [])

    def test_same_way_once(self):
        m = model(Clock(T0 + 2))
        m.sent(T0)
        _rid, copy = m.add_echo(rf(T0, 'MD2DIG,WIDE1*', port='1'))
        self.assertIsNotNone(copy)
        rid, copy = m.add_echo(rf(T0, 'MD2DIG,WIDE1*', port='2'))            # same frame on a second port
        self.assertIsNotNone(rid)
        self.assertIsNone(copy)
        m.echo(is_(T0, 'MD2DIG,WIDE1*,qAR,MD3IG'))
        m.echo(is_(T0, 'MD2DIG,WIDE1*,qAR,MD3IG'))
        run = m.runs()[0]
        self.assertEqual((len(run['rf']), len(run['is'])), (1, 1))
        self.assertEqual(m.ways()[0]['count'], 1)

    def test_unknown_beacon_after_restart(self):
        """ echo of a beacon sent before a restart: a run without send data, in time order """
        clock = Clock(T0 + 600)
        m = model(clock)
        m.sent(T0 + 500)
        rid = m.echo(rf(T0, 'MD2DIG,WIDE1*'))
        runs = m.runs()
        self.assertEqual([r['ts'] for r in runs], [T0 + 500, T0])
        self.assertEqual((runs[1]['id'], runs[1]['sent']), (rid, False))

    def test_results(self):
        clock = Clock()
        m = model(clock)
        m.sent(T0)
        self.assertEqual(m.runs()[0]['result'], 'pending')
        clock.now = T0 + ECHO_WAIT_S + 1
        self.assertEqual(m.runs()[0]['result'], 'none')
        m.sent(clock.now)
        m.echo(is_(clock.now, 'WIDE1-1,qAo,MD3IG'))
        self.assertEqual(m.runs()[0]['result'], 'is')
        self.assertEqual(m.runs()[0]['is'][0]['way'], ' | MD3IG')            # IGate heard us direct

    def test_way_change_and_timeline(self):
        clock = Clock()
        m = model(clock)
        for i, path in enumerate(('MD2DIG,WIDE1*', 'MD2DIG,WIDE1*', None, 'MD4DIG,WIDE2*', 'MD4DIG,WIDE2*')):
            ts = T0 + i * 600
            clock.now = ts + 1
            m.sent(ts)
            if path:
                m.echo(rf(ts, path))
        clock.now += ECHO_WAIT_S
        runs = m.runs()
        self.assertEqual([r['changed'] for r in runs], [False, True, False, False, False])
        self.assertEqual([w for _id, w in m.timeline()],
                         ['MD2DIG | RF', 'MD2DIG | RF', None, 'MD4DIG | RF', 'MD4DIG | RF'])
        self.assertEqual(len(m.timeline(2)), 2)

    def test_way_statistics(self):
        clock = Clock()
        m = model(clock)
        for i, rtt in enumerate((1.0, 2.0, 4.0)):
            ts = T0 + i * 600
            m.sent(ts)
            clock.now = ts + rtt
            m.echo(is_(ts, 'MD2DIG,WIDE1*,qAR,MD3IG'))
        clock.now = T0 + 2000
        m.sent(clock.now)
        clock.now += 1
        m.echo(is_(T0 + 1999, 'MD4DIG,WIDE2*,qAR,MD3IG'))
        ways = m.ways()
        self.assertEqual([(w['key'], w['count']) for w in ways], [('MD2DIG | MD3IG', 3), ('MD4DIG | MD3IG', 1)])
        self.assertEqual(ways[0]['rtt_median'], 2.0)
        self.assertEqual(ways[0]['share'], 0.75)
        by_igate = m.ways(by='igate')
        self.assertEqual([(w['key'], w['count'], w['share']) for w in by_igate], [('MD3IG', 4, 1.0)])

    def test_alarm_only_rf_digis(self):
        """ F5 / T6: a far IGate is no DX over RF """
        m = model(Clock(T0 + 2))
        m.sent(T0)
        _rid, near_far_igate = m.add_echo(is_(T0, 'MD2DIG,WIDE1*,qAR,MD3IG'))   # MD3IG ~ 140 km
        _rid, far_digi = m.add_echo(rf(T0, 'MD2DIG,WIDE1,MD4DIG,WIDE2*'))      # MD4DIG ~ 77 km
        self.assertFalse(TracerModel.alarm_check(near_far_igate, 50))
        self.assertTrue(TracerModel.alarm_check(far_digi, 50))
        self.assertFalse(TracerModel.alarm_check(far_digi, 100))
        self.assertFalse(TracerModel.alarm_check({'digis': [{'call': 'MD8XYZ', 'dist_km': None}]}, 0))
        self.assertFalse(TracerModel.alarm_check(far_digi, 'x'))


class TestLimits(unittest.TestCase):
    def test_config_limits(self):
        self.assertEqual(tracer_limits({}), (200, 30, 500))
        self.assertEqual(tracer_limits({'be_tracer_runs_max': 5, 'be_tracer_keep_days': 'x',
                                        'be_tracer_ways_max': 10 ** 9}), (10, 30, 5000))

    def test_runs_and_days(self):
        clock = Clock()
        m = model(clock, limits=(10, 2, 10))
        for i in range(15):
            m.sent(T0 + i)
        self.assertEqual(len(m.runs()), 10)
        self.assertEqual(m.runs()[-1]['ts'], T0 + 5)
        clock.now = T0 + 3 * DAY_S
        m.purge()
        self.assertEqual(m.runs(), [])
        self.assertIsNone(m.echo(rf(T0 + 14, 'MD2DIG,WIDE1*')))                 # beyond the kept time

    def test_ways_limit_drops_least_recent(self):
        clock = Clock()
        m = model(clock, limits=(100, 30, 10))
        for i in range(12):
            ts = T0 + i * 10
            m.sent(ts)
            clock.now = ts + 1
            m.echo(rf(ts, f'MD{i % 10}D{i:02d},WIDE1*'))
        self.assertEqual(len(m.ways()), 10)
        self.assertNotIn('MD0D00 | RF', [w['key'] for w in m.ways()])

    def test_days_window(self):
        clock = Clock()
        m = model(clock)
        m.sent(T0)
        clock.now = T0 + 1
        m.echo(rf(T0, 'MD2DIG,WIDE1*'))
        clock.now = T0 + 3 * DAY_S
        m.sent(clock.now)
        m.echo(rf(clock.now, 'MD4DIG,WIDE2*'))
        self.assertEqual([w['key'] for w in m.ways(days=1)], ['MD4DIG | RF'])
        self.assertEqual(len(m.ways()), 2)

    def test_copies_per_run(self):
        m = model(Clock(T0 + 2))
        m.sent(T0)
        for i in range(80):
            m.echo(is_(T0, f'MD2DIG,WIDE1*,qAR,MD{i:02d}IG'))
        self.assertEqual(len(m.runs()[0]['is']), 50)


class TestPersistence(unittest.TestCase):
    def _filled(self):
        clock = Clock(T0 + 2)
        m = model(clock)
        m.sent(T0, '1', ['WIDE1-1'])
        m.echo(rf(T0, 'MD2DIG,WIDE1*'))
        m.echo(is_(T0, 'MD2DIG,WIDE1*,qAR,MD3IG'))
        return m, clock

    def test_roundtrip(self):
        m, clock = self._filled()
        data = pickle.loads(pickle.dumps(m.snapshot()))
        m2 = model(clock)
        self.assertTrue(m2.restore(data))
        self.assertEqual([(r['id'], r['result'], len(r['rf']), len(r['is'])) for r in m2.runs()],
                         [(1, 'rf+is', 1, 1)])
        self.assertEqual(m2.ways(), m.ways())
        self.assertEqual([h['kind'] for h in m2.runs()[0]['is'][0]['route']][-3:], ['igate', 'aprs-is', 'own'])
        self.assertEqual(m2.sent(T0 + 10), 2)                                     # ids go on

    def test_empty_snapshot(self):
        m = model()
        self.assertEqual(m.snapshot(), {})
        m.sent(T0)
        self.assertEqual(m.snapshot()['version'], 1)

    def test_restore_mutated_snapshot(self):
        """ TR-2: a damaged snapshot is refused as a whole, or taken so that every reader works """
        import copy
        import random
        m, clock = self._filled()
        clock.now = T0 + 700
        m.sent(T0 + 600)
        m.echo(is_(T0 + 600, 'MD4DIG,WIDE2*,qAR,MD3IG'))
        good = m.snapshot()
        rnd = random.Random(4711)
        bad_values = (None, 'x', float('nan'), float('inf'), -1, [], {}, [1, 2], {'a': 1}, True, 10 ** 30)

        def spots(node, path=()):
            if isinstance(node, dict):
                for k, v in node.items():
                    yield path + (k,)
                    yield from spots(v, path + (k,))
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    yield path + (i,)
                    yield from spots(v, path + (i,))
        places = list(spots(good))
        crashes = []
        for n in range(600):
            data = copy.deepcopy(good)
            for _ in range(rnd.randint(1, 3)):
                where = rnd.choice(places)
                node = data
                try:
                    for k in where[:-1]:
                        node = node[k]
                    node[where[-1]] = rnd.choice(bad_values)
                except (KeyError, IndexError, TypeError):
                    continue
            m2 = model(clock)
            try:
                m2.restore(data)
                m2.runs()
                m2.ways()
                m2.ways(by='igate')
                m2.timeline()
                m2.purge(clock.now + 40 * DAY_S)
                m2.snapshot()
                m2.echo(is_(T0 + 600, 'MD2DIG,WIDE1*,qAR,MD5IG'))
            except Exception as ex:     # noqa: BLE001 - counted, the test shows them
                crashes.append((n, repr(ex)))
        self.assertEqual(crashes[:5], [])

    def test_legacy_rtt_not_finite(self):
        """ TR-1: 'nan' / 'inf' from old runtime data are skipped """
        old = {'k': [dict(rf(T0, 'MD2DIG,WIDE1*'), rtt=float('nan')),
                     dict(rf(T0, 'MD4DIG,WIDE2*'), rtt=float('inf')),
                     dict(rf(T0, 'MD6DIG,WIDE2*'), rtt=2.0)]}
        m = model(Clock(T0 + 100))
        self.assertEqual(m.import_legacy(old), 1)
        self.assertEqual(m.ways()[0]['key'], 'MD6DIG | RF')
        self.assertIsNone(m.echo(rf(T0, 'MD2DIG,WIDE1*'), rx_ts=float('nan')))

    def test_restore_garbage(self):
        m = model()
        for bad in (None, {}, {'version': 2}, {'version': 1, 'runs': [{'ts': 'x'}]}, {'version': 1, 'runs': 5}):
            self.assertFalse(m.restore(bad), bad)
        self.assertEqual(m.runs(), [])

    def test_getters_are_copies(self):
        m, _clock = self._filled()
        run = m.runs()[0]
        run['rf'][0]['digis'].clear()
        run['rf'][0]['route'].clear()
        run['rf'].clear()
        m.ways()[0]['digis'].append('X')
        run = m.runs()[0]
        self.assertEqual((len(run['rf']), len(run['rf'][0]['digis']), len(run['rf'][0]['route'])), (1, 1, 3))
        self.assertNotIn('X', m.ways()[0]['digis'])

    def test_import_legacy(self):
        """ decision T4: old traces {str(path): deque[pack]} with 'rtt' -> runs, unreadable ones dropped """
        clock = Clock(T0 + 100)
        old = {
            str(['MD2DIG', 'WIDE1*']): deque([dict(rf(T0, 'MD2DIG,WIDE1*'), rtt=1.5),
                                              dict(rf(T0 + 60, 'MD2DIG,WIDE1*'), rtt=2.0)], maxlen=100),
            str(['MD2DIG', 'WIDE1*', 'qAR', 'MD3IG']): deque([dict(is_(T0, 'MD2DIG,WIDE1*,qAR,MD3IG'), rtt=3.0)]),
            'x': deque([{'comment': 'kaputt', 'rtt': 1}, 'kein dict', {'comment': beacon(T0), 'rtt': 'x'}]),
        }
        m = model(clock)
        self.assertEqual(m.import_legacy(old), 3)
        runs = m.runs()
        self.assertEqual([(r['ts'], r['sent'], r['result']) for r in runs],
                         [(T0 + 60, False, 'rf'), (T0, False, 'rf+is')])
        self.assertEqual(runs[1]['is'][0]['rtt'], 3.0)
        self.assertEqual(m.import_legacy(None), 0)


class TestTracerCore(unittest.TestCase):
    """ APRSTracer with the model: RX unchanged in its result, sending untouched """

    def setUp(self):
        self.store = CfgStore()
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.handler = FakeHandler(stat_calls={0: ['MD1TRC']})
        self.main, _ = make_aprs_main(self.handler)
        self.tracer = self.main._aprs_tracer
        self.tracer._ais_cfg['be_tracer_station'] = 'MD1TRC'
        self.tracer._ais_cfg['ais_lat'], self.tracer._ais_cfg['ais_lon'] = 50.0, 8.0
        self.calls = []
        db = self.handler.user_db
        db.get_entry = lambda call_str='', add_new=True: self.calls.append((call_str, add_new))

    def _rx(self, path, ts, src='MD1TRC'):
        pack = rf(ts, path)
        pack['from'] = src
        return self.tracer.tracer_msg_rx(pack)

    def test_echo_of_older_beacon_and_userdb_read_only(self):
        import time
        now = time.time()
        self.tracer.model.sent(now - 400)
        self.tracer.model.sent(now - 100)
        self.assertTrue(self._rx('MD2DIG,WIDE1*', now - 400))                  # F1: not only the last one
        self.assertTrue(self._rx('MD4DIG,WIDE2*', now - 100))
        self.assertFalse(self._rx('MD4DIG,WIDE2*', now - 100, src='MD5OTH'))     # someone else
        self.assertFalse(self._rx('WIDE1-1', now - 100))                       # our frame, not repeated
        self.assertEqual([r['result'] for r in self.main.tracer_model().runs()], ['rf', 'rf'])
        self.assertTrue(self.calls)
        self.assertTrue(all(add_new is False for _c, add_new in self.calls))  # F3
        self.assertEqual(len(self.main.tracer_traces_get()), 2)                 # old table still filled

    def test_alarm_only_for_rf_digi(self):
        import time
        now = time.time()
        self.tracer._ais_cfg['be_tracer_alarm_active'] = True
        self.tracer._ais_cfg['be_tracer_alarm_range'] = 50
        self.main.node_info = lambda call: STATIONS.get(call)
        self.tracer.model.sent(now - 10)
        is_pack = is_(now - 10, 'MD2DIG,WIDE1*,qAR,MD3IG')                   # far IGate, near digi
        self.assertTrue(self.tracer.tracer_msg_rx(is_pack))
        self.assertEqual(self.handler.api.alarms, [])
        self.assertTrue(self._rx('MD2DIG,WIDE1,MD4DIG,WIDE2*', now - 10))       # far RF digi
        self.assertEqual(self.handler.api.alarms, [('tracer', True)])
        hist = list(self.main.get_be_tracer_alarm_hist().values())
        self.assertEqual(len(hist), 1)

    def test_send_unchanged_and_noted(self):
        sent = []
        self.main.send_APRS_as_UI = lambda pack: sent.append(dict(pack)) or True
        self.tracer.tracer_sendit()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]['from'], 'MD1TRC')
        self.assertIn('PoPT-Tracer #', sent[0]['comment'])
        self.assertEqual(sent[0]['path'], ['WIDE1-1'])
        runs = self.main.tracer_model().runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]['ts'], tracer_stamp(sent[0]['comment']))

    def test_runtime_save_and_restart(self):
        import time
        now = time.time()
        self.tracer.model.sent(now - 5)
        self._rx('MD2DIG,WIDE1*', now - 5)
        self.tracer.save_runtime()
        main2, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD1TRC']}))
        self.assertEqual(len(main2.tracer_model().runs()), 1)

    def test_rx_through_frame_path(self):
        """ the whole RX path: AX.25 frame -> APRSmain -> tracer """
        import time
        now = time.time()
        self.tracer.model.sent(now - 3)
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1TRC', 'APZPOP', ['MD2DIG*', 'WIDE1*'], beacon(now - 3)))
        runs = self.main.tracer_model().runs()
        self.assertEqual(runs[0]['result'], 'rf')
        self.assertEqual(runs[0]['rf'][0]['last_digi'], 'MD2DIG')

    def test_delete(self):
        import time
        self.tracer.model.sent(time.time())
        self.tracer.tracer_traces_delete()
        self.assertEqual(self.main.tracer_model().runs(), [])


if __name__ == '__main__':
    unittest.main()
