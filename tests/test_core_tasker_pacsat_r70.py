"""R70 N181 (B-0567, KOORDINATION): the core tasker starts the PACSAT worker about every 10 s (pb_rx.start_service),
so an own PACSAT server also starts on a channel where no PACSAT frame was heard; pacsat.delete_received from the
net only with gui.remote_system (net_admin REMOTE_SYSTEM).
Counter checks: without _10sec_task in popt_core_task test_every_10_s fails; without the REMOTE_SYSTEM line
test_delete_received_needs_the_switch fails."""
import sys
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.core_tasker import PoPTCoreTasker


class _Handler:
    is_running = True


def _tasker():
    tasker = PoPTCoreTasker(_Handler(), gui_app=True)      # no own thread
    for name in ('_prio_task', '_05sec_task', '_1sec_task', '_2sec_task', '_30sec_task'):
        setattr(tasker, name, lambda: False)
    return tasker


class TestPacsatTask(unittest.TestCase):
    def test_every_10_s(self):
        t = _tasker()
        calls = []
        t._pacsat_task = lambda: calls.append(1)
        t.popt_core_task()
        self.assertEqual(calls, [])                          # not at once
        t._task_timer_10sec = time.monotonic() - 1
        t.popt_core_task()
        self.assertEqual(calls, [1])
        t.popt_core_task()
        self.assertEqual(calls, [1])                         # the next in 10 s
        self.assertGreater(t._task_timer_10sec, time.monotonic() + 9)

    def test_calls_start_service_with_the_handler(self):
        t = _tasker()
        seen = []
        import ax25.ax25_ft.pacsat.pb_rx as pb_rx
        with mock.patch.object(pb_rx, 'start_service', lambda h: seen.append(h) or True):
            t._pacsat_task()
        self.assertEqual(seen, [t._popt_handler])

    def test_without_pacsat_nothing(self):
        t = _tasker()
        with mock.patch.dict(sys.modules, {'ax25.ax25_ft.pacsat.pb_rx': None}):
            self.assertIsNone(t._pacsat_task())

    def test_switches_off_nothing_starts(self):
        import ax25.ax25_ft.pacsat.pb_rx as pb_rx
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', lambda: {}), \
                mock.patch.object(pb_rx, 'rx_worker', side_effect=AssertionError('started')):
            _tasker()._pacsat_task()


class TestNetAdmin(unittest.TestCase):
    def test_delete_received_needs_the_switch(self):
        from core.ui_port import net_admin
        import ax25.ax25_ft.pacsat.pb_ui_port  # noqa: F401  (registers pacsat.*)
        from core.ui_port.commands import COMMANDS
        for name, args in (('pacsat.delete_received', {'call': 'MD1ABC', 'name': 'x'}),
                           ('pacsat.out_add', {'path': '/tmp/x'})):
            with self.subTest(name=name):
                self.assertIn(name, net_admin.REMOTE_SYSTEM)
                with mock.patch.object(net_admin, 'remote_system_on', lambda: False):
                    self.assertIn('remote system', net_admin.refusal(COMMANDS[name], 'net', 'admin', args))
                with mock.patch.object(net_admin, 'remote_system_on', lambda: True):
                    self.assertEqual(net_admin.refusal(COMMANDS[name], 'net', 'admin', args, probe=True), '')
        for name in ('pacsat.forget', 'pacsat.request_now', 'pacsat.out_remove'):
            with self.subTest(name=name):
                self.assertNotIn(name, net_admin.REMOTE_SYSTEM | net_admin.CORE_ONLY)


if __name__ == '__main__':
    unittest.main()
