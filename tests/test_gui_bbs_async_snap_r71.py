"""PRIO 98 (R71, KOORDINATION): the forward window reads bbs.fwd_q_state and bbs.fwd_queue without waiting in the
Tk thread (gui/bbs_gui/bbs_async_snap.AsyncSnap: query_async when the version changed, the last answer meanwhile)
and sends bbs.fwd_queue_load over call_async (call_soon). The 200-ms smoke counted them as synchronous waits.
Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import time
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.bbs_gui import bbs_async_snap as bas
from tests.display_ok import display_ok

UA = 'gui.bbs_gui.bbs_async_snap.ui_access'


class Ui:
    """ the ui_access functions AsyncSnap uses, with a version and tickets the test sets """
    def __init__(self):
        self.version, self.asked, self.cancelled, self.done = 1, [], [], {}
        self.held, self.old_way = 'held', []
        self._n = 0

    def patches(self, ok=True):
        return [mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: ok),
                mock.patch('gui.bbs_gui.bbs_async_snap.snapshot_version', lambda _o, _n: self.version),
                mock.patch(UA + '.core_query_async', self.ask),
                mock.patch(UA + '.core_query_cancel', lambda _o, t: self.cancelled.append(t)),
                mock.patch(UA + '.held_snapshot', lambda _o, _n: self.held),
                mock.patch(UA + '.snapshot', lambda _o, n: self.old_way.append(n) or 'old')]

    def ask(self, _owner, name, done, **_args):
        self._n += 1
        self.asked.append(name)
        self.done[self._n] = done
        return self._n


class TestAsyncSnap(unittest.TestCase):
    def setUp(self):
        self.ui = Ui()

    def run_with(self, ok=True):
        for p in self.ui.patches(ok):
            p.start()
            self.addCleanup(p.stop)

    def test_asks_once_per_version_and_gives_the_last_answer(self):
        self.run_with()
        snap = bas.AsyncSnap('owner', 'bbs.fwd_q_state')
        self.assertEqual(snap.get(), 'held')                    # before the first answer: as read last
        self.assertEqual(snap.get(), 'held')
        self.assertEqual(self.ui.asked, ['bbs.fwd_q_state'])    # one ticket at a time
        self.ui.done[1](True, '', {'ports': {}})
        self.assertEqual(snap.get(), {'ports': {}})
        self.assertEqual(len(self.ui.asked), 1)                 # same version: not asked again
        self.ui.version = 2
        self.assertEqual(snap.get(), {'ports': {}})             # the old answer while the new one is on its way
        self.assertEqual(len(self.ui.asked), 2)
        self.ui.done[2](False, 'refused', None)
        self.assertEqual(snap.get(), {'ports': {}})             # a refusal keeps the last answer ...
        self.assertEqual(len(self.ui.asked), 3)                 # ... and asks again
        self.assertEqual(self.ui.old_way, [])

    def test_close_cancels_and_drops_a_late_answer(self):
        self.run_with()
        snap = bas.AsyncSnap('owner', 'bbs.fwd_queue')
        snap.get()
        snap.close()
        self.assertEqual(self.ui.cancelled, [1])
        self.ui.done[1](True, '', {'rows': []})
        self.assertIsNone(snap.get())
        self.assertEqual(len(self.ui.asked), 1)

    def test_stand_in_reads_the_old_way(self):
        self.run_with(ok=False)
        snap = bas.AsyncSnap('owner', 'bbs.fwd_q_state')
        self.assertEqual(snap.get(), 'old')
        self.assertEqual((self.ui.asked, self.ui.old_way), ([], ['bbs.fwd_q_state']))

    def test_call_soon(self):
        with mock.patch(UA + '.client_of', return_value=object()), \
                mock.patch(UA + '.call_async_try', return_value=7) as fast, \
                mock.patch(UA + '.core_call') as slow:
            self.assertEqual(bas.call_soon('owner', 'bbs.fwd_queue_load', active_only=True), 7)
        self.assertEqual(fast.call_args[0][2:], ('bbs.fwd_queue_load', {'active_only': True}, None))
        slow.assert_not_called()
        with mock.patch(UA + '.client_of', return_value=object()), \
                mock.patch(UA + '.call_async_try', return_value=0), \
                mock.patch(UA + '.core_call', return_value=3) as slow:
            self.assertEqual(bas.call_soon('owner', 'bbs.fwd_queue_load', active_only=False), 3)
        slow.assert_called_once_with('owner', 'bbs.fwd_queue_load', active_only=False)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindowWithoutWaiting(unittest.TestCase):
    """ the real window over the real facade and a real collector: no synchronous read of the two snapshots,
        no synchronous fwd_queue_load - and the rows still arrive """

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from bbs_facade_world import FacadeWorld
        from cfg.popt_config import POPT_CFG
        from gui.guiMain.ui_events_tk import TkUiCollector
        import bbs.bbs_ui_port  # noqa: F401  (the forward window facade)
        bbs = mock.MagicMock()
        bbs.get_fwdPort_vars.return_value = {}
        bbs.get_bbsQ_vars.return_value = {}
        bbs.get_active_fwd_q_tab.return_value = [
            (7, 'BID7', 'MD2ABC', 'MD1BBS', 'MD3ABC', 'MD4BBS', 'MD4BBS', 'P', 'Test', 100, 'F', None)]
        self.world = FacadeWorld(self, bbs, role='admin')
        self.col = TkUiCollector(NS(), self.world.core.ui_events)
        self.addCleanup(self.col.close)
        self.root_win = mock.MagicMock(main_win=self.root, style=None, ui_client=self.world.client,
                                       ui_collector=self.col)
        self.root_win.guiIcon.get_conn_typ_icon_16.return_value = {}
        self.root_win.guiIcon.get_fwd_q_icon_16.return_value = {}
        self.sync = []
        client = self.world.client
        query0, call0 = client.query, client.call
        client.query = lambda name, *a, **k: self.sync.append(name) or query0(name, *a, **k)
        client.call = lambda name, *a, **k: self.sync.append(name) or call0(name, *a, **k)
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 0),
                      mock.patch('tests.bbs_fwdq_window.FwdQWindow.tasker', lambda _self: None),
                      mock.patch('tests.bbs_fwdq_window.FwdQWindow._update_conn_his', lambda _self: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_rows_arrive_without_a_sync_wait(self):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        win = BBS_fwd_Q(self.root_win)
        self.addCleanup(lambda: win.winfo_exists() and win._close())
        end = time.time() + 5
        win._update_fwdQ_tree(force_update=True)
        while time.time() < end and not win._tree.get_children():
            self.world.pump()
            self.col.drain()
            win._update_fwdQ_tree()
            win._state()
            win.update()
            time.sleep(0.01)
        self.assertEqual([win._tree.item(i, 'values')[1] for i in win._tree.get_children()], ['BID7'])
        names = ('bbs.fwd_q_state', 'bbs.fwd_queue', 'bbs.fwd_queue_load')
        self.assertEqual([n for n in self.sync if n in names], [])


if __name__ == '__main__':
    unittest.main()
