"""GUI-204 / N174 R4: with GUI the core tasker knows its thread (the Tk main thread) before the first round.
Before, ui_tasker_thread was set only by the first ui_task(): a GUI query in the start phase waited for the tasker,
which is the same thread, and ran into its 0.5 s timeout (QueryTimeout 'port_calls', 'channel' at every start).
Counter check: on the old core_tasker.py test_query_before_first_round_answers_at_once raises QueryTimeout."""
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.core_tasker import PoPTCoreTasker
from core.ui_port import queries
from log_assert import assert_no_logs
from test_ui_port_s2_facade import Conn, fake_core, rq


class TestGuiTaskerThread(unittest.TestCase):

    def test_gui_tasker_sets_its_thread(self):
        handler = mock.Mock(is_running=True, ui_tasker_thread=None)
        PoPTCoreTasker(handler, gui_app=True)
        self.assertIs(handler.ui_tasker_thread, threading.current_thread())

    def test_headless_leaves_it_to_its_own_thread(self):
        handler = mock.Mock(is_running=True, ui_tasker_thread=None)
        with mock.patch.object(PoPTCoreTasker, '_init_PH_tasker') as start:
            PoPTCoreTasker(handler, gui_app=False)
        start.assert_called_once_with()
        self.assertIsNone(handler.ui_tasker_thread)     # set by ui_task() in the core_tasker thread

    def test_query_before_first_round_answers_at_once(self):
        core = fake_core({3: Conn(3)})
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.is_running = True
        PoPTCoreTasker(core, gui_app=True)              # no round has run, ui_jobs never run here
        t0 = time.monotonic()
        with mock.patch.object(queries, 'JOB_WAIT_S', 0.3), assert_no_logs(self, 'PoPT', level='WARNING'):
            row = rq(core, 'viewer', 'channel', {'ch_id': 3})
        self.assertLess(time.monotonic() - t0, 0.25)
        self.assertEqual(row['to_call'], 'MD2ABC')

    def test_other_thread_still_waits_for_the_round(self):
        """ only the tasker's own thread answers inline; any other thread still goes through the job queue """
        core = fake_core({3: Conn(3)})
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.is_running = True
        PoPTCoreTasker(core, gui_app=True)
        box = {}

        def other():
            try:
                rq(core, 'viewer', 'channel', {'ch_id': 3})
            except queries.QueryTimeout as ex:
                box['ex'] = ex
        with mock.patch.object(queries, 'JOB_WAIT_S', 0.05):
            th = threading.Thread(target=other)
            th.start()
            th.join(2)
        self.assertIsInstance(box.get('ex'), queries.QueryTimeout)


if __name__ == '__main__':
    unittest.main()
