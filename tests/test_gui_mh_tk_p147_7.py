"""R75 TW-P147-7 (MH part, KOORDINATION>USERDB-88): the MH window table is refreshed in place (PagedTree.show with a
key: only changed rows are set anew, the view and the selection stay, no <<TreeviewSelect>> without a change); the
path graph reads its data at its first draw only (not twice while the window opens). Invented calls.
"""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from gui.gui_classes.guiCL_tables import PagedTree
from tests.display_ok import display_ok


def rows(n, mark='', start=0):
    return [((f'MD{i % 10}X{i:04d}', f'{i}{mark}'), None, ('dx_alarm',) if i % 7 == 0 else ())
            for i in range(start, start + n)]


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class InPlace(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.tree = ttk.Treeview(self.root, columns=('mh_call', 'n'), show='headings')
        self.tree.pack()
        self.pages = PagedTree(self.tree, page=50, key='mh_call')

    def shown(self):
        return [tuple(str(v) for v in self.tree.item(i)['values']) for i in self.tree.get_children()]

    def test_same_rows_nothing_set(self):
        self.pages.show(rows(120))
        before = self.tree.get_children()
        with mock.patch.object(self.tree, 'insert') as ins, mock.patch.object(self.tree, 'delete') as dele:
            real_item = self.tree.item
            sets = []

            def item(iid, option=None, **kw):
                if kw:
                    sets.append(iid)
                return real_item(iid, option, **kw)
            with mock.patch.object(self.tree, 'item', side_effect=item):
                self.pages.show(rows(120))
        ins.assert_not_called()
        dele.assert_not_called()
        self.assertEqual(sets, [])
        self.assertEqual(self.tree.get_children(), before, 'the same items')

    def test_changed_rows_set_order_and_length(self):
        self.pages.show(rows(120))
        new = rows(10, 'b') + rows(110, '', 10)
        self.pages.show(new)
        self.assertEqual(self.shown(), [tuple(str(v) for v in r[0]) for r in new[:50]])
        self.assertEqual(self.tree.item(self.tree.get_children()[0])['tags'], ['dx_alarm'])
        self.pages.show(rows(20))                           # shorter: the rest goes
        self.assertEqual(len(self.tree.get_children()), 20)
        self.pages.show(rows(120))                          # longer: the page is filled again
        self.assertEqual(len(self.tree.get_children()), 50)
        self.assertEqual(len(self.pages), 120)
        self.pages.more()
        self.assertEqual(len(self.tree.get_children()), 100)

    def test_selection_follows_the_call(self):
        self.pages.show(rows(30))
        third = self.tree.get_children()[2]
        self.tree.selection_set(third)
        self.root.update()
        events = []
        self.tree.bind('<<TreeviewSelect>>', lambda e: events.append(1))
        self.pages.show(rows(30, 'x'))                      # same calls, new values: the selection stays
        self.root.update()
        self.assertEqual(events, [], 'no select event without a change')
        self.assertEqual([self.tree.set(i, 'mh_call') for i in self.tree.selection()], ['MD2X0002'])
        self.pages.show(rows(30, '', 1))                    # the call moved one up
        self.assertEqual([self.tree.set(i, 'mh_call') for i in self.tree.selection()], ['MD2X0002'])

    def test_first_page_and_no_key_rebuild(self):
        self.pages.show(rows(120))
        self.pages.more()
        self.pages.show(rows(120), first_page=True)
        self.assertEqual(len(self.tree.get_children()), 50)
        plain = PagedTree(self.tree, page=50)               # without a key: built anew as before
        plain.show(rows(10))
        self.assertEqual(len(self.tree.get_children()), 10)

    def test_image_only_for_a_changed_row(self):
        calls = []

        def img(i):
            def f():
                calls.append(i)
                return ''
            return f
        self.pages.show([((f'MD1X{i:04d}', str(i)), img(i), ()) for i in range(10)])
        calls.clear()
        self.pages.show([((f'MD1X{i:04d}', str(i) if i else 'neu'), img(i), ()) for i in range(10)])
        self.assertEqual(calls, [0])


class GraphLater(unittest.TestCase):
    def test_graph_data_not_read_while_opening(self):
        import inspect
        from gui.guiMH import gui_ConnPath_plot as g
        init = inspect.getsource(g.ConnPathsPlot.__init__)
        self.assertNotIn('self._init_vars_fm_raw_data()', init)
        self.assertIn('self._init_vars_fm_raw_data()', inspect.getsource(g.ConnPathsPlot._update_Graph))



@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class GraphInSteps(unittest.TestCase):
    """ R76 (KOORDINATION>USERDB-91): the first draw of the path graph in short Tk steps - its data asked
        without waiting, the picture made in a worker, shown by blit; the Tk canvas does not draw meanwhile """
    def setUp(self):
        from cfg_tmpdir import TmpDataDirMixin  # noqa: F401
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        from test_gui_userdb_mh_fit import _NoTiles, root_win
        p = mock.patch.object(mv, 'shared_cache', lambda: _NoTiles())
        p.start()
        self.addCleanup(p.stop)
        import tw_bloat_p147 as bl
        from test_tw_load_tk_p147 import real_mh
        from UserDB.UserDBmain import UserDB  # noqa: F401
        udb = bl.userdb(bl.BASE['userdb'])
        self.mh = real_mh(bl.BASE['mh'])
        self.rw = root_win(self.root, udb, self.mh)
        self.rw.facade_core.get_mh = lambda: self.mh
        self.rw.get_ui_client = lambda: self.rw.ui_client

    def pump(self, until, timeout=15.0):
        import time
        from test_ui_port_s2_facade import tasker_round
        steps, end = [], time.monotonic() + timeout
        while not until() and time.monotonic() < end:
            t = time.perf_counter()
            tasker_round(self.rw.facade_core)
            self.rw.ui_collector.drain()
            self.root.update()
            steps.append(time.perf_counter() - t)
            time.sleep(0.005)
        return steps

    def window(self):
        from gui.guiMH.guiMH import MHWin
        win = MHWin(self.rw)

        def close():
            try:
                win._map_widget.destroy()
            except (tk.TclError, AttributeError):
                pass                        # gone with the window
            try:
                tk.Toplevel.destroy(win)
            except tk.TclError:
                pass                        # closed already
        self.addCleanup(close)
        return win

    def test_first_draw_in_steps(self):
        win = self.window()
        graph = win._mh_graph
        with mock.patch.object(type(graph), '_update_Graph', side_effect=AssertionError('drawn in one step')):
            self.pump(lambda: graph.first_drawn)
        self.assertTrue(graph.first_drawn)
        self.assertGreater(len(graph._plot1.texts), 0, 'labels made')
        self.assertFalse(graph._steps_busy)
        self.assertIsNone(graph._opts, 'the worker copy of the settings is dropped')

    def test_canvas_waits_while_the_worker_draws(self):
        win = self.window()
        graph = win._mh_graph
        graph._steps_busy = True
        with mock.patch.object(graph, '_canvas_draw_real') as real:
            graph._canvas.draw()
            real.assert_not_called()
        graph._steps_busy = False
        with mock.patch.object(graph, '_canvas_draw_real') as real:
            graph._canvas.draw()
            real.assert_called_once_with()

    def test_without_async_drawn_at_once(self):
        win = self.window()
        graph = win._mh_graph
        with mock.patch('gui.guiMain.ui_access.core_query_async', return_value=0), \
                mock.patch.object(type(graph), '_update_Graph') as one:
            graph.draw_now() if not graph._steps_busy else None
            graph.first_drawn = False
            graph._first_draw()
        self.assertTrue(one.called)

    def test_no_answer_asked_again(self):
        """ NETMAP-LEER (R73): mh.by_port without an answer is asked again after the wait, nothing drawn as empty """
        win = self.window()
        graph = win._mh_graph
        self.pump(lambda: graph.first_drawn)        # the window's own first draw is done: none pending
        asked = []

        real = __import__('gui.guiMain.ui_access', fromlist=['x']).core_query_async

        def ask(owner, name, done, **args):
            if name != 'mh.by_port':
                return real(owner, name, done, **args)
            asked.append(dict(args))
            n = len(asked)                  # answered later, as the collector does: the first one a timeout
            self.root.after(5, lambda: done(n > 1, '' if n > 1 else 'timeout',
                                            {'rows': [], 'next': -1, 'total': 0} if n > 1 else None))
            return n
        with mock.patch('gui.guiMain.ui_access.core_query_async', side_effect=ask), \
                mock.patch.object(graph._steps_again, 'failed', return_value=0.0), \
                mock.patch.object(type(graph), '_update_Graph', side_effect=AssertionError('asked waiting')):
            graph._first_job = None
            graph.first_drawn = False
            graph._first_draw()
            self.pump(lambda: graph.first_drawn, timeout=5)
        self.assertEqual(len(asked), 2, 'asked again after the timeout')
        self.assertTrue(graph.first_drawn)

    def test_closed_while_steps_run(self):
        win = self.window()
        graph = win._mh_graph
        self.pump(lambda: graph._steps_busy or graph.first_drawn, timeout=5)
        graph._steps_gen += 1               # as destroy_plot: a late answer is dropped
        self.pump(lambda: False, timeout=0.5)
        self.assertFalse(graph.first_drawn and graph._steps_busy)


if __name__ == '__main__':
    unittest.main()
