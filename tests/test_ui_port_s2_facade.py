"""
S2 Auftrag 1 (R53, Fern-GUI): core/ui_port facade - plain data, snapshot and job queries, the command table with
dispatch(origin, role, ...), LocalClient. Fake core, no Tk. Calls are free inventions (MD<n>xxx).
"""
import threading
import time
import unittest
from types import MappingProxyType, SimpleNamespace
from unittest import mock

from core.ui_port import commands, queries
from core.ui_port.client import LocalClient, NetSession, UiClient
from core.ui_port.clients import registry
from core.ui_port.commands import COMMANDS, CommandRefused, check, command, dispatch
from core.ui_port.events import KINDS, UiEvents
from core.ui_port.jobs import JobRunner
from core.ui_port import wire
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import freeze, plain, thaw
from core.ui_port.queries import QUERIES, QueryRefused, QueryTimeout, Snapshots, run_query
from tests.log_assert import assert_no_logs


class Conn:
    def __init__(self, ch, to_call='MD2ABC', port_id=1):
        self.ch_index = ch
        self.my_call_str = 'MD1XYZ'
        self.to_call_str = to_call
        self.port_id = port_id
        self.is_link = False
        self.digi_call = ''
        self.cli_type = 'PoPT'
        self.noty_bell = False
        self.is_RNR = False
        self.parm_PacLen = 128
        self.parm_MaxFrame = 3

    def set_RNR(self):
        self.is_RNR = True

    def unset_RNR(self):
        self.is_RNR = False

    def is_incoming_connection(self):
        return True


def fake_core(conns=None):
    events = UiEvents()
    core = SimpleNamespace(ui_events=events, ui_jobs=JobRunner(events), ui_tasker_thread=None)
    core.conns = dict(conns or {})
    core.get_all_connections = lambda: dict(core.conns)
    core.port_manager = SimpleNamespace(ax25_ports={1: SimpleNamespace(portname='AXIP', port_typ='AXIP',
                                                                       device_is_running=True), 2: None})
    core.api = mock.Mock()
    core.ui_snapshots = Snapshots(core, events)
    return core


def cid(core, origin='local', role='admin'):
    """ a client id issued by the core; 'nobody' for an origin or role it would not issue """
    try:
        return registry(core).register(origin, role).id
    except ValueError:
        return 'nobody'


def rq(core, role, name, args=None, origin='local'):
    return run_query(core, origin, role, name, args, client=cid(core, origin, role))


TASKER_ROUNDS_MAX = 200    # tasker_round(): passes until idle; measured need see _owned_work (KOORDINATION>CORE-252)


def _owned_work(core) -> dict:
    """ what one more pass of ui_task would still do in this thread: events of the subscribers it owns, dirty
    snapshots, fast jobs (local and net lane). Slow jobs run in their worker threads and are not waited for """
    me = threading.current_thread()
    ev = getattr(core, 'ui_events', None)
    jobs = getattr(core, 'ui_jobs', None)
    snaps = getattr(core, 'ui_snapshots', None)
    return {
        'events': sum(len(sub._q) + bool(sub._resync) for sub in getattr(ev, '_subs', ())
                      if sub.owner is me),
        'snapshots': len(getattr(snaps, '_dirty', ()) or ()),
        'fast_jobs': len(getattr(jobs, '_fast', ()) or ()) + len(getattr(jobs, '_fast_net', ()) or ()),
    }


def tasker_round(core, max_rounds: int = TASKER_ROUNDS_MAX) -> int:
    """ what PoPTCore.ui_task does, in this (the tasker's) thread - repeated until nothing it owns is left.
    One ui_task pass stops each part after its budget (DRAIN_BUDGET_S, REFRESH_BUDGET_S, FAST_BUDGET_S; at least
    one item each), so on a slow host one pass may leave work for the next: a test that wants "the core has
    answered" must not depend on the host's speed (DEV-PRP, PRP-136 work: five PRP modules red with budget 0).
    Returns the number of passes; more than max_rounds is a test error (work that never ends), with what is left """
    core.ui_tasker_thread = threading.current_thread()
    for n in range(1, max_rounds + 1):
        core.ui_events.drain_owned()
        core.ui_snapshots.refresh()
        core.ui_jobs.run_fast()
        left = _owned_work(core)
        if not any(left.values()):
            return n
    raise AssertionError(f"tasker_round: still work after {max_rounds} passes {left} - a job or event that "
                         f"makes new work in every pass?")


class Rec:
    def __init__(self):
        self.got = []

    def __call__(self, kind, fields):
        self.got.append((kind, dict(fields)))


def in_thread(fnc, name='other'):
    box = {}

    def run():
        try:
            box['value'] = fnc()
        except BaseException as ex:
            box['error'] = ex
    th = threading.Thread(target=run, name=name)
    th.start()
    return th, box


class TestPlain(unittest.TestCase):
    def test_copies_plain_data(self):
        src = {'a': [1, 2.5, 'x', None, True], 3: {'b': (1, 2)}}
        out = plain(src)
        self.assertEqual(out, {'a': [1, 2.5, 'x', None, True], 3: {'b': [1, 2]}})
        out['a'].append(9)
        self.assertEqual(len(src['a']), 5)

    def test_refuses_live_objects(self):
        for bad in (Conn(1), {'c': Conn(1)}, [object()], b'raw', {(1, 2): 1}, {True: 1}, {1, 2}):
            with self.subTest(bad=type(bad).__name__), self.assertRaises(TypeError):
                plain(bad)

    def test_freeze_is_read_only_and_thaw_gives_it_back(self):
        frozen = freeze(plain({'a': [1, {'b': 2}]}))
        self.assertIsInstance(frozen, MappingProxyType)
        with self.assertRaises(TypeError):
            frozen['a'] = 1
        with self.assertRaises(TypeError):
            frozen['a'][1]['b'] = 3
        self.assertEqual(thaw(frozen), {'a': [1, {'b': 2}]})
        self.assertEqual(freeze(plain({'a': [1]})), freeze(plain({'a': [1]})))     # snapshots compare by value


class TestCommandTable(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(COMMANDS)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ran = []
        command('t.op', role='operator', local_only=False, args={'n': int, 'f': (float, 1.0), 's': (str, '')})(
            lambda core, **a: self.ran.append(a))
        command('t.admin', role='admin', local_only=False)(lambda core: self.ran.append('admin'))
        command('t.local', role='viewer', local_only=True)(lambda core: self.ran.append('local'))
        command('t.slow', slow=True)(lambda core: self.ran.append(threading.current_thread().name))
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.c = cid(self.core)

    def test_refused_before_anything_runs(self):
        cases = [('local', 'admin', 'nope', {}), ('local', 'viewer', 't.op', {'n': 1}),
                 ('local', 'operator', 't.admin', {}), ('net', 'operator', 't.local', {}),
                 ('lan', 'admin', 't.op', {'n': 1}), ('local', 'root', 't.op', {'n': 1}),
                 ('local', 'admin', 't.op', {}), ('local', 'admin', 't.op', {'n': 1, 'x': 2}),
                 ('local', 'admin', 't.op', {'n': '1'}), ('local', 'admin', 't.op', {'n': True}),
                 ('local', 'admin', 't.op', {'n': 1, 's': 5}), ('local', 'admin', 't.op', {'n': Conn(1)}),
                 ('local', 'admin', 't.op', [1])]
        for origin, role, name, args in cases:
            with self.subTest(origin=origin, role=role, name=name, args=args), self.assertRaises(CommandRefused):
                dispatch(self.core, origin, role, name, args, client=cid(self.core, origin, role))
        self.assertEqual(self.core.ui_jobs.waiting(), 0)
        self.assertEqual(self.ran, [])

    def test_defaults_and_int_as_float(self):
        cmd, args = check('net', 'operator', 't.op', {'n': 2, 'f': 3})
        self.assertEqual(args, {'n': 2, 'f': 3.0, 's': ''})
        self.assertIsInstance(args['f'], float)

    def test_runs_in_the_tasker_round_not_in_dispatch(self):
        job_id = dispatch(self.core, 'local', 'admin', 't.op', {'n': 5}, client=self.c)
        self.assertGreater(job_id, 0)
        self.assertEqual(self.ran, [])
        tasker_round(self.core)
        self.assertEqual(self.ran, [{'n': 5, 'f': 1.0, 's': ''}])

    def test_job_name_carries_the_client(self):
        dispatch(self.core, 'local', 'admin', 't.op', {'n': 1}, client=self.c)
        with self.assertRaises(CommandRefused):           # the same command of this client still waits
            dispatch(self.core, 'local', 'admin', 't.op', {'n': 1}, client=self.c)
        net = cid(self.core, 'net', 'admin')
        self.assertGreater(dispatch(self.core, 'net', 'admin', 't.op', {'n': 1}, client=net), 0)

    def test_local_only_from_local(self):
        dispatch(self.core, 'local', 'viewer', 't.local', {}, client=cid(self.core, 'local', 'viewer'))
        tasker_round(self.core)
        self.assertEqual(self.ran, ['local'])

    def test_slow_command_in_the_worker(self):
        rec = Rec()
        self.core.ui_events.subscribe(rec, client=self.c, role='admin')
        dispatch(self.core, 'local', 'admin', 't.slow', {}, client=self.c)
        end = time.monotonic() + 5
        while not rec.got and time.monotonic() < end:
            time.sleep(0.01)
            self.core.ui_events.drain_owned()
        self.assertEqual(self.ran, ['ui_jobs'])
        self.assertTrue(rec.got[0][1]['ok'])

    def test_job_done_only_to_the_sender(self):
        own, other, tk = Rec(), Rec(), Rec()
        self.core.ui_events.subscribe(own, client=self.c, role='admin')
        self.core.ui_events.subscribe(other, client=cid(self.core, 'net', 'admin'), role='admin')
        self.core.ui_events.subscribe(tk, name='tk')            # no client: the Tk collector (shows none)
        job_id = dispatch(self.core, 'local', 'admin', 't.op', {'n': 1}, client=self.c)
        tasker_round(self.core)
        self.assertEqual([e for e in own.got if e[0] == 'job_done'],
                         [('job_done', {'name': f'{self.c}:t.op', 'ok': True, 'error': '', 'id': job_id,
                                        'tag': self.c})])
        self.assertEqual([k for k, _ in tk.got if k == 'job_done'], ['job_done'])
        self.assertNotIn('job_done', [k for k, _ in other.got])

    def test_argument_called_name(self):
        command('t.named', args={'name': str})(lambda core, name: self.ran.append(name))
        LocalClient(self.core).call('t.named', name='x')
        tasker_round(self.core)
        self.assertEqual(self.ran, ['x'])

    def test_no_core_runner(self):
        with self.assertRaises(CommandRefused):
            dispatch(SimpleNamespace(), 'local', 'admin', 't.admin', {})

    def test_register_twice_and_bad_role(self):
        with self.assertRaises(ValueError):
            command('t.op')(lambda core: None)
        with self.assertRaises(CommandRefused):
            command('t.x', role='root')


class TestTheCommands(unittest.TestCase):
    def setUp(self):
        self.conn = Conn(3)
        self.core = fake_core({3: self.conn})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.client = LocalClient(self.core)
        self.rec = Rec()
        self.client.subscribe(self.rec, kinds={'job_done'})

    def run_cmd(self, cmd, **args):
        self.client.call(cmd, **args)
        tasker_round(self.core)
        return self.rec.got[-1][1]

    def test_every_command_documented_and_with_a_valid_role(self):
        for name, cmd in COMMANDS.items():
            self.assertIn(cmd.role, commands.ROLES, name)
            self.assertTrue(cmd.doc, name)
            self.assertRegex(name, r'^[a-z]+\.[a-z][a-z0-9_]*$')

    def test_alarm_reset(self):
        api = self.core.api
        for name, setter in (('dx', api.set_dxAlarm), ('aprs_mail', api.set_aprsMailAlarm_PH),
                             ('pms_mail', api.set_pmsMailAlarm), ('pms_fwd', api.set_pmsFwdAlarm),
                             ('tracer', api.set_tracerAlarm), ('diesel', api.set_diesel)):
            with self.subTest(name):
                self.assertTrue(self.run_cmd('alarm.reset', name=name)['ok'])
                setter.assert_called_once_with(False)
        self.assertEqual(set(commands.ALARMS), {'dx', 'aprs_mail', 'pms_mail', 'pms_fwd', 'tracer', 'diesel'})

    def test_alarm_reset_unknown_fails_as_job(self):
        with self.assertLogs('PoPT', 'ERROR'):
            done = self.run_cmd('alarm.reset', name='nope')
        self.assertFalse(done['ok'])
        self.assertIn('nope', done['error'])

    def test_bell_ack(self):
        self.conn.noty_bell = True
        self.assertTrue(self.run_cmd('chan.bell_ack', ch_id=3)['ok'])
        self.assertFalse(self.conn.noty_bell)
        self.core.api.reset_noty_bell_PH.assert_called_once_with()
        self.run_cmd('chan.bell_ack', ch_id=3)                  # not ringing: nothing to do
        self.run_cmd('chan.bell_ack', ch_id=9)                  # no connection: nothing to do
        self.core.api.reset_noty_bell_PH.assert_called_once_with()

    def test_set_rnr(self):
        self.assertTrue(self.run_cmd('chan.set_rnr', ch_id=3, on=True)['ok'])
        self.assertTrue(self.conn.is_RNR)
        self.run_cmd('chan.set_rnr', ch_id=3, on=False)
        self.assertFalse(self.conn.is_RNR)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(self.run_cmd('chan.set_rnr', ch_id=9, on=True)['ok'])


class TestSnapshots(unittest.TestCase):
    def setUp(self):
        self.conn = Conn(3)
        self.core = fake_core({3: self.conn})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.rec = Rec()
        self.core.ui_events.subscribe(self.rec, kinds={'snapshot_changed'})

    def test_none_before_the_first_round(self):
        self.assertEqual(self.core.ui_snapshots.get('channels'), (0, None))
        self.assertIsNone(rq(self.core, 'viewer', 'channels'))

    def test_built_in_the_round_frozen_and_versioned(self):
        tasker_round(self.core)
        version, rows = self.core.ui_snapshots.get('channels')
        self.assertEqual(version, 1)
        from core.ui_port.conn_gen import gen
        self.assertEqual(thaw(rows)[3].get('gen'), gen(self.conn))     # P151: this connection object
        self.assertEqual({k: v for k, v in thaw(rows)[3].items() if k != 'gen'},
                                         {'ch_id': 3, 'my_call': 'MD1XYZ', 'to_call': 'MD2ABC', 'port_id': 1,
                                          'is_link': False, 'digi_call': '', 'cli_type': 'PoPT', 'bell': False,
                                          'rnr': False, 'time_start': None, 'link_ch': None, 'pipe': False,
                                          'port_name': '', 'uid': '', 'incoming': True,
                                          'conv': '',    # PRIO 113 (R75): converse mark of the channel button
                                      'path': []})       # R70 NETZ_LAGEBILD 4.2: the live path of the channel
        with self.assertRaises(TypeError):
            rows[3]['rnr'] = True
        self.assertEqual(thaw(rq(self.core, 'viewer', 'ports')),
                         {1: {'port_id': 1, 'name': 'AXIP', 'type': 'AXIP', 'running': True, 'virtual': False,
                              'connections': 0, 'multi_ch_master': None, 'dual_primary': False, 'mcast': False,
                              'radio': False, 'baud': 1200, 'calls': [], 'device_state': '', 'device_retries': 0}})
        self.assertIn(('snapshot_changed', {'name': 'channels', 'version': 1}), self.rec.got)

    def test_only_a_change_makes_a_new_version(self):
        tasker_round(self.core)
        self.rec.got.clear()
        self.core.ui_snapshots.mark_dirty()
        tasker_round(self.core)
        self.assertEqual(self.core.ui_snapshots.get('channels')[0], 1)
        self.assertEqual(self.rec.got, [])
        self.conn.is_RNR = True
        self.core.ui_snapshots.mark_dirty('channels')
        tasker_round(self.core)
        self.assertEqual(self.core.ui_snapshots.get('channels')[0], 2)
        self.assertEqual(self.rec.got, [('snapshot_changed', {'name': 'channels', 'version': 2})])

    def test_event_from_another_thread_marks_dirty(self):
        tasker_round(self.core)
        self.core.conns[4] = Conn(4, 'MD3DEF')
        th, _ = in_thread(lambda: self.core.ui_events.publish('channel_changed', what='status'))
        th.join(5)
        tasker_round(self.core)
        self.assertIn(4, self.core.ui_snapshots.get('channels')[1])

    def test_without_an_event_after_refresh_s(self):
        tasker_round(self.core)
        self.core.conns[4] = Conn(4, 'MD3DEF')
        tasker_round(self.core)
        self.assertNotIn(4, self.core.ui_snapshots.get('channels')[1])
        self.core.ui_snapshots.refresh(now=time.monotonic() + queries.REFRESH_S + 0.1)
        self.assertIn(4, self.core.ui_snapshots.get('channels')[1])

    def test_failing_builder_keeps_the_old_version(self):
        tasker_round(self.core)
        self.core.conns[5] = SimpleNamespace(my_call_str=object())     # str() of anything: still plain
        self.core.get_all_connections = mock.Mock(side_effect=RuntimeError('boom'))
        self.core.ui_snapshots.mark_dirty('channels')
        with self.assertLogs('PoPT', 'ERROR'):
            self.core.ui_snapshots.refresh()
        self.assertEqual(self.core.ui_snapshots.get('channels')[0], 1)
        self.assertEqual(self.core.ui_snapshots.failed, 1)

    def test_resync_rebuilds_everything(self):
        snaps = self.core.ui_snapshots
        tasker_round(self.core)
        snaps._on_event('resync', {'dropped': 1})
        self.assertEqual(snaps._dirty, set(queries.SNAPSHOTS))

    def test_close_unsubscribes(self):
        tasker_round(self.core)
        n = len(self.core.ui_events.subscribers())
        self.core.ui_snapshots.close()
        self.assertEqual(len(self.core.ui_events.subscribers()), n - 1)
        self.core.ui_snapshots.close()


def _a_core_area():
    from cfg.cfg_mirror import GUI_AREAS
    from cfg.popt_config import POPT_CFG
    return sorted(set(POPT_CFG.cfg_areas()) - GUI_AREAS)[0]


def core_only(table) -> dict:
    """ the queries/commands of core/ui_port itself (an area module brings its own contract test) """
    return {n: c for n, c in table.items() if c.fnc.__module__.startswith('core.ui_port.')}


class _SampleArgs(dict):
    def __missing__(self, key):
        if key == 'area':
            return _a_core_area()
        raise KeyError(f'no sample value for query argument {key!r}: add one to SAMPLE_ARGS')


SAMPLE_ARGS = _SampleArgs(ch_id=3, call='MD1XYZ', port_id=1, since=0, text='Hallo')


class TestJobQueries(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def test_in_the_tasker_thread_at_once(self):
        self.core.ui_tasker_thread = threading.current_thread()
        row = rq(self.core, 'viewer', 'channel', {'ch_id': 3})
        self.assertEqual((row['pac_len'], row['max_frame'], row['incoming']), (128, 3, True))
        self.assertIsNone(rq(self.core, 'viewer', 'channel', {'ch_id': 9}))

    def test_from_another_thread_waits_for_the_round(self):
        rec = Rec()
        self.core.ui_events.subscribe(rec)
        tasker_round(self.core)                 # the tasker is this thread
        th, box = in_thread(lambda: rq(self.core, 'viewer', 'channel', {'ch_id': 3}))
        end = time.monotonic() + 2
        while th.is_alive() and time.monotonic() < end:
            self.core.ui_jobs.run_fast()
            time.sleep(0.005)
        th.join(2)
        self.assertEqual(box['value']['to_call'], 'MD2ABC')
        self.core.ui_events.drain_owned()
        self.assertNotIn('job_done', [k for k, _ in rec.got])     # a query sends no job_done

    def test_timeout_when_the_tasker_does_not_run(self):
        with mock.patch.object(queries, 'JOB_WAIT_S', 0.05), self.assertRaises(QueryTimeout):
            rq(self.core, 'viewer', 'channel', {'ch_id': 3})

    def test_error_of_the_query_reaches_the_caller(self):
        self.core.get_all_connections = mock.Mock(side_effect=KeyError('gone'))
        th, box = in_thread(lambda: rq(self.core, 'viewer', 'channel', {'ch_id': 3}))
        end = time.monotonic() + 2
        while th.is_alive() and time.monotonic() < end:
            self.core.ui_jobs.run_fast()
            time.sleep(0.005)
        th.join(2)
        self.assertIsInstance(box['error'], KeyError)

    def test_refused(self):
        for role, name, args in (('viewer', 'nope', {}), ('viewer', 'channel', {}),
                                 ('viewer', 'channel', {'ch_id': 'x'}), ('guest', 'channel', {'ch_id': 1})):
            with self.subTest(name=name, args=args), self.assertRaises(CommandRefused):
                rq(self.core, role, name, args)
        with self.assertRaises(QueryRefused):
            rq(SimpleNamespace(), 'viewer', 'channels')

    def test_every_answer_is_plain_data(self):
        """ M1 type check: no query hands out an object of ax25/, core/ or bbs/ """
        self.core.ui_tasker_thread = threading.current_thread()
        core = self.core            # what the order 3 queries read (test_ui_port_s2_order3 has the details)
        core.connection_manager = mock.Mock(**{'get_free_ssid_s_fm_call.return_value': [0, 1]})
        core.get_MH = mock.Mock(**{'get_AXIP_fm_DB_MH.return_value': ('192.0.2.1', 10093)})
        port = core.port_manager.ax25_ports[1]
        port.port_id, port.check_dualPort, port.dualPort_primaryPort, port.dualPort_secondaryPort = 1, (lambda: True), port, None
        port.dualPort_monitor_take = lambda: [[{'tx': True, 'ax25frame': {}, 'frame_rawData': b'\x01'}, {}]]
        core.port_manager.get_all_dualPorts_primary = lambda: {1: port}
        core.api.get_stat_calls_fm_port.return_value = ['MD1XYZ']
        tasker_round(self.core)
        for name, q in core_only(QUERIES).items():      # area modules: tests/ui_port_area_check.py
            with self.subTest(name):
                args = {a: SAMPLE_ARGS[a] for a in q.args}
                value = rq(self.core, 'admin', name, args)
                self.assertEqual(plain(thaw(value)), thaw(value))
                self.assertTrue(q.doc)


class TestLocalClient(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def test_interface(self):
        client = LocalClient(self.core)
        self.assertIsInstance(client, UiClient)
        self.assertEqual((client.origin, client.role), ('local', 'admin'))
        self.assertRegex(client.client_id, r'^local\d+$')
        for name in ('query', 'call', 'subscribe', 'unsubscribe', 'close'):
            with self.assertRaises(NotImplementedError):
                getattr(UiClient(), name)(*(['x'] if name in ('query', 'call', 'subscribe', 'unsubscribe') else []))
        with self.assertRaises(ValueError):
            LocalClient(self.core, role='root')

    def test_query_call_subscribe_close(self):
        client = LocalClient(self.core)
        got = Rec()
        sub = client.subscribe(got, kinds={'job_done', 'snapshot_changed'})
        self.assertEqual(client.snapshot_version('channels'), 0)
        tasker_round(self.core)
        self.assertEqual(client.snapshot_version('channels'), 1)
        self.assertEqual(client.query('channels')[3]['to_call'], 'MD2ABC')
        job_id = client.call('chan.set_rnr', ch_id=3, on=True)
        tasker_round(self.core)
        self.assertIn(('job_done', {'name': f'{client.client_id}:chan.set_rnr:3', 'ok': True, 'error': '',
                                    'id': job_id, 'tag': client.client_id}), got.got)
        self.assertEqual({k for k, _ in got.got}, {'job_done', 'snapshot_changed'})
        self.assertIn(sub, self.core.ui_events.subscribers())
        client.close()
        self.assertNotIn(sub, self.core.ui_events.subscribers())

    def test_viewer_cannot_command(self):
        client = LocalClient(self.core, role='viewer')
        tasker_round(self.core)
        self.assertIn(3, client.query('channels'))                 # a viewer reads
        with self.assertRaises(CommandRefused):
            client.call('chan.set_rnr', ch_id=3, on=True)


class TestBusFilters(unittest.TestCase):
    def test_kinds_filter_but_resync_comes(self):
        events = UiEvents(maxlen=1)
        rec = Rec()
        sub = events.subscribe(rec, kinds={'alarm'})
        self.assertEqual(events.publish('sysmsg', text='x', target='monitor'), 0)
        with self.assertLogs('PoPT', 'WARNING'):
            th, _ = in_thread(lambda: [events.publish('alarm', name='dx', on=bool(i % 2)) for i in range(3)])
            th.join(5)
        sub.drain()
        self.assertEqual([k for k, _ in rec.got], ['alarm', 'resync'])

    def test_snapshot_changed_in_kinds(self):
        self.assertEqual(KINDS['snapshot_changed'], ('name', 'version'))
        self.assertEqual(KINDS['cfg_changed'], ('area', 'version'))


class TestCoreWiring(unittest.TestCase):
    def test_ui_task_records_the_tasker_and_refreshes(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core.ui_events = UiEvents()
        core.ui_jobs = JobRunner(core.ui_events)
        core.ui_snapshots = mock.Mock()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            core.ui_task()
        self.assertIs(core.ui_tasker_thread, threading.current_thread())
        core.ui_snapshots.refresh.assert_called_once_with()

    def test_init_and_close(self):
        import inspect
        from core.popt_core import PoPTCore
        self.assertIn('self.ui_snapshots   = Snapshots(self, self.ui_events)', inspect.getsource(PoPTCore._init_parts))
        self.assertIn("step('ui snapshots', self.ui_snapshots.close)", inspect.getsource(PoPTCore.close_popt))
        self.assertIn('self._ui_cfg_detach = cfg_port.attach(self.ui_events, POPT_CFG)',
                      inspect.getsource(PoPTCore._init_parts))
        self.assertIn("step('ui cfg listener', self._ui_cfg_detach)", inspect.getsource(PoPTCore.close_popt))
        core = PoPTCore.__new__(PoPTCore)
        core.ui_task()                                      # class defaults: nothing to do, no error


class FakeCfg:
    def __init__(self):
        from cfg.cfg_mirror import StaleVersion
        self.Stale = StaleVersion
        self.data = {'web_cfg': {'port': 10093, 'hosts': ['192.0.2.1']}, 'bbs_main': {'on': False}}
        self.versions = {'web_cfg': 3, 'bbs_main': 1}
        self.listeners = []
        self.saves = 0
        self.refuse = set()             # areas whose next value set_area refuses (ValueError)
        self._cfg_lock = threading.RLock()

    def cfg_areas(self):
        return tuple(sorted(self.data))

    def get_area(self, area):
        if area not in self.data:
            raise ValueError(f'unknown config area {area!r}')
        import copy
        return self.versions[area], copy.deepcopy(self.data[area])

    def set_area(self, area, value, base_version):
        if area not in self.data:
            raise ValueError(f'unknown config area {area!r}')
        if base_version != self.versions[area]:
            raise self.Stale(f'{area}: base {base_version}, now {self.versions[area]}')
        if area in self.refuse:
            self.refuse.discard(area)
            raise ValueError(f'{area}: invalid value')
        self.data[area] = value
        self.versions[area] += 1
        for fnc in list(self.listeners):
            fnc(area, self.versions[area])
        return self.versions[area]

    def request_save(self):
        self.saves += 1
        return True

    def add_change_listener(self, fnc):
        self.listeners.append(fnc)

    def remove_change_listener(self, fnc):
        self.listeners.remove(fnc)


class TestCfgPort(unittest.TestCase):
    def setUp(self):
        from core.ui_port import cfg_port
        self.cfg_port = cfg_port
        self.cfg = FakeCfg()
        p = mock.patch.object(cfg_port, '_cfg', return_value=self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.detach = cfg_port.attach(self.core.ui_events, self.cfg)
        self.client = LocalClient(self.core)
        self.rec = Rec()
        self.client.subscribe(self.rec, kinds={'job_done', 'cfg_changed'})
        self.core.ui_tasker_thread = threading.current_thread()

    def done(self):
        return [f for k, f in self.rec.got if k == 'job_done'][-1]

    def test_get(self):
        got = self.client.query('cfg.get', area='web_cfg')
        self.assertEqual(got, {'area': 'web_cfg', 'version': 3, 'value': {'port': 10093, 'hosts': ['192.0.2.1']}})
        got['value']['port'] = 1
        self.assertEqual(self.cfg.data['web_cfg']['port'], 10093)          # a copy
        with self.assertRaises(Exception) as cm:
            self.client.query('cfg.get', area='nope')
        self.assertIn('unknown config area', str(cm.exception))

    def test_set_saves_and_announces(self):
        self.client.call('cfg.set', area='bbs_main', value={'on': True}, base_version=1)
        tasker_round(self.core)
        self.assertTrue(self.done()['ok'])
        self.assertEqual((self.cfg.data['bbs_main'], self.cfg.saves), ({'on': True}, 1))
        self.assertIn(('cfg_changed', {'area': 'bbs_main', 'version': 2}), self.rec.got)

    def test_stale_version_is_an_answer_not_an_error(self):
        self.client.call('cfg.set', area='web_cfg', value={}, base_version=2)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            tasker_round(self.core)
        done = self.done()
        self.assertFalse(done['ok'])
        self.assertTrue(done['error'].startswith('StaleVersion: '), done['error'])
        self.assertEqual((self.cfg.versions['web_cfg'], self.cfg.saves), (3, 0))

    def test_refused_value(self):
        self.client.call('cfg.set', area='nope', value=1, base_version=0)
        tasker_round(self.core)
        self.assertEqual(self.done()['error'], "ValueError: unknown config area 'nope'")

    def test_value_must_be_plain(self):
        with self.assertRaises(CommandRefused):
            self.client.call('cfg.set', area='web_cfg', value={'x': Conn(1)}, base_version=3)

    def test_admin_only(self):
        for role in ('viewer', 'operator'):
            client = LocalClient(self.core, role=role)
            with self.subTest(role), self.assertRaises(CommandRefused):
                client.query('cfg.get', area='web_cfg')
            with self.subTest(role), self.assertRaises(CommandRefused):
                client.call('cfg.set', area='web_cfg', value={}, base_version=3)
            with self.subTest(role), self.assertRaises(CommandRefused):
                client.call('cfg.save')

    def test_save(self):
        self.client.call('cfg.save')
        tasker_round(self.core)
        self.assertEqual(self.cfg.saves, 1)
        self.cfg.request_save = lambda: False
        self.client.call('cfg.save')
        tasker_round(self.core)
        self.assertFalse(self.done()['ok'])

    def test_cfg_changed_from_another_thread_coalesced_per_area(self):
        def writer():
            for _ in range(3):
                self.cfg.set_area('web_cfg', {}, self.cfg.versions['web_cfg'])
            self.cfg.set_area('bbs_main', {}, 1)
        th, _ = in_thread(writer)
        th.join(5)
        self.core.ui_events.drain_owned()
        self.assertEqual([f for k, f in self.rec.got if k == 'cfg_changed'],
                         [{'area': 'web_cfg', 'version': 4}, {'area': 'bbs_main', 'version': 2}])

    def test_detach(self):
        self.detach()
        self.assertEqual(self.cfg.listeners, [])
        self.cfg_port.attach(None, self.cfg)()                    # no bus: nothing attached, detach harmless
        self.cfg_port.attach(self.core.ui_events, object())()     # old config without listeners

    def test_every_real_area_is_plain_data(self):
        """ contract with DEV-Config: every area of the real config crosses the facade (a NetClient gets JSON) """
        from cfg.popt_config import POPT_CFG
        self.cfg_port._cfg.return_value = POPT_CFG
        from cfg.cfg_mirror import GUI_AREAS
        areas = POPT_CFG.cfg_areas()
        self.assertTrue(set(areas) - GUI_AREAS)
        for area in areas:
            with self.subTest(area):
                if area in GUI_AREAS:                       # Art H: the GUI's computer keeps them
                    with self.assertRaises(Exception) as cm:
                        self.client.query('cfg.get', area=area)
                    self.assertIn('belongs to the user interface', str(cm.exception))
                    continue
                got = self.client.query('cfg.get', area=area)
                self.assertEqual(got['area'], area)
                self.assertIsInstance(got['version'], int)
                self.assertEqual(wire.loads(wire.dumps(got)), got)       # travels unchanged (int keys too)


    def test_set_many_all_or_nothing(self):
        self.client.call('cfg.set_many', items=[{'area': 'web_cfg', 'value': {'port': 10094}, 'base_version': 3},
                                               {'area': 'bbs_main', 'value': {'on': True}, 'base_version': 1}])
        self.core.ui_jobs.run_fast()
        self.assertTrue(self.done()['ok'], self.done())
        self.assertEqual((self.cfg.data['web_cfg'], self.cfg.data['bbs_main'], self.cfg.saves),
                         ({'port': 10094}, {'on': True}, 1))
        # one stale area: nothing written, every stale area named
        self.client.call('cfg.set_many', items=[{'area': 'web_cfg', 'value': {'port': 1}, 'base_version': 4},
                                               {'area': 'bbs_main', 'value': {'on': False}, 'base_version': 1}])
        self.core.ui_jobs.run_fast()
        self.assertEqual((self.done()['ok'], self.done()['error']), (False, 'StaleVersion: bbs_main'))
        self.assertEqual(self.cfg.data['web_cfg'], {'port': 10094})

    def test_set_many_refused_value_sets_back(self):
        self.cfg.refuse.add('bbs_main')
        self.client.call('cfg.set_many', items=[{'area': 'web_cfg', 'value': {'port': 1}, 'base_version': 3},
                                               {'area': 'bbs_main', 'value': {'on': 5}, 'base_version': 1}])
        self.core.ui_jobs.run_fast()
        self.assertFalse(self.done()['ok'])
        self.assertIn('invalid value', self.done()['error'])
        self.assertEqual(self.cfg.data['web_cfg'], {'port': 10093, 'hosts': ['192.0.2.1']})     # set back
        self.assertEqual(self.cfg.versions['web_cfg'], 5)          # changed and set back: two new versions

    def test_set_many_uses_set_areas(self):
        """ CONFIG>CORE-32: the config's own all-or-nothing check when it has one """
        from cfg.cfg_mirror import StaleVersion
        calls = []

        def set_areas(items):
            calls.append(items)
            if len(calls) > 1:
                raise StaleVersion('web_cfg, bbs_main')
        self.cfg.set_areas = set_areas
        items = [{'area': 'web_cfg', 'value': {}, 'base_version': 3}]
        self.client.call('cfg.set_many', items=items)
        self.core.ui_jobs.run_fast()
        self.assertTrue(self.done()['ok'])
        self.assertEqual((calls, self.cfg.saves), ([items], 1))
        self.client.call('cfg.set_many', items=items)
        self.core.ui_jobs.run_fast()
        self.assertEqual(self.done()['error'], 'StaleVersion: web_cfg, bbs_main')

    def test_set_many_bad_items(self):
        for items in ([], [{'area': 'web_cfg'}], [{'area': 'web_cfg', 'value': 1, 'base_version': 3}] * 2,
                      [{'area': 'gui_main_parm', 'value': {}, 'base_version': 1}]):
            with self.subTest(items=items):
                self.client.call('cfg.set_many', items=items)
                self.core.ui_jobs.run_fast()
                self.assertFalse(self.done()['ok'])

    def test_two_areas_do_not_wait_for_each_other(self):
        """ CONFIG>KOORDINATION-141 (24): the area is part of the job name """
        a = self.client.call('cfg.set', area='web_cfg', value={}, base_version=3)
        b = self.client.call('cfg.set', area='bbs_main', value={'on': True}, base_version=1)
        self.assertTrue(a and b)
        with self.assertRaises(CommandRefused):                    # the same area still waits
            self.client.call('cfg.set', area='web_cfg', value={}, base_version=4)
        self.core.ui_jobs.run_fast()

class TestWire(unittest.TestCase):
    def test_round_trip_keeps_int_keys(self):
        value = {'a': [1, 2.5, None, True, 'ü'], 3: {'b': (1, 2)}, 'c': {7: {'d': {8: 'x'}}}}
        back = wire.loads(wire.dumps(value))
        self.assertEqual(back, plain(value))
        self.assertIn(3, back)
        self.assertIn(8, back['c'][7]['d'])

    def test_snapshot_travels(self):
        core = fake_core({3: Conn(3)})
        self.addCleanup(core.ui_jobs.stop, 2.0)
        tasker_round(core)
        rows = rq(core, 'viewer', 'channels')
        self.assertEqual(wire.loads(wire.dumps(rows)), thaw(rows))

    def test_refused(self):
        for bad in (Conn(1), {'__int_keys__': []}, float('nan'), b'x'):
            with self.subTest(bad=repr(bad)), self.assertRaises((TypeError, ValueError)):
                wire.dumps(bad)

    def test_errors(self):
        for ex in (CommandRefused('a'), QueryRefused('b'), QueryTimeout('c'), JobFailed('d')):
            with self.subTest(type(ex).__name__):
                back = wire.error_from_wire(wire.loads(wire.dumps(wire.error_to_wire(ex))))
                self.assertIs(type(back), type(ex))
                self.assertEqual(str(back), str(ex))
        other = wire.error_from_wire(wire.error_to_wire(KeyError('k')))
        self.assertIsInstance(other, RuntimeError)
        self.assertIn('KeyError', str(other))


if __name__ == '__main__':
    unittest.main()
