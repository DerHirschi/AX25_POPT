"""
S2 facade, area beacon (schedule/beacon_ui_port.py): rebuild the beacon tasks after the beacon settings.
Fake core, no Tk, no scheduler thread.
"""
import threading
import unittest
from unittest import mock

import schedule.beacon_ui_port  # noqa: F401  (registers its names)
from core.ui_port import COMMANDS, CommandRefused, LocalClient, NetSession
from test_ui_port_s2_facade import Rec, fake_core, tasker_round
from ui_port_area_check import AreaContract


class TestBeaconUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'schedule.beacon_ui_port'
    AREA = 'beacon'
    SAMPLE_ARGS = {'name': 'bake.txt'}             # beacon.file_preview (R58)

    def make_core(self):
        core = fake_core()
        core.reinit_beacon_task = mock.Mock()
        return core


class TestReinit(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.admin = LocalClient(self.core)
        self.rec = Rec()
        self.admin.subscribe(self.rec, kinds={'job_done'})

    def _run(self):
        self.admin.call('beacon.reinit')
        tasker_round(self.core)
        return [f for k, f in self.rec.got if k == 'job_done'][-1]

    def test_calls_the_core_in_the_tasker(self):
        seen = []
        self.core.reinit_beacon_task = lambda: seen.append(threading.current_thread())
        done = self._run()
        self.assertTrue(done['ok'], done)
        self.assertEqual(seen, [threading.current_thread()])        # core tasker, not the worker thread
        self.assertFalse(COMMANDS['beacon.reinit'].slow)

    def test_no_scheduler(self):
        done = self._run()                                          # fake_core has no reinit_beacon_task
        self.assertFalse(done['ok'])
        self.assertIn('no scheduler', done['error'])

    def test_roles(self):
        self.assertEqual(COMMANDS['beacon.reinit'].role, 'admin')
        with self.assertRaises(CommandRefused):
            LocalClient(self.core, role='operator').call('beacon.reinit')
        with self.assertRaises(CommandRefused):
            NetSession(self.core, 'operator').call('beacon.reinit')


if __name__ == '__main__':
    unittest.main()
