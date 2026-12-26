"""
R67 (GUI-2 hunt, KOORDINATION): a PoPTToplevel window that passes itself as owner of a query must reach the main
window's client. gui.guiToplevelBase.PoPTToplevel keeps the main window as '_root_win'; ui_access had four own
lists of root attributes and only the collector lookup knew '_root_win' - client_of found no client, every
converse.win_state of the converse window (StatePoller(self)) was refused with 'no connection to the core' and
the window never showed the converse. Now one list (ui_access.ROOT_ATTRS / owner_roots) for client, collector,
command waiters and mirror.
Real core side (LocalClient, UiEvents, JobRunner of tests/test_ui_port_s2_facade.fake_core), real TkUiCollector,
real converse facade (converse/converse_ui_port.py) over a converse stand-in; the window tests need a display.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

import converse.converse_ui_port  # noqa: F401  (registers converse.win_state; the core loads it at start)
from cfg.cfg_mirror import CfgMirror
from core.ui_port import LocalClient
from gui.converse_win.window import StatePoller
from gui.guiMain import ui_access
from gui.guiMain.ui_events_tk import TkUiCollector
from gui.guiToplevelBase import PoPTToplevel
from test_ui_port_s2_facade import fake_core


class _Converse:
    """ a running converse as converse_ui_port.collect reads it """
    engine = SimpleNamespace(snapshot=lambda: {'links': [], 'users': 3}, _clock=lambda: 42.0)

    @staticmethod
    def link_rows():
        return [{'name': 'md2xyz', 'state': 'up'}]

    @staticmethod
    def host_status():
        return {'listen': True}


def _main(core):
    """ the main window as the windows see it: client, collector, mirror """
    main = SimpleNamespace(style=None, toplevel_manager=None)
    main.ui_client = LocalClient(core, role='admin')
    main.ui_collector = TkUiCollector(main, core.ui_events)
    main.cfg_mirror = CfgMirror(cache=False)
    return main


def _drain(core, col, until, budget=5.0):
    end = time.time() + budget
    while time.time() < end and not until():
        core.ui_jobs.run_fast()
        core.ui_events.drain_owned()
        col.drain()
        time.sleep(0.01)


class TestOneListOfRoots(unittest.TestCase):
    """ every root attribute leads to the same client, collector, waiters and mirror """

    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.main = _main(self.core)
        self.addCleanup(self.main.ui_collector.close)

    def test_each_attribute(self):
        self.assertIn('_root_win', ui_access.ROOT_ATTRS)
        for attr in ui_access.ROOT_ATTRS:
            with self.subTest(attr=attr):
                owner = SimpleNamespace(**{attr: self.main})
                self.assertIs(ui_access.client_of(owner), self.main.ui_client)
                self.assertIs(ui_access._collector_of(owner), self.main.ui_collector)
                self.assertIs(ui_access.mirror_of(owner), self.main.cfg_mirror)

    def test_command_waiter_over_root_win(self):
        got = []
        owner = SimpleNamespace(_root_win=self.main)
        from core.ui_port import commands
        from unittest import mock
        with mock.patch.dict(commands.COMMANDS):
            commands.command('test.roots_cmd', role='viewer')(lambda core: None)
            job = ui_access.core_call_then(owner, 'test.roots_cmd', lambda *a: got.append(a))
            self.assertTrue(job)
            _drain(self.core, self.main.ui_collector, lambda: got)
        self.assertEqual(got, [(True, '')])

    def test_walks_end_at_the_holder_of_the_client(self):
        """ a tab whose _root_win is a window whose _root_win is the main window (beacon tracer in the MH window):
        client_of reaches the client from the window in between, the walks return the main window itself - with
        its collector (job waiters), mirror and toplevel manager """
        from gui.aprs import aprs_ui
        mid = SimpleNamespace(_root_win=self.main)
        tab = SimpleNamespace(_root_win=mid)
        self.assertIs(ui_access.client_of(mid), self.main.ui_client)
        self.assertIs(ui_access.main_of(mid), self.main)
        self.assertIsNone(ui_access.main_of(tab))           # two levels: a walk's work, not client_of's
        self.assertIs(aprs_ui.main_gui(tab), self.main)
        self.assertIs(aprs_ui.main_gui(mid), self.main)
        from gui.settings import core_link
        self.assertIs(core_link.owner_of(tab), self.main)
        self.assertIs(core_link.owner_of(mid), self.main)

    def test_owner_without_root_still_refused(self):
        """ counter-check: no way to a client stays 'no connection' (nothing silently sent elsewhere) """
        job, why = ui_access.core_query_try(SimpleNamespace(), 'converse.win_state', lambda *a: None)
        self.assertEqual((job, why), (0, 'no connection to the core'))


class TestConverseWindowOwner(unittest.TestCase):
    """ the converse window's StatePoller(self) on a real PoPTToplevel: converse.win_state answers """

    def setUp(self):
        try:
            self.tk_root = tk.Tk()
        except tk.TclError as ex:   # no display
            raise unittest.SkipTest(f'no display: {ex}')
        self.tk_root.withdraw()
        self.addCleanup(self.tk_root.destroy)
        self.core = fake_core()
        self.core.get_loConverse = lambda: _Converse()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.main = _main(self.core)
        self.main.main_win = self.tk_root
        self.addCleanup(self.main.ui_collector.close)
        self.win = PoPTToplevel(self.main, title='converse test')
        self.win.withdraw()

    def test_win_state_answers(self):
        poller = StatePoller(self.win)          # as gui/converse_win/window.py does
        self.assertIsNone(poller.get())         # asked now, the answer comes later
        _drain(self.core, self.main.ui_collector, lambda: poller.get() is not None)
        pic = poller.get()
        self.assertIsInstance(pic, dict)
        self.assertEqual(pic['rows'], [{'name': 'md2xyz', 'state': 'up'}])
        self.assertEqual(pic['snapshot']['users'], 3)
        self.assertEqual(pic['status'], {'listen': True})

    def test_counter_check_same_window_without_main_window_is_refused(self):
        """ the same window whose root has no client: still refused, the poller asks again later """
        self.win._root_win = SimpleNamespace(ui_collector=self.main.ui_collector)
        poller = StatePoller(self.win)
        self.assertIsNone(poller.get())
        _drain(self.core, self.main.ui_collector, lambda: False, budget=0.3)
        self.assertIsNone(poller.get())


if __name__ == '__main__':
    unittest.main()
