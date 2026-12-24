"""
S1 U0, wishes of DEV-Web (WEB>CORE-5): wait(timeout) for a collector thread (W1), 'resync' after an overflow (W2),
job id and tag in job_done (W3), catalogue KINDS with a warning for unknown kinds (W5).
"""
import threading
import time
import unittest
from unittest import mock

from cfg.log_helpers import Throttle
from core.ui_port import events as ev_mod
from core.ui_port.events import KINDS, UiEvents
from core.ui_port.jobs import JobRunner
from gui.guiMain.ui_events_tk import TkUiCollector
from tests.ui_tk_fakes import attach_window, tk_handler
from tests.log_assert import assert_no_logs
from tests.test_ui_port_u0 import FakeGui, Rec, in_thread


class TestWait(unittest.TestCase):

    def test_collector_thread_wakes_on_publish(self):
        events = UiEvents()
        rec = Rec()
        got = []
        ready = threading.Event()

        def collector():
            sub = events.subscribe(rec, name='web')
            ready.set()
            got.append(sub.wait(0.01))            # nothing yet
            got.append(sub.wait(5.0))
            got.append(sub.drain())
            got.append(sub.wait(0.01))            # drained: not ready any more
        th = threading.Thread(target=collector, name='web-pump')
        th.start()
        self.assertTrue(ready.wait(5))
        time.sleep(0.05)
        events.publish('sysmsg', text='x')
        th.join(5)
        self.assertEqual(got, [False, True, 1, False])
        self.assertEqual(rec.threads, [th])

    def test_coalesced_refresh_still_wakes(self):
        events = UiEvents()
        sub = events.subscribe(Rec(), name='web', owner=threading.main_thread())
        in_thread(lambda: events.publish('channel_changed', what='status'))
        self.assertTrue(sub.wait(0))


class TestResync(unittest.TestCase):

    def setUp(self):
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60))
        p.start()
        self.addCleanup(p.stop)

    def test_one_resync_after_the_queue_is_empty(self):
        events = UiEvents(maxlen=3)
        rec = Rec()
        sub = events.subscribe(rec, name='web')
        with self.assertLogs(ev_mod.logger, 'WARNING'):
            in_thread(lambda: [events.publish('sysmsg', text=str(i)) for i in range(10)])
        self.assertTrue(sub.wait(0))
        self.assertEqual(sub.drain(), 4)
        self.assertEqual([k for k, _ in rec.got], ['sysmsg', 'sysmsg', 'sysmsg', 'resync'])
        self.assertEqual(rec.got[-1][1], {'dropped': 7})
        self.assertEqual(sub.drain(), 0)                    # only once
        self.assertFalse(sub.wait(0))

    def test_resync_waits_for_the_budget(self):
        events = UiEvents(maxlen=3)
        rec = Rec()
        sub = events.subscribe(rec, name='web')
        with self.assertLogs(ev_mod.logger, 'WARNING'):
            in_thread(lambda: [events.publish('sysmsg', text=str(i)) for i in range(5)])
        sub.drain(max_n=2)
        self.assertNotIn('resync', [k for k, _ in rec.got])
        sub.drain()
        self.assertEqual(rec.got[-1], ('resync', {'dropped': 2}))

    def test_tk_collector_refreshes_on_resync(self):
        gui = FakeGui()
        tk_handler(gui)('resync', {'dropped': 3})
        self.assertEqual([c[0] for c in gui.calls], ['ch_status_update', 'conn_btn_update'])


class TestOrderAndCleanup(unittest.TestCase):
    """ GUI-2>CORE-1: order across threads, resync not left lying, unsubscribe at the end """

    def setUp(self):
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60))
        p.start()
        self.addCleanup(p.stop)

    def test_owner_event_queues_behind_older_ones(self):
        events = UiEvents()
        rec = Rec()
        events.subscribe(rec, name='tk')                    # owner: this thread
        in_thread(lambda: events.publish('alarm', name='dx', on=True))
        events.publish('alarm', name='dx', on=False)        # the owner switches it off afterwards
        self.assertEqual(rec.got, [])                       # not before the older one
        events.drain_owned()
        self.assertEqual([f['on'] for _, f in rec.got], [True, False])

    def test_owner_event_inline_when_nothing_waits(self):
        events = UiEvents()
        rec = Rec()
        events.subscribe(rec, name='tk')
        events.publish('alarm', name='dx', on=True)
        self.assertEqual(rec.got, [('alarm', {'name': 'dx', 'on': True})])

    def test_resync_after_exact_drain_is_not_left(self):
        events = UiEvents(maxlen=3)
        rec = Rec()
        sub = events.subscribe(rec, name='tk')
        with self.assertLogs(ev_mod.logger, 'WARNING'):
            in_thread(lambda: [events.publish('sysmsg', text=str(i)) for i in range(6)])
        self.assertEqual(sub.drain(max_n=3), 3)
        self.assertTrue(sub.wait(0))                        # only the resync waits: still something to do
        self.assertEqual(events.drain_owned(), 1)
        self.assertEqual(rec.got[-1], ('resync', {'dropped': 3}))
        self.assertFalse(sub.wait(0))

    def test_wait_wakes_for_a_resync_alone(self):
        events = UiEvents(maxlen=1)
        sub = events.subscribe(Rec(), name='web')
        with self.assertLogs(ev_mod.logger, 'WARNING'):
            in_thread(lambda: [events.publish('sysmsg', text=str(i)) for i in range(2)])
        sub.drain(max_n=1)
        self.assertTrue(sub.wait(0))

    def test_close_and_set_gui_none_unsubscribe_tk(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core.ui_events = UiEvents()
        attach_window(core, FakeGui())
        self.assertEqual(len(core.ui_events.subscribers()), 1)
        core._unsubscribe_tk()
        self.assertEqual(core.ui_events.subscribers(), ())
        core._unsubscribe_tk()                              # twice is harmless
        attach_window(core, FakeGui())
        core._gui = None
        with mock.patch('core.popt_core.logger'):
            core.set_gui(None)
        self.assertEqual(core.ui_events.subscribers(), ())

    def test_close_popt_unsubscribes(self):
        import inspect
        from core.popt_core import PoPTCore
        src = inspect.getsource(PoPTCore.close_popt)
        self.assertLess(src.index('self.ui_jobs.stop,'), src.index('self._unsubscribe_tk)'))


class TestAisChanged(unittest.TestCase):
    """ S1 U7, popt_core part: after a new APRS-IS object the monitor window hears 'aprs_ais_changed' """

    def test_popt_core_publishes_instead_of_calling(self):
        import inspect
        from core.popt_core import PoPTCore
        src = inspect.getsource(PoPTCore)
        self.assertIn("self.ui_events.publish('aprs_ais_changed')", src)
        self.assertNotIn('set_ais_obj()', src)


class TestJobIds(unittest.TestCase):

    def test_id_and_tag_in_job_done(self):
        events = UiEvents()
        rec = Rec()
        events.subscribe(rec, name='web')
        jobs = JobRunner(events)
        self.addCleanup(jobs.stop, 2.0)
        a = jobs.submit('q:tab1', lambda: None, tag='tab1')
        b = jobs.submit('q:tab2', lambda: None, tag='tab2')
        self.assertEqual((a, b), (1, 2))
        self.assertEqual(jobs.submit('q:tab1', lambda: None), 0)      # same name still waiting
        jobs.run_fast()
        done = [f for k, f in rec.got if k == 'job_done']
        self.assertEqual([(f['id'], f['tag'], f['name']) for f in done], [(1, 'tab1', 'q:tab1'), (2, 'tab2', 'q:tab2')])

    def test_slow_job_carries_id(self):
        events = UiEvents()
        rec = Rec()
        events.subscribe(rec, name='t', owner=threading.main_thread())
        jobs = JobRunner(events)
        self.addCleanup(jobs.stop, 2.0)
        job_id = jobs.submit('db', lambda: None, slow=True, tag=('sess', 4))
        end = time.monotonic() + 5
        while time.monotonic() < end and not rec.got:
            events.drain_owned()
            time.sleep(0.01)
        self.assertEqual(rec.got[0][1]['id'], job_id)
        self.assertEqual(rec.got[0][1]['tag'], ('sess', 4))


class TestKinds(unittest.TestCase):

    def setUp(self):
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60))
        p.start()
        self.addCleanup(p.stop)

    def test_unknown_kind_warns_once_and_is_still_delivered(self):
        events = UiEvents()
        rec = Rec()
        events.subscribe(rec)
        with self.assertLogs(ev_mod.logger, 'WARNING') as cm:
            events.publish('no_such_kind_u0b', x=1)
            events.publish('no_such_kind_u0b', x=2)
        self.assertEqual(len(cm.output), 1)
        self.assertIn('not in core/ui_port/events.KINDS', cm.output[0])
        self.assertEqual(len(rec.got), 2)

    def test_known_kinds_are_quiet(self):
        events = UiEvents()
        with assert_no_logs(self, ev_mod.logger, 'WARNING'):
            for kind in KINDS:
                events.publish(kind)

    def test_field_named_kind(self):
        events = UiEvents()
        rec = Rec()
        events.subscribe(rec)
        self.assertEqual(events.publish('prp', kind='init', uid='u1'), 1)
        self.assertEqual(rec.got, [('prp', {'kind': 'init', 'uid': 'u1'})])

    def test_prp(self):
        gui = FakeGui()
        ad = tk_handler(gui)
        ad('prp', {'kind': 'init', 'uid': 'u1'})
        ad('prp', {'kind': 'remote_mon', 'uid': 'u1', 'data': {'to': 'MD1ABC'}})
        ad('prp', {'kind': 'response', 'uid': 'u1', 'data': 'ok'})
        self.assertEqual(gui.calls, [('init_popt_remote', ('u1',), {}),
                                     ('remote_monitor_update_gui', ({'to': 'MD1ABC'}, 'u1'), {}),
                                     ('prp_response_update', ('ok', 'u1'), {})])
        with self.assertRaises(ValueError):
            ad('prp', {'kind': 'nope', 'uid': 'u1'})

    def test_tk_collector_maps_every_kind(self):
        for kind in KINDS:
            self.assertTrue(hasattr(TkUiCollector, '_ev_' + kind), kind)

    def test_coalesce_kinds_are_in_the_catalogue(self):
        for kind, field in ev_mod.COALESCE.items():
            self.assertIn(kind, KINDS)
            if field:
                self.assertIn(field, KINDS[kind])


if __name__ == '__main__':
    unittest.main()
