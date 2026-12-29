import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from tests.display_ok import display_ok
"""R69 (KOORDINATION, user wish): the MH window piles nothing up - the real window over the real MH facade
(mh.* queries on a core with a real MH list), 50 refreshes of the MH list, the DX history and the connect history
with new history entries each time, and closing / opening in between: rows of the tables stay within their
limits, no Tcl image, widget, after callback, event subscription or facade cache entry is added per refresh or
per opening; Python objects and traced memory stay flat (tracemalloc). The numbers are printed (MEASURE lines)
for the report. Calls invented (MD<n>xxx). Needs a display."""
import gc
import os
import threading
import tkinter as tk
import tracemalloc
import unittest
from datetime import datetime, timedelta
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from gui.gui_classes.guiCL_tables import PAGE_ROWS

ROUNDS = 50
WARM = 100          # measured (vps, 600 rounds): traced memory settles by ~round 100-200 (caches, Tk), then flat


def hist_entry(n: int) -> dict:
    from cfg.default_config import getNew_ConnHistory_struc
    return getNew_ConnHistory_struc(
        ch_id=1 + n % 10, port_id=n % 2, from_call=f'MD{n % 10}H{chr(65 + n % 26)}', own_call='MD1OWN',
        via=['MD9DIG'], locator='JO40AB', distance=12, typ='SYSOP', conn_incoming=bool(n % 2),
        time=datetime(2026, 12, 26, 12, 0) + timedelta(minutes=n), disco=True, inter_connect=False,
        duration=timedelta(seconds=60 + n), tx_bytes_n=n, rx_bytes_n=2 * n, tx_pack_n=1, rx_pack_n=2, image_typ='')


def more_stations(mh, n: int):
    """ n different stations on port 0 (make_mh's calls repeat after 130) """
    from ax25.ax25_util.ax25Statistics import MyHeard
    letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    now = datetime.now()
    mh._MH_db = {0: {}}
    for i in range(n):
        e = MyHeard()
        e.own_call = f'MD{i % 10}{letters[i // 260 % 26]}{letters[i // 10 % 26]}X'
        e.port_id, e.port = 0, '0'
        e.first_seen, e.last_seen = now - timedelta(days=1), now - timedelta(minutes=i)
        e.route, e.all_routes, e.to_calls = [], [], {}
        e.locator, e.distance, e.pac_n = 'JO40AB', 321, i
        mh._MH_db[0][e.own_call] = e


def widgets(w) -> int:
    return 1 + sum(widgets(c) for c in w.winfo_children())


class MhWindowWorld(TmpDataDirMixin):
    """ the real MH window over the real facade (mh.* on a fake core with a real MH list of STATIONS stations
        and HISTORY connect history entries) - also for test_gui_paged_tree_r69 """
    STATIONS = 60
    HISTORY = 40

    def setUp(self):
        super().setUp()
        import test_gui_userdb_mh_fit as fit
        from ax25.ax25_util import mh_ui_port  # noqa: F401  (registers mh.*)
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        patcher = mock.patch.object(mv, 'shared_cache', lambda: fit._NoTiles())
        patcher.start()
        self.addCleanup(patcher.stop)
        from UserDB.UserDBmain import UserDB
        self.mh = fit.make_mh(min(self.STATIONS, 60))
        if self.STATIONS > 60:
            more_stations(self.mh, self.STATIONS)
        self.n = 0
        self.add_hist(self.HISTORY)
        self.rw = fit.root_win(self.root, UserDB(), self.mh)
        self.core = self.rw.facade_core
        self.core.get_mh = lambda: self.mh
        self.rw.get_ui_client = lambda: self.rw.ui_client      # the window reads the MH over the facade

    def add_hist(self, count: int):
        for _ in range(count):
            self.mh.add_conn_hist(hist_entry(self.n))
            self.n += 1

    def refresh(self, win, new=3):
        self.add_hist(new)
        win._refresh_mh()
        win._update_dx_his(force_update=True)
        win._update_conn_his()
        self.settle()
        self.root.update()

    def settle(self):
        """ the core's queued queries (query_async) run, their answers reach the window - until nothing is left """
        for _ in range(100):
            ran = self.core.ui_jobs.run_fast()
            if not self.rw.ui_collector.drain() and not ran:
                break

    def graph_drawn(self, win):
        """ R76 (KOORDINATION>USERDB-90): the path graph draws once after the first picture; drawn here at once, so
            its one first draw is no growth in a measurement (a growth per refresh still is) """
        graph = getattr(win, '_mh_graph', None)
        if graph is not None and hasattr(graph, 'draw_now'):
            graph.draw_now()
        return win

    def window(self):
        from gui.guiMH.guiMH import MHWin
        win = self.graph_drawn(MHWin(self.rw))
        self.addCleanup(lambda: fit_close(win))
        return win

    def measure(self, win) -> dict:
        gc.collect()
        return {'objects': len(gc.get_objects()), 'traced_kb': tracemalloc.get_traced_memory()[0] // 1024,
                'images': len(self.root.tk.call('image', 'names')), 'widgets': widgets(win),
                'afters': len(self.root.tk.call('after', 'info')), 'subs': len(self.core.ui_events.subscribers()),
                'cache': len(getattr(win._mh, '_cache', {})), 'mh_rows': len(win._tree.get_children()),
                'hist_rows': len(win._conn_his_tab.get_children()), 'hist_data': len(win._conn_his_data),
                'alarm_rows': len(win._alarm_tree.get_children())}


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMhWindowPilesNothingUp(MhWindowWorld, unittest.TestCase):

    def test_fifty_refreshes_and_reopenings(self):
        from gui.guiMH.guiMH import MHWin
        win = self.graph_drawn(MHWin(self.rw))
        self.addCleanup(lambda: fit_close(win))
        tracemalloc.start()                     # from the start: a cache replaced later is no growth then
        self.addCleanup(tracemalloc.stop)
        for _ in range(WARM):                   # warm up: caches, first reads, Tk's own lazy parts
            self.refresh(win)
        before = self.measure(win)
        for n in range(ROUNDS):
            self.refresh(win)
            if n % 10 == 9:                     # close (hide) and open again, as the menu does
                win.destroy_win()
                win.lift()
        after = self.measure(win)
        print(f'\nMEASURE before {before}\nMEASURE after  {after}')
        for key in ('images', 'widgets', 'subs', 'cache', 'mh_rows', 'alarm_rows'):
            self.assertEqual(after[key], before[key], key)
        self.assertLessEqual(after['afters'], before['afters'] + 2)
        self.assertEqual(after['hist_data'], before['hist_data'] + 3 * ROUNDS)       # what came, nothing twice
        self.assertLessEqual(after['hist_rows'], max(before['hist_rows'], PAGE_ROWS))   # R69: a page shown
        self.assertLess(after['objects'] - before['objects'], 3 * ROUNDS * 40)       # the new history entries
        self.assertLess(after['traced_kb'] - before['traced_kb'], 600)

    def test_without_new_entries_flat(self):
        """ the same data refreshed 50 times: traced memory does not grow (nothing kept per refresh) """
        from gui.guiMH.guiMH import MHWin
        win = self.graph_drawn(MHWin(self.rw))
        self.addCleanup(lambda: fit_close(win))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        for _ in range(WARM):
            self.refresh(win, new=0)
        before = self.measure(win)
        for n in range(ROUNDS):
            self.refresh(win, new=0)
            if n % 10 == 9:
                win.destroy_win()
                win.lift()
        after = self.measure(win)
        print(f'\nMEASURE flat before {before}\nMEASURE flat after  {after}')
        self.assertEqual((after['hist_rows'], after['hist_data']), (before['hist_rows'], before['hist_data']))
        # one MH list cache (60 stations, ~60 kB) is renewed at any time: a swap at the measuring point is no
        # growth; something kept per refresh (one list, one answer) would be megabytes after 50 rounds
        self.assertLess(after['traced_kb'] - before['traced_kb'], 256)

    def test_history_beyond_the_table_limit(self):
        from gui.gui_classes.conn_hist_model import MH_MAX_ROWS
        from gui.guiMH.guiMH import MHWin
        win = self.graph_drawn(MHWin(self.rw))
        self.addCleanup(lambda: fit_close(win))
        self.add_hist(MH_MAX_ROWS + 300)
        self.refresh(win)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        before = self.measure(win)
        for _ in range(10):
            self.refresh(win, new=50)
        after = self.measure(win)
        print(f'\nMEASURE cap before {before}\nMEASURE cap after  {after}')
        kept = min(MH_MAX_ROWS, len(self.mh.get_conn_hist()))
        self.assertEqual((before['hist_data'], after['hist_data']), (kept, kept))
        self.assertEqual((before['hist_rows'], after['hist_rows']), (PAGE_ROWS, PAGE_ROWS))   # nobody scrolled

    def test_destroyed_window_lets_go(self):
        """ Tk destroys the window (end of the program, a failed build): the facade's subscription goes """
        from gui.guiMH.guiMH import MHWin
        win = self.graph_drawn(MHWin(self.rw))
        self.refresh(win)
        names = [s.name for s in self.core.ui_events.subscribers()]
        self.assertIn('mh_window', names)
        win.destroy_win()                               # hidden: kept for the next opening
        self.assertIn('mh_window', [s.name for s in self.core.ui_events.subscribers()])
        fit_close(win)
        self.root.update()
        self.assertNotIn('mh_window', [s.name for s in self.core.ui_events.subscribers()])
        self.assertIsNone(win._mh._sub)

    def test_jobs_of_other_windows_do_not_pile_up(self):
        """ the facade listens for job_done of its client - the client of the whole GUI: commands of other
            windows (e.g. a BBS mail sent) reach its queue, too. They are read each tasker round, also while the
            window is hidden, not only while an alarm setting is on the way """
        from gui.guiMH.guiMH import MHWin
        win = self.graph_drawn(MHWin(self.rw))
        self.addCleanup(lambda: fit_close(win))
        self.refresh(win)
        client = self.rw.ui_client.client_id
        for hidden in (False, True):
            if hidden:
                win.destroy_win()
            def publish():                  # from the core's thread, as the jobs do (owner thread: delivered at once)
                for n in range(30):
                    self.core.ui_events.publish('job_done', name='bbs.send', ok=True, error='', id=10_000 + n,
                                                tag=client, result={'text': 'x' * 100})
            worker = threading.Thread(target=publish)
            worker.start()
            worker.join(10)
            self.assertGreater(win._mh._sub.waiting(), 0)
            win.tasker()
            self.assertEqual(win._mh._sub.waiting(), 0, f'hidden={hidden}')


def fit_close(win):
    try:
        win._map_widget.destroy()
    except (tk.TclError, AttributeError):
        pass                    # no map or already gone
    try:
        tk.Toplevel.destroy(win)
    except tk.TclError:
        pass                    # already gone


if __name__ == '__main__':
    unittest.main()
