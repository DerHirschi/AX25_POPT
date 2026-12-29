"""S2 facade of the routing (GUI-294 Q10, GUI-177, NETROM-121): routing.status, routing.health and the routing
window's snapshot, ports, actions and admin setters - all local only."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from ui_port_area_check import AreaContract
from test_ui_port_s2_facade import fake_core

SNAP = dict(parts={'status', 'peers', 'circuits'}, status=dict(enabled=True, nodes=3, node_call='MD1XYZ'),
            peers=[dict(call='MD2ABC', port=1, quality=(150, 140), up=True)], circuits=[], other='not shown')


class FakeEngine:
    def __init__(self, snap, enabled=True):
        self.snap, self.wanted, self.enabled = snap, [], enabled
        self.admin = FakeAdmin()
        self.posted, self.traces, self.pings = [], [], []
        self.trace = [(n, 100.0 + n, 'RX', 'MD2ABC', 1, bytes([n % 256, 0xff])) for n in range(1, 8)]
        self.history = SimpleNamespace(path=os.path.join(tempfile.gettempdir(), 'popt_no_such_history'))

    def get_trace(self, after_seq=0):
        return [item for item in self.trace if item[0] > after_seq]

    def post(self, *event):
        self.posted.append(event)

    def route_trace(self, dest, requester='GUI', via=''):
        self.traces.append((dest, requester, via))
        return 7, ''

    def ip_ping(self, target, requester=''):
        self.pings.append((target, requester))
        return 3

    def l4_connect(self, own_call, dest):
        return SimpleNamespace(ch_index=4), f'connected to {dest}'

    def want_snapshot(self, *parts):
        self.wanted.append(parts)

    def latest_snapshot(self):
        return self.snap


class FakeAdmin:
    def __init__(self):
        self.calls = []

    def station_calls(self):
        return ['MD1XYZ', 'MD1XYZ-2']

    def l4_own_calls(self):
        """PRIO 165: the own calls of an L4 connect (here the stations)"""
        return {'calls': self.station_calls(), 'node': 'MD1XYZ', 'sysop': ''}

    def port_choices(self):
        return {1: ('KISS 1', 'KISS'), 3: ('AXIP', 'AXIP')}

    def __getattr__(self, name):
        def fnc(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return dict(kwargs) if name.endswith('_set') else True
        return fnc


class TestRoutingUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.routing.routing_ui_port'
    AREA = 'routing'
    SAMPLE_ARGS = {'parts': ['status', 'peers'], 'days': 1, 'call': 'MD2ABC'}

    def make_core(self):
        core = fake_core()
        core.get_routing_engine = lambda: FakeEngine(SNAP)
        return core


class TestRoutingStatus(unittest.TestCase):

    def _ask(self, engine):
        from core.routing import routing_ui_port
        return routing_ui_port._routing_status(SimpleNamespace(get_routing_engine=lambda: engine))

    def test_plain_copy_of_the_parts(self):
        engine = FakeEngine(SNAP)
        got = self._ask(engine)
        self.assertEqual(engine.wanted, [('status', 'peers', 'circuits', 'ip', 'traffic')])
        self.assertEqual(got['parts'], ['circuits', 'peers', 'status'])
        self.assertEqual(got['peers'][0]['quality'], [150, 140])
        self.assertNotIn('other', got)

    def test_none_without_engine_or_parts(self):
        self.assertIsNone(self._ask(None))
        self.assertIsNone(self._ask(FakeEngine(None)))
        self.assertIsNone(self._ask(FakeEngine(dict(parts={'status'}, status={}))))

    def test_registered_local_only(self):
        from core.ui_port import areas
        self.assertIn('core.routing.routing_ui_port', areas.AREA_MODULES)

    def _cold(self):
        """ P176: an engine whose worker did not publish the parts yet, but can build them """
        import threading
        engine = FakeEngine(None)
        engine.built = []
        engine.db = SimpleNamespace(lock=threading.RLock())
        engine.build_snapshot = lambda parts: engine.built.append(tuple(parts)) or dict(SNAP)
        return engine

    def test_first_ask_answers_before_the_worker_published(self):
        engine = self._cold()
        got = self._ask(engine)
        self.assertEqual(engine.built, [('status', 'peers', 'circuits', 'ip', 'traffic')])
        self.assertEqual(got['peers'][0]['quality'], [150, 140], 'the same answer as from the published snapshot')
        warm = FakeEngine(SNAP)
        self.assertEqual(got, self._ask(warm))

    def test_first_ask_never_waits_for_a_busy_worker(self):
        import threading
        import time
        from core.routing import routing_ui_port
        engine = self._cold()
        held, release = threading.Event(), threading.Event()

        def worker():
            with engine.db.lock:
                held.set()
                release.wait(5)
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        held.wait(5)
        try:
            start = time.monotonic()
            self.assertIsNone(self._ask(engine), 'counter-check: the lock busy - None as before')
            self.assertLess(time.monotonic() - start, routing_ui_port.STATUS_LOCK_WAIT_S + 0.5)
            self.assertEqual(engine.built, [])
        finally:
            release.set()
            thread.join(5)

    def test_first_ask_build_error_is_none(self):
        engine = self._cold()
        engine.build_snapshot = lambda parts: 1 / 0
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertIsNone(self._ask(engine))
        self.assertTrue(engine.db.lock.acquire(blocking=False), 'the lock is free again')
        engine.db.lock.release()


class TestRoutingHealth(unittest.TestCase):

    def _ask(self, engine):
        from core.routing import routing_ui_port
        return routing_ui_port._routing_health(SimpleNamespace(get_routing_engine=lambda: engine))

    def test_off_without_engine_or_disabled(self):
        off = {'enabled': False, 'level': 'off', 'links_up': None, 'links_total': None, 'problem': None}
        self.assertEqual(self._ask(None), dict(off, present=False))
        self.assertEqual(self._ask(FakeEngine(SNAP, enabled=False)), dict(off, present=True))

    def test_ok_without_published_status(self):
        engine = FakeEngine(None)
        got = self._ask(engine)
        self.assertEqual(engine.wanted, [('status',)])
        self.assertEqual((got['enabled'], got['level'], got['links_up'], got['problem']), (True, 'ok', None, None))

    def test_counts_and_problem(self):
        snap = dict(parts={'status'}, status=dict(links_up=1, links_total=3, problem='neighbour_lost'))
        self.assertEqual(self._ask(FakeEngine(snap)), {'enabled': True, 'level': 'warn', 'links_up': 1,
                                                       'links_total': 3, 'problem': 'neighbour_lost', 'present': True})
        snap = dict(parts={'status'}, status=dict(links_up=True, links_total='3', problem=''))
        got = self._ask(FakeEngine(snap))
        self.assertEqual((got['level'], got['links_up'], got['links_total']), ('ok', None, None))

    def test_same_as_the_local_icon(self):
        from gui.guiMain import service_states
        for snap in (None, SNAP, dict(parts={'status'}, status=dict(links_up=0, links_total=2, problem='no_links_up'))):
            engine = FakeEngine(snap)
            local = service_states.router_health(SimpleNamespace(get_routing_engine=lambda: engine))
            got = self._ask(engine)
            self.assertEqual({k: got[k] for k in local}, local)


def _core(engine):
    return SimpleNamespace(get_routing_engine=lambda: engine)


class TestWindowQueries(unittest.TestCase):

    def setUp(self):
        from core.routing import routing_ui_port
        self.m = routing_ui_port

    def test_snapshot_only_known_parts_and_plain(self):
        engine = FakeEngine(dict(SNAP, time=1.5))
        got = self.m._routing_snapshot(_core(engine), parts=['status', 'peers'])
        self.assertEqual(engine.wanted, [('status', 'peers')])
        self.assertEqual(got['parts'], ['peers', 'status'])            # only the asked parts (M1)
        self.assertEqual(got['time'], 1.5)
        with self.assertRaises(ValueError):
            self.m._routing_snapshot(_core(engine), parts=['status', 'secret'])
        self.assertIsNone(self.m._routing_snapshot(_core(engine), parts=['ip']))       # not published yet
        self.assertIsNone(self.m._routing_snapshot(_core(None), parts=['status']))

    def test_ports_and_stations(self):
        engine = FakeEngine(SNAP)
        self.assertEqual(self.m._routing_ports(_core(engine)), {1: ['KISS 1', 'KISS'], 3: ['AXIP', 'AXIP']})
        self.assertEqual(self.m._routing_stations(_core(engine)), ['MD1XYZ', 'MD1XYZ-2'])
        self.assertEqual(self.m._routing_ports(_core(None)), {})
        self.assertEqual(self.m._routing_stations(_core(None)), [])


class TestWindowCommands(unittest.TestCase):

    def setUp(self):
        from core.routing import routing_ui_port
        self.m = routing_ui_port
        self.engine = FakeEngine(SNAP)
        self.core = _core(self.engine)
        for pace in (self.m.TRACE_PACE, self.m.PING_PACE):
            patcher = mock.patch.object(pace, '_times', [])
            patcher.start()
            self.addCleanup(patcher.stop)
            patcher = mock.patch.object(pace, '_last', {})
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_roles_and_slow(self):
        from core.ui_port import COMMANDS
        admin = {'routing.axip_unlock', 'routing.check_set', 'routing.flap_damp_set', 'routing.debug_set',
                 'routing.check_block', 'routing.link_set', 'routing.link_put', 'routing.link_delete',
                 'routing.peer_l4para', 'routing.config_apply',
                 'routing.debug_bundle', 'routing.audit_set',
                 'routing.disconnect', 'routing.circuit_disc'}     # node links / L4 circuits: admin (R72 F3)
        mine = {n: c for n, c in COMMANDS.items() if n.startswith('routing.')}
        self.assertTrue(admin <= set(mine))
        for name, cmd in mine.items():
            self.assertEqual(cmd.role, 'admin' if name in admin else 'operator', name)
            self.assertTrue(cmd.local_only, name)
        quick = {'routing.axip_unlock', 'routing.disconnect', 'routing.circuit_disc'}
        for name in admin - quick | {'routing.trace', 'routing.ip_ping', 'routing.l4_connect'}:
            self.assertTrue(mine[name].slow, name)

    def test_simple_actions_post_to_the_worker(self):
        self.m._measure(self.core, call='md2abc', port_id=1)
        self.m._disconnect(self.core, call='MD2ABC-0', port_id=1)
        self.m._circuit_disc(self.core, circuit=5)
        self.m._axip_unlock(self.core, call='MD2ABC', port_id=None)
        self.assertEqual(self.engine.posted, [('gui', 'measure', 'MD2ABC', 1), ('gui', 'disconnect', 'MD2ABC', 1),
                                              ('gui', 'l4_disc', 5, 0), ('gui', 'axip_unlock', 'MD2ABC', None)])
        for bad in (dict(call='ÄÖÜ', port_id=1), dict(call='MD2ABC', port_id=300), dict(call='', port_id=1)):
            with self.assertRaises(ValueError):
                self.m._measure(self.core, **bad)
        with self.assertRaises(ValueError):
            self.m._circuit_disc(self.core, circuit=-1)

    def test_trace_is_paced(self):
        from core.ui_port.jobs import JobFailed
        self.assertEqual(self.m._trace(self.core, dest='MD2ABC', via='MD3DEF'), [7, ''])
        with self.assertRaises(JobFailed):              # same destination again at once
            self.m._trace(self.core, dest='MD2ABC', via='')
        for n in range(9):
            self.m._trace(self.core, dest=f'MD{n}XYZ', via='')
        with self.assertRaises(JobFailed):              # at most 10 a minute
            self.m._trace(self.core, dest='MD9ABC', via='')
        self.assertEqual(len(self.engine.traces), 10)

    def test_pace_frees_after_the_gap(self):
        pace = self.m._Pace(gap=10.0, burst=2, window=60.0)
        self.assertTrue(pace.take('a', now=100.0))
        self.assertFalse(pace.take('a', now=105.0))
        self.assertTrue(pace.take('a', now=111.0))
        self.assertFalse(pace.take('b', now=112.0))     # burst full
        self.assertTrue(pace.take('b', now=161.0))

    def test_ping_checks_the_address_and_is_paced(self):
        from core.ui_port.jobs import JobFailed
        self.assertEqual(self.m._ip_ping(self.core, target='192.0.2.1'), 3)
        with self.assertRaises(JobFailed):
            self.m._ip_ping(self.core, target='192.0.2.1')
        with self.assertRaises(ValueError):
            self.m._ip_ping(self.core, target='no address')

    def test_l4_connect_only_from_an_own_call(self):
        self.assertEqual(self.m._l4_connect(self.core, client=None, own_call='md1xyz-2', dest='MD2NOD'),
                         [4, 'connected to MD2NOD'])
        with self.assertRaises(ValueError):
            self.m._l4_connect(self.core, client=None, own_call='MD5OTH', dest='MD2NOD')
        with self.assertRaises(ValueError):
            self.m._l4_connect(self.core, client=None, own_call='MD1XYZ', dest='a b')

    def test_setters_check_the_range(self):
        got = self.m._check_set(self.core, values={'fail_count': 4, 'passive': False, 'links': ['md2abc']})
        self.assertEqual(got, {'fail_count': 4, 'passive': False, 'links': ['MD2ABC']})
        for bad in ({'fail_count': 1}, {'fail_count': 11}, {'fail_count': True}, {'passive': 1},
                    {'unknown': 1}, {'links': ['bad call!']}):
            with self.assertRaises(ValueError, msg=bad):
                self.m._check_set(self.core, values=bad)
        with self.assertRaises(ValueError):
            self.m._flap_damp_set(self.core, values={'factor': 99})
        with self.assertRaises(ValueError):
            self.m._debug_set(self.core, values={'categories': ['l3', 'nope']})
        with self.assertRaises(ValueError):
            self.m._debug_set(self.core, values={'frame_calls': ['MD1*']})
        self.assertEqual(self.m._debug_set(self.core, values={'log_mb': 10, 'categories': ['l3']}),
                         {'log_mb': 10, 'categories': ['l3']})
        with self.assertRaises(ValueError):
            self.m._peer_l4para(self.core, call='MD2ABC', port_id=1, quality=300, constatus=None)
        with self.assertRaises(ValueError):
            self.m._link_set(self.core, call='MD2ABC', port_id=1, values={'enabled': 'yes'})
        with self.assertRaises(ValueError):
            self.m._check_block(self.core, dest='MD2ABC', nbr='MD2ABC', blocked=True)

    def test_link_put_checks_calls_and_keys(self):
        link = dict(call='md2abc', port_id=1, typ='N', digis=['MD3DEF'], info='x')
        self.assertTrue(self.m._link_put(self.core, link=link, orig=['MD2ABC', 1]))
        name, args, _kw = self.engine.admin.calls[-1]
        self.assertEqual((name, args[0]['call'], args[1]), ('link_put', 'MD2ABC', ('MD2ABC', 1)))
        for bad in (dict(link, password='x'), dict(link, digis=['bad call!']), dict(link, port_id='1'),
                    dict(link, info='x' * 201)):
            with self.assertRaises(ValueError, msg=bad):
                self.m._link_put(self.core, link=bad, orig=None)

    def test_admin_error_reaches_the_sysop(self):
        from core.routing.admin import AdminError
        from core.ui_port.jobs import JobFailed
        self.engine.admin = mock.Mock(link_put=mock.Mock(side_effect=AdminError('Invalid Port!')))
        with self.assertRaisesRegex(JobFailed, 'Invalid Port'):
            self.m._link_put(self.core, link=dict(call='MD2ABC', port_id=1), orig=None)

    def test_config_apply_names_the_problems(self):
        from core.routing.admin import AdminValidationError
        from core.routing.config_check import Problem
        problem = Problem('ERROR', 'link MD2ABC/1', 'rt_chk_x', dict(n=1))
        self.engine.admin = mock.Mock(apply_config_checked=mock.Mock(side_effect=AdminValidationError([problem])))
        got = self.m._config_apply(self.core, draft={}, base=None)
        self.assertEqual(got, {'ok': False, 'problems': [dict(level='ERROR', where='link MD2ABC/1',
                                                                key='rt_chk_x', args={'n': 1})]})
        self.engine.admin = mock.Mock(apply_config_checked=mock.Mock(
            return_value=dict(cfg={'links': [('a', 1)]}, warnings=[problem], overwritten=[])))
        got = self.m._config_apply(self.core, draft={}, base={})
        self.assertEqual((got['ok'], got['cfg'], got['warnings'][0]['where']), (True, {'links': [['a', 1]]},
                                                                                  'link MD2ABC/1'))


class TestStage2(unittest.TestCase):
    """ NETROM-121 stage 2: frame stream, statistics history in parts, debug log, route audit """

    def setUp(self):
        from core.routing import routing_ui_port
        self.m = routing_ui_port
        self.engine = FakeEngine(SNAP)
        self.core = _core(self.engine)

    def test_frames_stream(self):
        got = self.m._routing_frames(self.core, since=0)
        self.assertEqual((got['seq'], got['more'], got['dropped']), (7, False, False))
        self.assertEqual(got['entries'][0], dict(seq=1, time=101.0, dir='RX', call='MD2ABC', port=1, raw='01ff'))
        self.assertEqual(self.m._routing_frames(self.core, since=7)['entries'], [])
        self.engine.trace = self.engine.trace[4:]           # 1..4 left the ring
        self.assertTrue(self.m._routing_frames(self.core, since=2)['dropped'])
        with mock.patch.object(self.m, 'FRAMES_MAX', 2):
            got = self.m._routing_frames(self.core, since=0)
        self.assertEqual((len(got['entries']), got['more'], got['seq']), (2, True, 6))
        self.assertEqual(self.m._routing_frames(_core(None), since=3), dict(seq=3, entries=[], dropped=False,
                                                                           more=False))

    def test_history_in_parts(self):
        from core.ui_port.jobs import JobFailed
        hours = [dict(t=1000.0 + n, hour=f'h{n}', links={'MD2ABC': dict(q=n)}) for n in range(40)]
        events = [dict(t=2000.0 + n, kind='x', text='e' * 50) for n in range(10)]
        result = dict(hours=hours, events=events, bad_lines=2, since=1.0, until=3.0)
        fresh = dict(self.m._HISTORY, key=None, parts=None, time=0.0)
        with mock.patch('core.routing.history.load_history', return_value=result) as load, \
                mock.patch.object(self.m, 'HISTORY_PART_BYTES', 900), mock.patch.object(self.m, '_HISTORY', fresh):
            first = self.m._routing_history(self.core, days=7, part=0)
            parts = [first] + [self.m._routing_history(self.core, days=7, part=n) for n in range(1, first['parts'])]
        self.assertEqual(load.call_count, 1)                # the further parts come from the first read
        self.assertGreater(first['parts'], 2)
        self.assertEqual(sum((p['hours'] for p in parts), []), hours)
        self.assertEqual(sum((p['events'] for p in parts), []), events)
        self.assertEqual({p['bad_lines'] for p in parts}, {2})
        with self.assertRaises(ValueError):
            self.m._routing_history(self.core, days=5, part=0)
        with mock.patch.object(self.m, '_HISTORY', dict(self.m._HISTORY, key=None)):
            with self.assertRaises(JobFailed):              # no first read: never a part out of nothing
                self.m._routing_history(self.core, days=7, part=1)

    def test_debug_status_mark_bundle(self):
        from core.ui_port.jobs import JobFailed
        st = self.m._debug_status(self.core)
        self.assertIn('log_mb', st)
        with mock.patch('core.routing.debug_log.LOG.mark', return_value='===== MARK GUI: x =====') as mark:
            self.assertEqual(self.m._debug_mark(self.core, text='x', by='GUI'), '===== MARK GUI: x =====')
        mark.assert_called_once_with('x', by='GUI')
        with self.assertRaises(ValueError):
            self.m._debug_mark(self.core, text='x', by='bad call!')
        with mock.patch('core.routing.debug_bundle.create_bundle', return_value='/tmp/b.zip') as bundle:
            self.assertEqual(self.m._debug_bundle(self.core, note='n', anonymize=None), '/tmp/b.zip')
        bundle.assert_called_once_with(self.engine, note='n', anonymize=None)
        with mock.patch('core.routing.debug_bundle.create_bundle', side_effect=OSError(28, 'No space left')):
            with self.assertRaisesRegex(JobFailed, 'No space left'):
                self.m._debug_bundle(self.core, note='', anonymize=True)
        with self.assertRaises(ValueError):
            self.m._debug_bundle(self.core, note='x' * 101, anonymize=True)

    def test_audit_set_stores_and_tells_the_engine(self):
        audit_engine = mock.Mock()
        core = SimpleNamespace(get_routing_engine=lambda: self.engine,
                               get_statistics=lambda: SimpleNamespace(route_audit=audit_engine))
        self.engine.admin = mock.Mock(audit_set=mock.Mock(return_value=dict(n1_changes=8, hidden={'a': [1, 's']})))
        self.assertEqual(self.m._audit_set(core, values={'n1_changes': 8}), {'n1_changes': 8})
        self.engine.admin.audit_set.assert_called_once_with({'n1_changes': 8})
        audit_engine.configure.assert_called_once_with({'n1_changes': 8, 'hidden': {'a': [1, 's']}})
        for bad in ({'n1_changes': 1}, {'n5_diff_pct': 101}, {'hidden': {}}, {'n1_changes': '8'}):
            with self.assertRaises(ValueError, msg=bad):
                self.m._audit_set(core, values=bad)

    def test_admin_audit_set_keeps_hidden_and_saves(self):
        from core.routing.admin import RoutingAdmin
        from cfg.route_audit_cfg import CFG_KEY
        cfg = mock.Mock()
        cfg.get_CFG_by_key.return_value = {'hidden': {'id1': [2, 'sig']}, 'n1_changes': 3}
        admin = RoutingAdmin.__new__(RoutingAdmin)
        admin.e, admin._lock = SimpleNamespace(), __import__('threading').RLock()
        with mock.patch.object(RoutingAdmin, '_cfg', return_value=cfg):
            stored = admin.audit_set({'n1_changes': 8})
        self.assertEqual((stored['n1_changes'], stored['hidden']), (8, {'id1': [2, 'sig']}))
        cfg.set_CFG_by_key.assert_called_once()
        self.assertEqual(cfg.set_CFG_by_key.call_args[0][0], CFG_KEY)
        cfg.save_MAIN_CFG_to_file.assert_called_once_with()


class TestAuditSetWithoutRouting(unittest.TestCase):
    """ R58 B1: the route audit window stores its thresholds over routing.audit_set also without NET/ROM routing """

    def test_stored_and_applied_without_engine(self):
        from types import SimpleNamespace
        from core.routing import routing_ui_port as m
        stored = {'route_audit_cfg': {'hidden': {'s1': [9e9, 'sig']}}}
        cfg = SimpleNamespace(get_CFG_by_key=lambda key: stored[key],
                              set_CFG_by_key=lambda key, value: stored.__setitem__(key, value),
                              save_MAIN_CFG_to_file=lambda: stored.__setitem__('saved', True))
        applied = []
        hub = SimpleNamespace(route_audit=SimpleNamespace(configure=applied.append))
        core = SimpleNamespace(get_routing_engine=lambda: None, get_statistics=lambda: hub)
        with mock.patch('cfg.popt_config.POPT_CFG', cfg):
            got = m._audit_set(core, values={'window_days': 10})
            with self.assertRaises(ValueError):
                m._audit_set(core, values={'window_days': 9999})
        self.assertEqual(got['window_days'], 10)
        self.assertNotIn('hidden', got)
        self.assertIn('s1', stored['route_audit_cfg']['hidden'])     # the hidden suggestions kept
        self.assertTrue(stored['saved'])
        self.assertEqual(applied[0]['window_days'], 10)


class TestAddressesBelowAdmin(unittest.TestCase):
    """ SECURITY>KOORDINATION-269: M1 no AXIP address for the operator, S1/S2 strict link values """

    def setUp(self):
        from core.routing import routing_ui_port
        from core.routing.routing_db import Peer
        self.m = routing_ui_port
        peer = Peer({'call': 'MD2ABC', 'port_id': 3, 'axip_ip': '192.0.2.44', 'axip_port': 10093,
                     'info': 'via host.example.org'}).snapshot()
        peer['last_error'] = 'connect to 192.0.2.44:10093 refused'
        self.snap = dict(parts={'status', 'peers', 'ip'}, status=dict(enabled=True), peers=[peer],
                         ip={'gw': '192.0.2.77'}, time=5.0)
        self.core = _core(FakeEngine(self.snap))

    def test_operator_rows_without_address(self):
        from core.ui_port import leaks
        for got in (self.m._routing_snapshot(self.core, parts=['status', 'peers']), self.m._routing_status(self.core)):
            row = got['peers'][0]
            self.assertNotIn('axip', row)
            self.assertTrue(row['tunnel'])
            self.assertNotIn('192.0.2.44', repr(got))
            self.assertEqual(row['info'], 'via …')
            self.assertEqual(leaks.find_secrets(got['peers']), [])
        self.assertEqual(self.snap['peers'][0]['axip'], ('192.0.2.44', 10093))       # the published one untouched

    def test_snapshot_only_the_asked_parts(self):
        got = self.m._routing_snapshot(self.core, parts=['status'])
        self.assertEqual(set(got), {'status', 'parts', 'time'})
        self.assertEqual(got['parts'], ['status'])

    def test_admin_query_has_the_address(self):
        from core.ui_port import QUERIES
        self.assertEqual(QUERIES['routing.link_addresses'].role, 'admin')
        got = self.m._link_addresses(self.core)
        self.assertEqual(got['MD2ABC|3'], dict(host='192.0.2.44', port=10093, info='via host.example.org',
                                              last_error='connect to 192.0.2.44:10093 refused'))
        self.assertEqual(self.m._link_addresses(_core(None)), {})

    def test_link_put_host_and_types(self):
        link = dict(call='MD2ABC', port_id=3)
        for host in ('', '192.0.2.1', '2001:db8::1', 'node.example.org', 'node-1'):
            self.assertTrue(self.m._link_put(self.core, link=dict(link, axip_ip=host, axip_port=10093), orig=None))
        for bad in ({'axip_ip': '192.0.2.1\r\nX'}, {'axip_ip': 'a' * 300}, {'axip_ip': 'with blank'},
                    {'axip_ip': '\x1b[2J'}, {'axip_ip': '-bad.example'}, {'axip_ip': 5}, {'axip_port': 'x'},
                    {'axip_port': 70000}, {'axip_port': True}, {'alias': ['x']}, {'alias': 'TOOLONG1'},
                    {'hidden': 'yes'}, {'enabled': 'no'}, {'enabled': 1}, {'typ': 5}, {'typ': 'X'}):
            with self.assertRaises(ValueError, msg=bad):
                self.m._link_put(self.core, link=dict(link, **bad), orig=None)
        self.assertTrue(self.m._link_put(self.core, link=dict(link, alias='#BBS-1', enabled=False, typ='N+'),
                                         orig=None))


if __name__ == '__main__':
    unittest.main()
