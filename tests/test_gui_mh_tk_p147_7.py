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


def rows(n, mark='', start=0):
    return [((f'MD{i % 10}X{i:04d}', f'{i}{mark}'), None, ('dx_alarm',) if i % 7 == 0 else ())
            for i in range(start, start + n)]


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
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


if __name__ == '__main__':
    unittest.main()
