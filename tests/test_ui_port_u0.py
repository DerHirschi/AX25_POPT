"""
S1 U0 (KOORDINATION>CORE-19): core/ui_port - UiEvents bus, JobRunner, wiring into the core; the Tk mapping
(since U8b in the window's collector gui/guiMain/ui_events_tk).
"""
import threading
import time
import unittest
from unittest import mock

from core.ui_port import events as ev_mod
from core.ui_port import jobs as jobs_mod
from core.ui_port.events import UiEvents
from core.ui_port.jobs import JobRunner
from gui.guiMain.ui_events_tk import ALARM_METHODS
from tests.ui_tk_fakes import tk_handler, tk_subscribe
from tests.log_assert import assert_no_logs


def in_thread(fnc):
    th = threading.Thread(target=fnc, name='foreign')
    th.start()
    th.join(5)
    assert not th.is_alive()


class Rec:
    def __init__(self):
        self.got = []
        self.threads = []

    def __call__(self, kind, fields):
        self.got.append((kind, dict(fields)))
        self.threads.append(threading.current_thread())


class TestBus(unittest.TestCase):

    def setUp(self):
        self.events = UiEvents()
        self.rec = Rec()
        self.sub = self.events.subscribe(self.rec, name='t')

    def test_owner_thread_gets_it_at_once(self):
        self.assertEqual(self.events.publish('alarm', name='dx', on=True), 1)
        self.assertEqual(self.rec.got, [('alarm', {'name': 'dx', 'on': True})])
        self.assertEqual(self.sub.waiting(), 0)

    def test_other_thread_waits_for_the_owner(self):
        in_thread(lambda: [self.events.publish('sysmsg', text=str(i)) for i in range(3)])
        self.assertEqual(self.rec.got, [])
        self.assertEqual(self.sub.waiting(), 3)
        self.assertEqual(self.events.drain_owned(), 3)
        self.assertEqual([f['text'] for _, f in self.rec.got], ['0', '1', '2'])
        self.assertTrue(all(t is threading.current_thread() for t in self.rec.threads))

    def test_no_subscriber_is_no_error(self):
        events = UiEvents()
        with assert_no_logs(self, ev_mod.logger, 'WARNING'):
            self.assertEqual(events.publish('alarm', name='dx', on=True), 0)

    def test_coalesce_refreshes(self):
        def pub():
            for _ in range(5):
                self.events.publish('channel_changed', what='status')
                self.events.publish('channel_changed', what='buttons')
                self.events.publish('port_block_hit', port_id=1)
                self.events.publish('port_block_hit', port_id=2)
                self.events.publish('sysmsg', text='x')     # not coalesced
        in_thread(pub)
        self.assertEqual(self.sub.waiting(), 3 + 5)
        self.sub.drain()
        kinds = [(k, f.get('what')) for k, f in self.rec.got]
        self.assertEqual(kinds.count(('channel_changed', 'status')), 1)
        self.assertEqual(kinds.count(('channel_changed', 'buttons')), 1)
        self.assertEqual(kinds.count(('port_block_hit', None)), 1)
        # after the drain the same refresh is queued again
        in_thread(lambda: self.events.publish('channel_changed', what='status'))
        self.assertEqual(self.sub.waiting(), 1)

    def test_overflow_counted_and_logged_once(self):
        events = UiEvents(maxlen=3)
        sub = events.subscribe(Rec(), name='small')
        with self.assertLogs(ev_mod.logger, 'WARNING') as cm:
            in_thread(lambda: [events.publish('sysmsg', text=str(i)) for i in range(10)])
        self.assertEqual(sub.waiting(), 3)
        self.assertEqual(sub.dropped, 7)
        self.assertEqual(len([o for o in cm.output if 'full' in o]), 1)

    def test_handler_error_never_reaches_the_publisher(self):
        calls = []

        def bad(kind, fields):
            calls.append(kind)
            raise RuntimeError('widget gone')
        self.events.subscribe(bad, name='bad')
        with self.assertLogs(ev_mod.logger, 'ERROR') as cm:
            self.assertEqual(self.events.publish('alarm', name='dx', on=True), 2)
        self.assertIn("'bad' failed on 'alarm'", cm.output[0])
        self.assertEqual(len(self.rec.got), 1)          # the other subscriber still got it
        self.assertEqual(self.events.stats()[1]['failed'], 1)

    def test_drain_only_by_the_owner(self):
        in_thread(lambda: self.events.publish('sysmsg', text='x'))
        res = []
        with self.assertLogs(ev_mod.logger, 'ERROR'):
            in_thread(lambda: res.append(self.sub.drain()))
        self.assertEqual(res, [0])
        self.assertEqual(self.sub.waiting(), 1)

    def test_drain_budget(self):
        in_thread(lambda: [self.events.publish('sysmsg', text=str(i)) for i in range(20)])
        self.assertEqual(self.sub.drain(max_n=5), 5)
        self.assertEqual(self.sub.drain(budget_s=0.0), 1)       # at least one
        self.assertEqual(self.sub.drain(), 14)

    def test_unsubscribe(self):
        in_thread(lambda: self.events.publish('sysmsg', text='x'))
        self.events.unsubscribe(self.sub)
        self.assertEqual(self.events.publish('sysmsg', text='y'), 0)
        self.sub.drain()
        self.assertEqual(self.rec.got, [])

    def test_many_threads(self):
        def pub():
            for i in range(200):
                self.events.publish('sysmsg', text=str(i))
        ths = [threading.Thread(target=pub) for _ in range(5)]
        for th in ths:
            th.start()
        for th in ths:
            th.join(10)
        while self.sub.waiting():
            self.sub.drain()
        self.assertEqual(len(self.rec.got), 1000)
        self.assertEqual(self.sub.dropped, 0)


class FakeGui:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return lambda *a, **k: self.calls.append((name, a, k))


class TestTkMapping(unittest.TestCase):

    def setUp(self):
        self.gui = FakeGui()
        self.ad = tk_handler(self.gui)

    def names(self):
        return [c[0] for c in self.gui.calls]

    def test_alarms(self):
        for name, (on, off) in ALARM_METHODS.items():
            self.gui.calls.clear()
            self.ad('alarm', {'name': name, 'on': True, 'ch_id': 3, 'text': 'hi'})
            self.ad('alarm', {'name': name, 'on': False})
            self.assertEqual(self.names(), [on, off], name)
        self.gui.calls.clear()
        self.ad('alarm', {'name': 'bell', 'on': True, 'ch_id': 3, 'text': 'hi'})
        self.assertEqual(self.gui.calls, [('set_noty_bell', (3, 'hi'), {})])
        with self.assertRaises(ValueError):
            self.ad('alarm', {'name': 'nope', 'on': True})

    def test_sysmsg(self):
        self.ad('sysmsg', {'text': 'a'})
        self.ad('sysmsg', {'text': 'b', 'target': 'qso', 'ch_id': 2})
        self.assertEqual(self.gui.calls, [('sysMsg_to_monitor', ('a',), {}),
                                          ('sysMsg_to_qso', (), {'data': 'b', 'ch_index': 2})])

    def test_channel_livepath_port(self):
        for what in ('status', 'buttons', 'channel'):
            self.ad('channel_changed', {'what': what})
        self.ad('livepath', {'node': 'MD1ABC', 'ch_id': 1, 'port_id': 0, 'path': ('MD2XYZ',)})
        self.ad('livepath', {'ch_id': 1, 'reset': True})
        self.ad('port_block_hit', {'port_id': 1})
        self.assertEqual(self.names(), ['ch_status_update', 'conn_btn_update', 'on_channel_status_change',
                                        'add_LivePath_plot', 'resetHome_LivePath_plot', 'set_port_block_warning'])
        self.assertEqual(self.gui.calls[3][2], {'node': 'MD1ABC', 'ch_id': 1, 'port_id': 0, 'path': ['MD2XYZ']})
        self.assertEqual(self.gui.calls[4][2], {'ch_id': 1})

    def test_missing_method_skipped(self):
        class Bare:
            pass
        ad = tk_handler(Bare())
        with assert_no_logs(self, ev_mod.logger, 'WARNING'):
            ad('alarm', {'name': 'dx', 'on': True})
            ad('sysmsg', {'text': 'x'})

    def test_unknown_kind_warns_once(self):
        with self.assertLogs(ev_mod.logger, 'WARNING') as cm:
            self.ad('nope', {})
            self.ad('nope', {})
        self.assertEqual(len(cm.output), 1)
        self.assertEqual(self.gui.calls, [])

    def test_job_done_needs_no_window_method(self):
        with assert_no_logs(self, ev_mod.logger, 'WARNING'):
            self.ad('job_done', {'name': 'x', 'ok': True, 'error': ''})
        self.assertEqual(self.gui.calls, [])


class TestJobs(unittest.TestCase):

    def setUp(self):
        self.events = UiEvents()
        self.rec = Rec()
        self.events.subscribe(self.rec, name='t', owner=threading.main_thread())
        self.jobs = JobRunner(self.events)
        self.addCleanup(self.jobs.stop, 2.0)

    def wait_done(self, n, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.events.drain_owned()
            if len([k for k, _ in self.rec.got if k == 'job_done']) >= n:
                return
            time.sleep(0.01)
        self.fail('job_done missing')

    def test_fast_job_runs_in_the_tasker_not_in_submit(self):
        ran = []
        self.assertTrue(self.jobs.submit('a', lambda: ran.append(threading.current_thread())))
        self.assertEqual(ran, [])
        self.assertFalse(self.jobs.submit('a', lambda: None))          # same name still waiting
        self.assertEqual(self.jobs.run_fast(), 1)
        self.assertEqual(ran, [threading.current_thread()])
        self.assertEqual(self.rec.got, [('job_done', {'name': 'a', 'ok': True, 'error': '', 'id': 1, 'tag': None})])
        self.assertTrue(self.jobs.submit('a', lambda: None))           # done: may come again

    def test_slow_job_in_its_own_thread(self):
        ran = []
        self.assertTrue(self.jobs.submit('db', lambda: ran.append(threading.current_thread().name), slow=True))
        self.wait_done(1)
        self.assertEqual(ran, ['ui_jobs'])
        self.assertEqual(self.jobs.run_fast(), 0)

    def test_slow_job_after_idle_wakes_at_once(self):
        self.jobs.submit('one', lambda: None, slow=True)
        self.wait_done(1)
        time.sleep(0.05)                    # worker waits for work now
        t0 = time.monotonic()
        self.jobs.submit('two', lambda: None, slow=True)
        self.wait_done(2)
        self.assertLess(time.monotonic() - t0, 2.0)

    def test_failing_job(self):
        def bad():
            raise OSError('disk')
        with self.assertLogs(jobs_mod.logger, 'ERROR'):
            self.jobs.submit('bad', bad)
            self.jobs.run_fast()
        self.assertEqual(self.rec.got[-1][1]['error'], 'OSError: disk')
        self.assertFalse(self.rec.got[-1][1]['ok'])

    def test_queue_full(self):
        jobs = JobRunner(self.events, maxlen=2)
        self.assertTrue(jobs.submit('1', lambda: None))
        self.assertTrue(jobs.submit('2', lambda: None))
        with self.assertLogs(jobs_mod.logger, 'WARNING'):
            self.assertFalse(jobs.submit('3', lambda: None))

    def test_stop(self):
        gate = threading.Event()
        self.jobs.submit('block', gate.wait, slow=True)
        self.jobs.submit('later', lambda: None, slow=True)
        self.jobs.submit('fast', lambda: None)
        time.sleep(0.05)
        gate.set()
        self.assertTrue(self.jobs.stop(2.0))
        self.assertFalse(self.jobs.submit('new', lambda: None))
        self.assertEqual(self.jobs.waiting(), 0)


class TestWiring(unittest.TestCase):

    def core(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core.ui_events = UiEvents()
        core.ui_jobs = JobRunner(core.ui_events)
        core._gui = None
        return core

    def window(self, core):
        """ like PoPT_GUI_Main (U8): the window subscribes itself before set_gui """
        gui = FakeGui()
        gui.__dict__['ui_event_sub'] = tk_subscribe(core.ui_events, gui)
        return gui

    def test_set_gui_keeps_the_windows_subscription_once(self):
        core = self.core()
        gui = self.window(core)
        core.set_gui(gui)
        core.set_gui(gui)
        self.assertIs(core._ui_tk_sub, gui.ui_event_sub)
        self.assertEqual([s.name for s in core.ui_events.subscribers()], ['tk'])
        core.ui_events.publish('alarm', name='dx', on=True)
        self.assertEqual(gui.calls, [('dx_alarm', (), {})])

    def test_ui_task_drains_foreign_events_and_runs_fast_jobs(self):
        core = self.core()
        gui = self.window(core)
        core.set_gui(gui)
        other = Rec()
        core.ui_events.subscribe(other, name='other')        # another subscriber of this thread, no own collector
        in_thread(lambda: core.ui_events.publish('port_block_hit', port_id=1))
        ran = []
        core.ui_jobs.submit('x', lambda: ran.append(1))
        core.ui_task()
        self.assertEqual([k for k, _f in other.got if k != 'job_done'], ['port_block_hit'])
        self.assertEqual(ran, [1])
        # U8b: exactly one drain a round - the window's own subscription is left to the window's tasker
        self.assertEqual(gui.calls, [])
        self.assertTrue(gui.ui_event_sub.has_work())
        gui.ui_event_sub.drain()
        self.assertEqual([c[0] for c in gui.calls], ['set_port_block_warning'])

    def test_window_without_own_subscription_gets_none(self):
        core = self.core()
        core.set_gui(FakeGui())
        self.assertIsNone(core._ui_tk_sub)
        self.assertEqual(core.ui_events.subscribers(), ())
        self.assertFalse(core._ui_save_all())                 # the core requests the config save itself

    def test_core_without_ui_port_parts(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core._gui = None
        core.set_gui(FakeGui())            # class defaults: no bus, no error
        core.ui_task()

    def test_tasker_prio_task_runs_ui_task(self):
        from core.core_tasker import PoPTCoreTasker
        t = PoPTCoreTasker.__new__(PoPTCoreTasker)
        ph = mock.MagicMock()
        t._popt_handler = ph
        t._bbs = lambda: ph.bbs
        t._sound = lambda: ph.sound
        t._add_task_to_q = mock.MagicMock()
        t._prio_task()
        ph.ui_task.assert_called_once_with()

    def test_core_api_submit(self):
        from core.core_api import CoreAPI
        api = CoreAPI.__new__(CoreAPI)
        api._popt_handler = mock.MagicMock(ui_jobs=JobRunner())
        self.assertTrue(api.submit('a', lambda: None))
        self.assertFalse(api.submit('a', lambda: None))
        api._popt_handler = object()
        self.assertFalse(api.submit('b', lambda: None))

    def test_init_builds_bus_before_the_parts(self):
        import inspect
        from core.popt_core import PoPTCore
        src = inspect.getsource(PoPTCore._init_parts)       # __init__ runs _init_parts (abort on error, R44)
        self.assertLess(src.index('self.ui_events'), src.index('SQL_Database('))

    def test_close_stops_the_jobs(self):
        import inspect
        from core.popt_core import PoPTCore
        self.assertIn("step('ui jobs', self.ui_jobs.stop,", inspect.getsource(PoPTCore.close_popt))


if __name__ == '__main__':
    unittest.main()
