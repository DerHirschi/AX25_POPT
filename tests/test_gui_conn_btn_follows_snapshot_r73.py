"""
R73 (live, .90): a connection over "Local (internal)" to the own node - the main window's button stayed green on
"Connect", red "Disconnect" only after a channel switch. connection_manager sends channel_changed(what='buttons');
the window draws the button from the published 'channels' snapshot (channel_snap). The event reached the window
before the core tasker built the snapshot again, and nothing came after it: the button kept the old state.
Now a new version of 'channels' (snapshot_changed) draws the button and the channel display again
(ui_events_tk.SNAPSHOT_METHODS). Real bus, snapshots, LocalClient and Tk collector; the window's real
conn_btn_update(_task) on a Tk-free window. Calls MD<n>xxx.
"""
import cli  # noqa: F401  (test convention: import cli first)
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.client import LocalClient
from gui.guiMain.guiMain import PoPT_GUI_Main
from gui.guiMain.ui_events_tk import SNAPSHOT_METHODS, TkUiCollector
from test_ui_port_s2_facade import Conn, fake_core


class Btn:
    def __init__(self):
        self.cfg = {'bg': 'green', 'text': 'Connect'}

    def cget(self, key):
        return self.cfg.get(key)

    def configure(self, **kw):
        self.cfg.update({k: v for k, v in kw.items() if k in ('bg', 'text')})


class Tasker:
    """ the GUI tasker: queued tasks run in its next round, a task queued twice runs once """
    def __init__(self):
        self.q = []

    def add_tasker_q(self, fnc, arg=None, prio=True):
        if fnc not in self.q:
            self.q.append(fnc)

    def round(self):
        q, self.q = self.q, []
        for fnc in q:
            fnc()


class TestConnButtonFollowsSnapshot(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop)
        self.btn = Btn()
        self.tasker = Tasker()
        win = SimpleNamespace(ui_client=LocalClient(self.core), channel_index=1, _conn_btn=self.btn,
                              _GuiTasker=self.tasker, chBtn_frame=SimpleNamespace(ch_btn_status_update=mock.Mock()),
                              disco_conn=object(), toplevel_manager=SimpleNamespace(open_new_conn_win=object()),
                              on_channel_status_change=mock.Mock())
        for name in ('conn_btn_update', 'conn_btn_update_task', 'ch_status_update', 'ch_status_update_task'):
            setattr(win, name, types.MethodType(getattr(PoPT_GUI_Main, name), win))
        self.win = win
        self.addCleanup(win.ui_client.close)
        self.col = TkUiCollector(win, self.core.ui_events, name='tk')
        self.addCleanup(self.col.close)
        self.core_round()               # the first snapshots
        self.tk_round()

    def core_round(self):
        """ PoPTCore.ui_task: the core's own subscriptions (the snapshot builder), then the snapshots """
        self.core.ui_events.drain_owned(skip=(self.col.sub,))
        self.core.ui_snapshots.refresh()

    def tk_round(self):
        """ the Tk thread: its collector drains, then the GUI tasker runs what was queued """
        self.col.sub.drain()
        self.tasker.round()

    def state(self):
        return self.btn.cfg['bg'], self.btn.cfg['text']

    def test_connect_and_disconnect_event_before_the_snapshot(self):
        self.assertEqual(self.state(), ('green', 'Connect'))
        self.core.conns[1] = Conn(1, 'MD2NOD')                       # the local link comes up in this round
        self.core.ui_events.publish('channel_changed', what='buttons')
        self.tk_round()                                              # before the core built the snapshot
        self.assertEqual(self.state(), ('green', 'Connect'))         # what it sees: still no connection
        self.core_round()                                            # 'channels' new: snapshot_changed
        self.tk_round()
        self.assertEqual(self.state(), ('red', 'Disconnect'))
        del self.core.conns[1]
        self.core.ui_events.publish('channel_changed', what='buttons')
        self.tk_round()
        self.core_round()
        self.tk_round()
        self.assertEqual(self.state(), ('green', 'Connect'))
        self.assertGreater(self.win.chBtn_frame.ch_btn_status_update.call_count, 0)     # the channel buttons too

    def test_no_redraw_without_a_change(self):
        self.win.chBtn_frame.ch_btn_status_update.reset_mock()
        for _ in range(3):
            self.core_round()
            self.tk_round()
        self.win.chBtn_frame.ch_btn_status_update.assert_not_called()     # same value: no new version

    def test_methods_exist_on_the_window(self):
        for methods in SNAPSHOT_METHODS.values():
            for name in methods:
                self.assertTrue(callable(getattr(PoPT_GUI_Main, name, None)), name)



class TestWindowNotBuilt(unittest.TestCase):
    """ R73 full run (test_gui_core_boot): snapshot_changed('channels') reached a main window without its GUI
    tasker yet (built after the collector, or a half window of a test): AttributeError logged by the bus. The
    window now queues nothing then; the next event after its tasker draws it """
    def test_no_tasker_no_error(self):
        from log_assert import assert_no_logs
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop)
        win = PoPT_GUI_Main.__new__(PoPT_GUI_Main)
        col = TkUiCollector(win, core.ui_events, name='tk')
        self.addCleanup(col.close)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            col.handle('snapshot_changed', {'name': 'channels', 'version': 2})
            col.handle('channel_changed', {'what': 'buttons'})
            col.handle('channel_changed', {'what': 'status'})
        queued = []
        win._GuiTasker = SimpleNamespace(add_tasker_q=lambda fnc, *a, **k: queued.append(fnc.__name__))
        col.handle('snapshot_changed', {'name': 'channels', 'version': 3})
        self.assertEqual(queued, ['conn_btn_update_task', 'ch_status_update_task'])


if __name__ == '__main__':
    unittest.main()
