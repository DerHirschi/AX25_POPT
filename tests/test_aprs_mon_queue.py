"""APRS monitor window: IGate/digi tree updates from the RX threads go through the monitor's
tasker queue (T2). The window itself is not built; only the queue logic is used."""
import unittest
from collections import deque

from cfg.constant import APRS_MAX_TREE_ITEMS
from log_capture import LogCapture

from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor


class _Tab:
    def __init__(self):
        self.packs = []

    def igate_tree_update(self, pack):
        self.packs.append(pack)

    def digi_tree_update(self, pack):
        self.packs.append(pack)


class TestMonitorTreeUpdatesQueued(unittest.TestCase):

    def setUp(self):
        self.mon = AISmonitor.__new__(AISmonitor)
        self.mon._quit = False
        self.mon._withdrawn = False
        self.mon._10_sec_task_timer = float('inf')
        self.mon._1_sec_task_timer = float('inf')
        self.mon._map_widget = None
        self.mon._igate_mon_cl = _Tab()
        self.mon._digi_mon_cl = _Tab()
        from gui.aprs.guiAPRS_Monitor.mon_text import MonTextQueue
        self.mon._mon_text = MonTextQueue(lambda packs, done: (0, 'no core'), lambda texts: None)
        self._init_queues()

    def _init_queues(self):
        self.mon._tasker_q = deque(maxlen=APRS_MAX_TREE_ITEMS)
        self.mon._tasker_q_prio = deque(maxlen=APRS_MAX_TREE_ITEMS)
        self.mon._tasker_q_init = deque()
        self.mon._tasker_q_dropped = 0
        self.mon._tasker_q_drop_log_time = 0.0

    def test_no_tab_access_in_caller_thread(self):
        self.mon.igate_tree_update({'from': 'MD1AAA'})
        self.mon.digi_tree_update({'from': 'MD2BBB'})
        self.assertEqual(self.mon._igate_mon_cl.packs, [])
        self.assertEqual(self.mon._digi_mon_cl.packs, [])
        self.assertEqual(len(self.mon._tasker_q_prio), 2)

    def test_tasker_runs_updates(self):
        self.mon.igate_tree_update({'from': 'MD1AAA'})
        self.mon.digi_tree_update({'from': 'MD2BBB'})
        self.assertTrue(self.mon.tasker())
        self.assertEqual(self.mon._igate_mon_cl.packs, [{'from': 'MD1AAA'}])
        self.assertEqual(self.mon._digi_mon_cl.packs, [{'from': 'MD2BBB'}])

    def test_hidden_window_does_not_run_updates(self):
        self.mon._withdrawn = True
        self.mon.igate_tree_update({'from': 'MD1AAA'})
        self.assertFalse(self.mon.tasker())
        self.assertEqual(self.mon._igate_mon_cl.packs, [])


    def test_queue_bounded_while_hidden(self):
        # W6: nothing runs while hidden, the queue keeps only the newest entries
        self.mon._withdrawn = True
        with LogCapture() as logs:
            for n in range(APRS_MAX_TREE_ITEMS + 50):
                self.mon.igate_tree_update({'n': n})
        self.assertEqual(len(self.mon._tasker_q_prio), APRS_MAX_TREE_ITEMS)
        self.assertEqual(self.mon._tasker_q_prio[0][1], {'n': 50})
        # R47 A3: hidden is like paused - counted, no warning (reported once when shown again, lift)
        self.assertEqual(len([r for r in logs.records if 'Warteschlange voll' in r.getMessage()]), 0)
        self.assertEqual(self.mon._tasker_q_dropped, 50)
        self.mon._withdrawn = False
        while self.mon._tasker_q_prio:
            self.mon.tasker()
        self.assertEqual(self.mon._igate_mon_cl.packs[-1], {'n': APRS_MAX_TREE_ITEMS + 49})

    def test_order_kept(self):
        for n in range(30):
            self.mon.digi_tree_update({'n': n})
        self.mon.tasker()
        self.mon.tasker()
        self.assertEqual(self.mon._digi_mon_cl.packs, [{'n': n} for n in range(30)])


if __name__ == '__main__':
    unittest.main()
