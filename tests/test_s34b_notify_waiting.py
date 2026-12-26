"""
S3.4b point 2 (PLAN_S3_4B_TAKT_OHNE_WARTEN): notify_waiting(n) - the core says that messages wait for the popup
(role admin, never over the network); the popup tasker asks notify.popup_take only then, at the start, after a
resync and at most every WAIT_MAX_S, not each second. A viewer never sees it (Core order 0, 386fbe794).
Calls MD<n>xxx.
"""
import cli  # noqa: F401  (test convention: import cli first)
import inspect
import unittest
from types import SimpleNamespace
from unittest import mock

from core.notify import popup
from core.ui_port.events import KINDS, UiEvents
from core.ui_port.roles import KIND_ROLE, NET_NEVER, may_receive


class TestNotifyWaitingRoles(unittest.TestCase):
    """ point 2 in the core: an event that names its role and never goes over the network """

    def test_kind_and_role(self):
        self.assertEqual(KINDS['notify_waiting'], ('n',))
        self.assertEqual(KIND_ROLE['notify_waiting'], 'admin')
        self.assertIn('notify_waiting', NET_NEVER)

    def test_viewer_sees_only_what_he_may(self):
        self.assertTrue(may_receive('admin', 'notify_waiting', 'local'))
        for role in ('viewer', 'operator'):
            self.assertFalse(may_receive(role, 'notify_waiting', 'local'), role)
        for role in ('viewer', 'operator', 'admin'):
            self.assertFalse(may_receive(role, 'notify_waiting', 'net'), role)

    def test_net_never_only_known_kinds(self):
        self.assertLessEqual(NET_NEVER, set(KIND_ROLE))

    def test_other_kinds_unchanged(self):
        self.assertTrue(may_receive('viewer', 'channel_changed', 'net'))
        self.assertTrue(may_receive('admin', 'prp', 'net'))
        self.assertFalse(may_receive('viewer', 'prp', 'local'))


class TestPopupPublishes(unittest.TestCase):

    def setUp(self):
        popup.reset()
        self.addCleanup(popup.reset)
        self.bus = UiEvents()
        self.got = {}

    def subscribe(self, key, **kw):
        self.got[key] = []
        return self.bus.subscribe(lambda kind, f: self.got[key].append((kind, dict(f))), name=key, **kw)

    def drain(self, *subs):
        for sub in subs:
            sub.drain(1.0, 100)

    def test_put_tells_the_window_and_admin_only(self):
        popup.set_events(self.bus)
        subs = [self.subscribe('tk'),                                            # the Tk collector: no client
                self.subscribe('admin', client='local1', role='admin', origin='local'),
                self.subscribe('viewer', client='local2', role='viewer', origin='local'),
                self.subscribe('net', client='net3', role='admin', origin='net')]
        popup.put('MD2ABC: link lost')
        self.drain(*subs)
        self.assertEqual(self.got['tk'], [('notify_waiting', {'n': 1})])
        self.assertEqual(self.got['admin'], [('notify_waiting', {'n': 1})])
        self.assertEqual((self.got['viewer'], self.got['net']), ([], []))

    def test_without_bus_nothing(self):
        popup.put('MD2ABC: link lost')                   # no bus set: no error, the message waits as before
        self.assertEqual(len(popup.take()), 1)

    def test_reset_forgets_the_bus(self):
        popup.set_events(self.bus)
        popup.reset()
        sub = self.subscribe('tk')
        popup.put('MD2ABC')
        self.drain(sub)
        self.assertEqual(self.got['tk'], [])

    def test_create_notify_hands_over_the_bus(self):
        from core import notify
        src = inspect.getsource(notify.create_notify)
        self.assertIn("popup.set_events(getattr(popt_core, 'ui_events', None))", src)


class TestPopupTasker(unittest.TestCase):
    """ point 2 in the GUI: the popup tasker asks only when told, else at most every WAIT_MAX_S """

    def setUp(self):
        from gui import guiNotifyPopup as gp
        self.gp = gp
        gp._busy.update(job=0, ticks=0, asked=None)
        self.addCleanup(gp._busy.update, job=0, ticks=0, asked=None)
        self.now = [1000.0]
        p = mock.patch.object(gp.time, 'monotonic', lambda: self.now[0])
        p.start()
        self.addCleanup(p.stop)
        self.sent = []
        self.job = 5

        def call_result(win, name, done, **args):
            self.sent.append(name)
            if self.job:
                done(True, '', {'items': []})
            return self.job, ''
        p = mock.patch.object(gp.core_link, 'call_result', call_result)
        p.start()
        self.addCleanup(p.stop)
        self.col = SimpleNamespace(notify_waiting=True)
        self.master = SimpleNamespace(ui_collector=self.col, main_win=None)

    def ticks(self, n, step=1.0):
        for _ in range(n):
            self.gp.tasker(self.master)
            self.now[0] += step

    def test_asks_once_at_start_then_waits(self):
        self.ticks(10)
        self.assertEqual(self.sent, ['notify.popup_take'])

    def test_event_asks_in_the_next_tick(self):
        self.ticks(3)
        self.col.notify_waiting = True                  # TkUiCollector._ev_notify_waiting
        self.ticks(3)
        self.assertEqual(len(self.sent), 2)

    def test_safety_net_after_wait_max(self):
        self.ticks(int(self.gp.WAIT_MAX_S) + 1)
        self.assertEqual(len(self.sent), 2)
        self.assertLessEqual(self.gp.WAIT_MAX_S, 30.0)

    def test_not_sent_asks_again(self):
        self.job = 0                                    # refused / no client: the flag stays
        self.ticks(2)
        self.assertEqual(len(self.sent), 2)
        self.assertTrue(self.col.notify_waiting)

    def test_without_collector_every_tick_as_before(self):
        self.master = SimpleNamespace(main_win=None)
        self.ticks(5)
        self.assertEqual(len(self.sent), 5)

    def test_stand_in_collector_every_tick(self):
        self.master = SimpleNamespace(ui_collector=mock.MagicMock(), main_win=None)
        self.ticks(3)
        self.assertEqual(len(self.sent), 3)


class TestCollectorFlag(unittest.TestCase):

    def test_event_and_resync_set_the_flag(self):
        from gui.guiMain.ui_events_tk import TkUiCollector
        bus = UiEvents()
        col = TkUiCollector(SimpleNamespace(), bus, name='test-s34b')
        self.addCleanup(col.close)
        self.assertTrue(col.notify_waiting)                         # at the start: ask once
        col.notify_waiting = False
        col.handle('notify_waiting', {'n': 2})
        self.assertTrue(col.notify_waiting)
        col.notify_waiting = False
        with self.assertLogs('PoPT', 'WARNING'):
            col.handle('resync', {'dropped': 4})
        self.assertTrue(col.notify_waiting)


if __name__ == '__main__':
    unittest.main()
