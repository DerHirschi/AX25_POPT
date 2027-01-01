import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
GUI-612 (Windows: 'No more menus can be allocated' after a few dozen routing tabs): every tk.Menu stays alive
until it is destroyed or its parent goes. A handler that builds a new menu on every right click (main window
side frame, net map, APRS, remote GPIO, New connection) collected them for the life of its window - the main
window's for the whole session.
(1) popup_menu(..., once=True) destroys a one-click menu after it closed (Windows/macOS when tk_popup returned,
    X11 on <Unmap>).
(2) Inventory: every function in gui/ that builds a menu AND posts it with popup_menu either passes once=True or
    keeps its menu in an attribute (built once / replaced: the old one destroyed).
(3) Load: the routing tabs and the windows with the call menus of PRIO 149 opened and closed 200 times - the
    number of Tk menus stays the same; 200 right clicks on a one-click menu leave none behind.
Counter-check: without once (the old state) the 200 clicks leave 200 menus.
"""
import ast
import os
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from tests.display_ok import display_ok

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
ROUNDS = 200


def menus(widget) -> int:
    """ Tk menus below widget (the widget itself included) """
    n = 1 if widget.winfo_class() == 'Menu' else 0
    return n + sum(menus(child) for child in widget.winfo_children())


def _menu_call(node) -> bool:
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Attribute) and node.func.attr == 'Menu') or
        (isinstance(node.func, ast.Name) and node.func.id == 'Menu'))


def per_call_menus(path) -> list:
    """ (function, line) of functions that build a menu kept nowhere and post it without once=True """
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), path)
    found = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        local_menu, posts = False, []
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and _menu_call(node.value):
                kept = any(isinstance(t, ast.Attribute) for t in node.targets)
                local_menu = local_menu or not kept
            if isinstance(node, ast.Call) and getattr(node.func, 'id', getattr(node.func, 'attr', '')) == 'popup_menu':
                posts.append(node)
        if local_menu and posts and not all(any(k.arg == 'once' for k in p.keywords) for p in posts):
            found.append((fn.name, fn.lineno))
    return found


class TestInventory(unittest.TestCase):
    def test_every_one_click_menu_is_destroyed(self):
        bad = []
        for base, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
            for name in files:
                if name.endswith('.py'):
                    path = os.path.join(base, name)
                    bad += [(os.path.relpath(path, ROOT), fn, line) for fn, line in per_call_menus(path)]
        self.assertEqual(bad, [], 'a menu built per click must be posted with popup_menu(..., once=True)')

    def test_inventory_finds_the_old_pattern(self):
        src = ("def menu(self, event):\n    m = tk.Menu(self, tearoff=0)\n    popup_menu(m, 1, 2)\n"
               "def kept(self, event):\n    self._m = tk.Menu(self)\n    popup_menu(self._m, 1, 2)\n"
               "def fixed(self, event):\n    m = Menu(self)\n    popup_menu(m, 1, 2, once=True)\n")
        path = os.path.join(HERE, '_menu_leak_probe.py')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(src)
        try:
            self.assertEqual(per_call_menus(path), [('menu', 1)])
        finally:
            os.remove(path)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestOnce(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def settle(self, ms=700):
        done = []
        self.root.after(ms, lambda: done.append(1))
        while not done:
            self.root.update()

    def clicks(self, once):
        from gui.gui_classes import guiCL_popup
        start = menus(self.root)
        with mock.patch.object(guiCL_popup, 'is_x11', return_value=False), \
                mock.patch.object(tk.Menu, 'tk_popup', lambda self, x, y, entry='': None):
            for _ in range(ROUNDS):
                menu = tk.Menu(self.root, tearoff=0)
                menu.add_command(label='x')
                guiCL_popup.popup_menu(menu, 0, 0, once=once)
        self.settle()
        return menus(self.root) - start

    def test_once_leaves_no_menu(self):
        self.assertEqual(self.clicks(True), 0)

    def test_counter_check_old_pattern_keeps_all(self):
        self.assertEqual(self.clicks(False), ROUNDS)

    def test_x11_destroys_on_unmap_after_the_command(self):
        from gui.gui_classes import guiCL_popup
        if not guiCL_popup.is_x11(self.root):
            self.skipTest('X11 only: Windows does not deliver a generated <Unmap> to a menu never posted')
        ran = []
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label='x', command=lambda: ran.append(menu.winfo_exists()))
        with mock.patch.object(guiCL_popup, 'is_x11', return_value=True), \
                mock.patch.object(tk.Menu, 'tk_popup', lambda self, x, y, entry='': None):
            guiCL_popup.popup_menu(menu, 0, 0, once=True)
        menu.invoke(0)                          # Tk invokes the entry, then unposts (Unmap)
        menu.event_generate('<Unmap>')
        self.assertEqual(ran, [1])
        self.settle()
        self.assertFalse(menu.winfo_exists())

    def test_failed_post_is_destroyed_too(self):
        from gui.gui_classes import guiCL_popup
        menu = tk.Menu(self.root, tearoff=0)

        def fail(*_a, **_k):
            raise tk.TclError('window closing')
        with mock.patch.object(tk.Menu, 'tk_popup', fail):
            self.assertFalse(guiCL_popup.popup_menu(menu, 0, 0, once=True))
        self.settle()
        self.assertFalse(menu.winfo_exists())

    def test_new_connection_lists(self):
        """ New connection's favourites / history menus with the call entries of PRIO 149 """
        import gui.guiNewConnWin as nc
        from gui.gui_classes import guiCL_popup
        tree = ttk.Treeview(self.root, columns=('dest', 'via', 'port'))
        iid = tree.insert('', 'end', values=('MD2ABC', '', '1'))
        fake = SimpleNamespace(_hist_tree=tree, _hist_rows={iid: 'k'}, _main=SimpleNamespace(),
                               _getTabStr=lambda k: k, hist_to_fav=lambda k: None, delete_hist=lambda k: None,
                               winfo_toplevel=self.root.winfo_toplevel)
        fake._add_call_items = lambda menu, t, i: nc.NewConnWin._add_call_items(fake, menu, t, i)
        fake._popup = nc.NewConnWin._popup
        start = menus(self.root)
        event = SimpleNamespace(y=5, x_root=0, y_root=0)
        with mock.patch.object(guiCL_popup, 'is_x11', return_value=False), \
                mock.patch.object(tk.Menu, 'tk_popup', lambda self, x, y, entry='': None), \
                mock.patch.object(tree, 'identify_row', return_value=iid), \
                mock.patch.object(nc, 'Menu', lambda master, **kw: tk.Menu(self.root, **kw)):
            for _ in range(ROUNDS):
                nc.NewConnWin._hist_menu(fake, event)
        self.settle()
        self.assertEqual(menus(self.root) - start, 0)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestOpenClose(unittest.TestCase):
    """ the tabs of the routing window and the tables with the PRIO 149 call menus, built and destroyed ROUNDS
    times in a Toplevel of one root: no menu stays behind """

    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def rounds(self, build, rounds=ROUNDS):
        build_one = build
        top = tk.Toplevel(self.root)
        build_one(top)
        top.destroy()
        start = menus(self.root)
        inside = None
        for _ in range(rounds):
            top = tk.Toplevel(self.root)
            build_one(top)
            top.update_idletasks()
            inside = menus(top)
            top.destroy()
        self.root.update()
        return menus(self.root) - start, inside

    def window(self):
        win = mock.MagicMock()
        win.own_station_calls = lambda: ['MD1OWN']
        win.popt = None
        return win

    def routing_tab(self, cls):
        def build(top):
            cls(top, self.window()).pack()
        return build

    def test_routing_tabs(self):
        from gui.routing.tab_network import NetworkTab
        from gui.routing.tab_check import CheckTab
        from gui.routing.tab_links import LinksTab
        from gui.routing.tab_nodes import NodesTab
        from gui.routing.tab_heard import HeardTab
        for cls in (NetworkTab, CheckTab, LinksTab, NodesTab, HeardTab):
            with self.subTest(tab=cls.__name__):
                left, inside = self.rounds(self.routing_tab(cls))
                self.assertEqual(left, 0)
                self.assertGreater(inside, 0)                     # it has menus at all (the test sees them)

    def test_ip_pages(self):
        from gui.routing import tab_ip
        pages = [getattr(tab_ip, n) for n in ('ArpPage', 'AnnouncementsPage')]
        for cls in pages:
            with self.subTest(page=cls.__name__):
                left, _inside = self.rounds(self.routing_tab(cls))
                self.assertEqual(left, 0)


if __name__ == '__main__':
    unittest.main()
