"""
Testwache PRIO 147, Tk times of the GUI models at x1 and x20 (coordination 28.12., user goal "free of lags"):
under 1 s from the window's start to its first picture (built and drawn: root.update), under 100 ms for one Tk call
(a refresh of the MH window, a new sort of the User-DB overview). Real windows on the stand-in main window of
test_gui_userdb_mh_fit (facade over a fake core, queries inline), data from tw_bloat_p147. The times are printed;
the bounds are the user's goal. Calls MD<n>xxx.
"""
import cli  # noqa: F401
import os
import time
import tkinter as tk
import unittest
from datetime import datetime
from unittest import mock

import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401
import ax25.ax25_util.mh_ui_port  # noqa: F401
import tw_bloat_p147 as bl
from cfg_tmpdir import TmpDataDirMixin
from test_gui_userdb_mh_fit import _NoTiles, root_win
from test_tw_load_mh_p147 import note

FIRST_PICTURE_S = 1.0
TK_CALL_S = 0.100
TK_FACTORS = (1, 20)


def real_mh(n):
    """ the MH of the core (ax25Statistics.MH) holding the live-form entries of tw_bloat_p147 """
    import time as _t
    from types import SimpleNamespace
    from ax25.ax25_util import ax25Statistics
    mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
    src = bl.mh_list(n)
    now = datetime.now()
    mh._MH_db = {}
    for port_id, db in src._MH_db.items():
        for c, e in db.items():
            e.last_seen = now
            mh._MH_db.setdefault(port_id, {})[c] = e
    mh._own_bases = (_t.monotonic() + 3600, frozenset({'MD1OWN'}))
    return mh


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TkTimes(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        p = mock.patch.object(mv, 'shared_cache', lambda: _NoTiles())
        p.start()
        self.addCleanup(p.stop)

    def env(self, factor):
        from UserDB.UserDBmain import UserDB  # noqa: F401
        udb = bl.userdb(bl.BASE['userdb'] * factor)
        mh = real_mh(bl.BASE['mh'] * factor)
        rw = root_win(self.root, udb, mh)
        rw.facade_core.get_mh = lambda: mh
        rw.get_ui_client = lambda: rw.ui_client      # the MH window takes its UiClient so (MHWin.__init__)
        return rw

    @staticmethod
    def close(win):
        try:
            win._map_widget.destroy()
        except (tk.TclError, AttributeError):
            pass
        try:
            tk.Toplevel.destroy(win)
        except tk.TclError:
            pass

    def pump(self, rw):
        """ one round as the program runs it: the core's jobs, the window collector, Tk """
        from test_ui_port_s2_facade import tasker_round
        tasker_round(rw.facade_core)
        rw.ui_collector.drain()
        self.root.update()

    def timed_window(self, name, factor, make, call, ready):
        """ first picture = from the start of the window until it shows its rows (ready), pumping rounds """
        t = time.perf_counter()
        win = make()
        self.root.update()
        end = t + 10.0
        while not ready(win) and time.perf_counter() < end:
            self.pump(win._root_win)
            if hasattr(win, '_refresh_mh'):
                win._refresh_mh()
        first = time.perf_counter() - t
        self.assertTrue(ready(win), f'{name} x{factor}: no rows within 10 s')
        try:
            calls = []
            for _ in range(3):
                t = time.perf_counter()
                call(win)
                self.root.update()
                calls.append(time.perf_counter() - t)
            worst = max(calls)
            note('tk', name, f'x{factor}', f'first picture {first * 1000:.0f} ms', f'Tk call max {worst * 1000:.0f} ms')
            return first, worst
        finally:
            self.close(win)

    def check(self, name, make, call, ready):
        bad = []
        warm = make(self.env(1))            # once before: imports, icons, fonts of the first window of a run
        self.root.update()
        self.close(warm)
        for factor in TK_FACTORS:
            first, worst = self.timed_window(name, factor, lambda: make(self.env(factor)), call, ready)
            if first > FIRST_PICTURE_S:
                bad.append(f'{name} x{factor}: first picture {first * 1000:.0f} ms > {FIRST_PICTURE_S * 1000:.0f}')
            if worst > TK_CALL_S:
                bad.append(f'{name} x{factor}: Tk call {worst * 1000:.0f} ms > {TK_CALL_S * 1000:.0f}')
        self.assertEqual([], bad)

    @unittest.skipUnless(bl.OPEN, 'TW-P147-7 MH window x20 first picture (DEV-Core): ' + bl.OPEN_WHY)
    def test_mh_window(self):
        from gui.guiMH.guiMH import MHWin

        def refresh(win):
            """ the table built anew from the list the facade holds (a changed list: _update_mh rebuilds) """
            win._old_mh_data = None
            win._refresh_mh()
            self.rows.append(len(win._tree_data))
        self.rows = []
        self.check('mh window', lambda rw: MHWin(rw), refresh, lambda win: len(win._tree_data) > 0)
        note('tk', 'mh window rows shown', self.rows)
        self.assertTrue(self.rows and max(self.rows) > 0, 'the table had rows (else nothing was measured)')

    def test_userdb_overview(self):
        from gui.UserDB.guiUserDBoverview import UserDBtreeview

        def resort(win):
            win._rev_ent = not win._rev_ent
            win._load_sorted()
            win._update_tree()
        self.check('userdb overview', lambda rw: UserDBtreeview(rw), resort,
                   lambda win: len(win._tree.get_children()) > 0)


if __name__ == '__main__':
    unittest.main()
