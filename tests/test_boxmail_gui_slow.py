"""R62 (KOORDINATION>BBS, R62 overall run): the box mail page on the real way - LocalClient over the fake core of
the S2 facade tests (bbs_facade_world), the handlers of core/boxmail/boxmail_ui_port.py over a real hub and store,
their slow queries run by the job runner, job_done.result reaching the page through the real TkUiCollector.
The first R62b page asked boxmail.boxes / list / read through its own helper: the static check of
test_gui_slow_query_async could not see the way. Now each read goes through ui_access.core_query_then, and here
the page shows the box, the list and the mail. Needs a display (xvfb). Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import core.boxmail.boxmail_ui_port  # noqa: F401  (registers the boxmail.* names)
from core.boxmail import hub as hub_mod
from core.boxmail.store import BoxMailStore
from core.ui_port.queries import QUERIES
from log_assert import assert_no_logs
from test_boxmail_core import ROWS, popt_list, popt_read
from test_boxmail_gui import TR, FakeConn

REAL = {n: q for n, q in QUERIES.items() if n.startswith('boxmail.')}    # taken now: other tests drop them


class TestSlowWay(unittest.TestCase):
    def setUp(self):
        # only the boxmail.* names other tests dropped come back, and only they go again: patch.dict would restore
        # the whole table at the end and drop every name registered meanwhile - bbs_facade_world below imports
        # bbs.bbs_ui_port for the first time in a run, and its bbs.attach_* stayed missing for later tests (R71
        # full run block 27: test_gui_received_files_model red after this module)
        added = [n for n in REAL if n not in QUERIES]
        QUERIES.update({n: REAL[n] for n in added})
        self.addCleanup(lambda: [QUERIES.pop(n, None) for n in added if QUERIES.get(n) is REAL[n]])
        self.assertTrue(all(q.slow for q in REAL.values()) and len(REAL) == 3, sorted(REAL))
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.store = BoxMailStore(os.path.join(self.dir, 'MD1USR', 'boxmail'))
        self.hub = hub_mod.BoxMailHub(enabled=lambda: True,
                                      store_for=lambda own: self.store if own == 'MD1USR' else None)
        hub_mod.attach(None, self.hub)
        self.addCleanup(hub_mod.detach)
        for name, value in (('CFG_data_path', self.dir), ('CFG_usertxt_path', '')):
            patch = mock.patch.object(hub_mod, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        conn = FakeConn()
        for kind, data in (('RX', popt_list(ROWS)), ('TX', 'R 12\r'), ('RX', popt_read(12))):
            hub_mod.boxmail_tap(conn, kind, data.encode('CP437'))
            hub_mod.tick()
        self.hub.observer._clock = lambda: 1e12        # end marker settled
        hub_mod.tick()

        from bbs_facade_world import FacadeWorld
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.world = FacadeWorld(self, mock.Mock())
        self.col = TkUiCollector(NS(), self.world.core.ui_events)
        self.addCleanup(self.col.close)
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.addCleanup(self.tk.destroy)
        self.tk.withdraw()
        from gui.boxmail.view import BoxMailView, PortSource
        self.assertIs(BoxMailView.SOURCE, PortSource)
        self.root_ns = NS(channel_index=1, ui_client=self.world.client, ui_collector=self.col)
        self.view = BoxMailView(self.tk, self.root_ns, TR)
        self.view.pack(fill='both', expand=True)

    def pump(self, until, rounds=20):
        for _ in range(rounds):
            self.view._next_list = 0.0                  # the test does not wait POLL_S
            self.view.tasker()
            self.world.pump()
            self.col.drain()
            self.tk.update_idletasks()
            if until():
                return
        self.fail('no answer of the core')

    def test_box_list_and_mail_shown(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.pump(lambda: self.view._tree.get_children())
            self.assertEqual(self.view._box, ('MD1USR', 'MD1BBS'))       # boxmail.boxes filled the combobox
            self.assertEqual(self.view._tree.get_children(), ('123456', '12', '11'))   # boxmail.list
            self.view._tree.selection_set('12')
            self.view._update_buttons()
            self.view._on_double()                      # stored: boxmail.read, nothing sent
            self.pump(lambda: self.view._read_win is not None)
        win = self.view._read_win
        self.assertTrue(win.winfo_exists())
        self.assertIn('second line', win._text.get('1.0', 'end'))

    def test_without_collector_nothing_is_shown_and_nothing_breaks(self):
        self.root_ns.ui_collector = None                # no result subscription: refused, done(False)
        self.view.tasker()
        self.tk.update_idletasks()
        self.assertEqual(self.view._tree.get_children(), ())
        self.assertEqual(self.view._asking, 0)


if __name__ == '__main__':
    unittest.main()
