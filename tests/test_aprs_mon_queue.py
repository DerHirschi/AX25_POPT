"""APRS monitor window: IGate/digi tree updates from the RX threads go through the monitor's
tasker queue (T2). The window itself is not built; only the queue logic is used."""
import unittest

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
        self.mon._map_widget = None
        self.mon._igate_mon_cl = _Tab()
        self.mon._digi_mon_cl = _Tab()
        self._init_queues()

    def _init_queues(self):
        self.mon._tasker_q = []
        self.mon._tasker_q_prio = []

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


if __name__ == '__main__':
    unittest.main()
