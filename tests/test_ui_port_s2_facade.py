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
from core.ui_port.client import LocalClient, UiClient
from core.ui_port.commands import COMMANDS, CommandRefused, check, command, dispatch
from core.ui_port.events import KINDS, UiEvents
from core.ui_port.jobs import JobRunner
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


def tasker_round(core):
    """ what PoPTCore.ui_task does, in this (the tasker's) thread """
    core.ui_tasker_thread = threading.current_thread()
    core.ui_events.drain_owned()
    core.ui_snapshots.refresh()
    core.ui_jobs.run_fast()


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
        command('t.op', role='operator', args={'n': int, 'f': (float, 1.0), 's': (str, '')})(
            lambda core, **a: self.ran.append(a))
        command('t.admin', role='admin')(lambda core: self.ran.append('admin'))
        command('t.local', role='viewer', local_only=True)(lambda core: self.ran.append('local'))
        command('t.slow', slow=True)(lambda core: self.ran.append(threading.current_thread().name))
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def test_refused_before_anything_runs(self):
        cases = [('local', 'admin', 'nope', {}), ('local', 'viewer', 't.op', {'n': 1}),
                 ('local', 'operator', 't.admin', {}), ('net', 'admin', 't.local', {}),
                 ('lan', 'admin', 't.op', {'n': 1}), ('local', 'root', 't.op', {'n': 1}),
                 ('local', 'admin', 't.op', {}), ('local', 'admin', 't.op', {'n': 1, 'x': 2}),
                 ('local', 'admin', 't.op', {'n': '1'}), ('local', 'admin', 't.op', {'n': True}),
                 ('local', 'admin', 't.op', {'n': 1, 's': 5}), ('local', 'admin', 't.op', {'n': Conn(1)}),
                 ('local', 'admin', 't.op', [1])]
        for origin, role, name, args in cases:
            with self.subTest(origin=origin, role=role, name=name, args=args), self.assertRaises(CommandRefused):
                dispatch(self.core, origin, role, name, args, client='gui1')
        self.assertEqual(self.core.ui_jobs.waiting(), 0)
        self.assertEqual(self.ran, [])

    def test_defaults_and_int_as_float(self):
        cmd, args = check('net', 'operator', 't.op', {'n': 2, 'f': 3})
        self.assertEqual(args, {'n': 2, 'f': 3.0, 's': ''})
        self.assertIsInstance(args['f'], float)

    def test_runs_in_the_tasker_round_not_in_dispatch(self):
        job_id = dispatch(self.core, 'local', 'admin', 't.op', {'n': 5}, client='gui1')
        self.assertGreater(job_id, 0)
        self.assertEqual(self.ran, [])
        tasker_round(self.core)
        self.assertEqual(self.ran, [{'n': 5, 'f': 1.0, 's': ''}])

    def test_job_name_carries_the_client(self):
        dispatch(self.core, 'local', 'admin', 't.op', {'n': 1}, client='gui1')
        with self.assertRaises(CommandRefused):           # the same command of gui1 still waits
            dispatch(self.core, 'local', 'admin', 't.op', {'n': 1}, client='gui1')
        self.assertGreater(dispatch(self.core, 'net', 'admin', 't.op', {'n': 1}, client='gui2'), 0)

    def test_local_only_from_local(self):
        dispatch(self.core, 'local', 'viewer', 't.local', {}, client='gui1')
        tasker_round(self.core)
        self.assertEqual(self.ran, ['local'])

    def test_slow_command_in_the_worker(self):
        rec = Rec()
        self.core.ui_events.subscribe(rec, client='gui1')
        dispatch(self.core, 'local', 'admin', 't.slow', {}, client='gui1')
        end = time.monotonic() + 5
        while not rec.got and time.monotonic() < end:
            time.sleep(0.01)
            self.core.ui_events.drain_owned()
        self.assertEqual(self.ran, ['ui_jobs'])
        self.assertTrue(rec.got[0][1]['ok'])

    def test_job_done_only_to_the_sender(self):
        own, other, tk = Rec(), Rec(), Rec()
        self.core.ui_events.subscribe(own, client='gui1')
        self.core.ui_events.subscribe(other, client='gui2')
        self.core.ui_events.subscribe(tk, name='tk')            # no client: the Tk collector (shows none)
        job_id = dispatch(self.core, 'local', 'admin', 't.op', {'n': 1}, client='gui1')
        tasker_round(self.core)
        self.assertEqual([e for e in own.got if e[0] == 'job_done'], [('job_done', {'name': 'gui1:t.op', 'ok': True, 'error': '', 'id': job_id,
                                                 'tag': 'gui1'})])
        self.assertEqual([k for k, _ in tk.got if k == 'job_done'], ['job_done'])
        self.assertNotIn('job_done', [k for k, _ in other.got])

    def test_argument_called_name(self):
        command('t.named', args={'name': str})(lambda core, name: self.ran.append(name))
        LocalClient(self.core, 'gui1').call('t.named', name='x')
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
        self.client = LocalClient(self.core, 'gui1')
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
            self.assertRegex(name, r'^[a-z]+\.[a-z_]+$')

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
        self.assertIsNone(run_query(self.core, 'viewer', 'channels'))

    def test_built_in_the_round_frozen_and_versioned(self):
        tasker_round(self.core)
        version, rows = self.core.ui_snapshots.get('channels')
        self.assertEqual(version, 1)
        self.assertEqual(thaw(rows), {3: {'ch_id': 3, 'my_call': 'MD1XYZ', 'to_call': 'MD2ABC', 'port_id': 1,
                                          'is_link': False, 'digi_call': '', 'cli_type': 'PoPT', 'bell': False,
                                          'rnr': False}})
        with self.assertRaises(TypeError):
            rows[3]['rnr'] = True
        self.assertEqual(thaw(run_query(self.core, 'viewer', 'ports')),
                         {1: {'port_id': 1, 'name': 'AXIP', 'type': 'AXIP', 'running': True}})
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


class TestJobQueries(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def test_in_the_tasker_thread_at_once(self):
        self.core.ui_tasker_thread = threading.current_thread()
        row = run_query(self.core, 'viewer', 'channel', {'ch_id': 3})
        self.assertEqual((row['pac_len'], row['max_frame'], row['incoming']), (128, 3, True))
        self.assertIsNone(run_query(self.core, 'viewer', 'channel', {'ch_id': 9}))

    def test_from_another_thread_waits_for_the_round(self):
        rec = Rec()
        self.core.ui_events.subscribe(rec)
        tasker_round(self.core)                 # the tasker is this thread
        th, box = in_thread(lambda: run_query(self.core, 'viewer', 'channel', {'ch_id': 3}, client='gui1'))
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
            run_query(self.core, 'viewer', 'channel', {'ch_id': 3})

    def test_error_of_the_query_reaches_the_caller(self):
        self.core.get_all_connections = mock.Mock(side_effect=KeyError('gone'))
        th, box = in_thread(lambda: run_query(self.core, 'viewer', 'channel', {'ch_id': 3}))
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
                run_query(self.core, role, name, args)
        with self.assertRaises(QueryRefused):
            run_query(SimpleNamespace(), 'viewer', 'channels')

    def test_every_answer_is_plain_data(self):
        """ M1 type check: no query hands out an object of ax25/, core/ or bbs/ """
        self.core.ui_tasker_thread = threading.current_thread()
        tasker_round(self.core)
        for name, q in QUERIES.items():
            with self.subTest(name):
                args = {a: 3 for a in q.args}
                value = run_query(self.core, 'admin', name, args)
                self.assertEqual(plain(thaw(value)), thaw(value))
                self.assertTrue(q.doc)


class TestLocalClient(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def test_interface(self):
        client = LocalClient(self.core)
        self.assertIsInstance(client, UiClient)
        self.assertEqual((client.origin, client.role, client.client_id), ('local', 'admin', 'gui1'))
        for name in ('query', 'call', 'subscribe', 'unsubscribe', 'close'):
            with self.assertRaises(NotImplementedError):
                getattr(UiClient(), name)(*(['x'] if name in ('query', 'call', 'subscribe', 'unsubscribe') else []))
        with self.assertRaises(ValueError):
            LocalClient(self.core, role='root')

    def test_query_call_subscribe_close(self):
        client = LocalClient(self.core, 'gui1')
        got = Rec()
        sub = client.subscribe(got, kinds={'job_done', 'snapshot_changed'})
        self.assertEqual(client.snapshot_version('channels'), 0)
        tasker_round(self.core)
        self.assertEqual(client.snapshot_version('channels'), 1)
        self.assertEqual(client.query('channels')[3]['to_call'], 'MD2ABC')
        job_id = client.call('chan.set_rnr', ch_id=3, on=True)
        tasker_round(self.core)
        self.assertIn(('job_done', {'name': 'gui1:chan.set_rnr', 'ok': True, 'error': '', 'id': job_id,
                                    'tag': 'gui1'}), got.got)
        self.assertEqual({k for k, _ in got.got}, {'job_done', 'snapshot_changed'})
        self.assertIn(sub, self.core.ui_events.subscribers())
        client.close()
        self.assertNotIn(sub, self.core.ui_events.subscribers())

    def test_viewer_cannot_command(self):
        client = LocalClient(self.core, 'gui1', role='viewer')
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
        core = PoPTCore.__new__(PoPTCore)
        core.ui_task()                                      # class defaults: nothing to do, no error


if __name__ == '__main__':
    unittest.main()
