"""
R73 (user, 2.127.91): Settings > Port jumped back to port 0 and its first inner tab after every Save - the settings
window builds its pages again (SettingsMain._reinit_tabs, _after_saved). Now the same port (by port_id), its inner
tab (Limits / Sessions / Access log ...), the inner tabs of every other page (PRP, General ...) and the scrolling of
lists come back. The real settings window (tests/test_gui_settings_nav), a Telnet port added to the fit config.
"""
import tkinter as tk
import unittest
from tkinter import ttk

from gui.settings import settings_view_keep as view_keep

try:
    from tests.test_gui_settings_nav import _Tk, _Window
except ImportError:
    from test_gui_settings_nav import _Tk, _Window


class TestCaptureRestore(_Tk):
    def build(self):
        top = ttk.Frame(self.root)
        outer = ttk.Notebook(top)
        for n in range(3):
            frame = ttk.Frame(outer)
            outer.add(frame, text=str(n))
            inner = ttk.Notebook(frame)
            for m in range(3):
                inner.add(ttk.Frame(inner), text=f'{n}.{m}')
            inner.pack()
        outer.pack()
        tree = ttk.Treeview(top, height=5)
        for i in range(100):
            tree.insert('', 'end', text=str(i))
        tree.pack()
        top.pack()
        return top, outer, tree

    def test_tabs_and_list_come_back(self):
        self.root.deiconify()                       # a hidden window does not scroll its lists
        self.addCleanup(self.root.withdraw)
        top, outer, tree = self.build()
        self.root.update()
        outer.select(2)
        view_keep._below(top, ttk.Notebook)[3].select(1)          # the inner notebook of tab 2
        tree.yview_moveto(0.5)
        self.root.update()
        state = view_keep.capture(top)
        self.assertEqual(state['nb'], [2, 0, 0, 1])
        self.assertGreater(state['lists'][0], 0.4)
        top.destroy()
        top, outer, tree = self.build()
        view_keep.restore(top, state)
        import time
        end = time.monotonic() + view_keep.LATE_MS / 1000 + 0.4    # the late pass (lists the core fills late)
        while time.monotonic() < end:
            self.root.update()
            time.sleep(0.02)
        self.assertEqual(outer.index(outer.select()), 2)
        inner = view_keep._below(top, ttk.Notebook)[3]
        self.assertEqual(inner.index(inner.select()), 1)
        self.assertAlmostEqual(tree.yview()[0], state['lists'][0], places=2)
        top.destroy()

    def test_fewer_tabs_or_rubbish_change_nothing(self):
        top, outer, _tree = self.build()
        view_keep.restore(top, {'nb': [7, None, -1], 'lists': ['x']})
        view_keep.restore(top, None)
        self.assertEqual(outer.index(outer.select()), 0)
        top.destroy()


class TestSettingsWindowKeepsTheView(_Window):

    def setUp(self):
        super().setUp()
        from cfg.default_config import getNew_port_cfg
        from cfg.popt_config import POPT_CFG
        cfg = getNew_port_cfg()
        cfg.update(parm_PortNr=4, parm_PortName='Telnet', parm_PortTyp='TELNET', parm_PortParm=('0.0.0.0', 10096))
        POPT_CFG._config['port_cfgs'][4] = cfg          # inside the patch.dict of _Window: undone with it

    def page(self, win, name):
        win._tabControl.select(name)
        win.update()
        return win._tab_list[name]

    def rebuild(self, win, through_save=True):
        from gui.settings.guiSettingsMain import SettingsMain
        if through_save:            # what Save does once the core answered
            SettingsMain._after_saved(win, [], True, False)
        else:
            win._reinit_tabs()
        for _ in range(3):
            win.update()

    def test_port_and_its_inner_tab_stay_after_save(self):
        win = self.window()
        page = self.page(win, 'port')
        tab = page.show_port(4)
        self.assertIsNotNone(tab)
        tab._inner.select(2)
        self.rebuild(win)
        new = win._tab_list['port']
        self.assertIsNot(new, page)                              # really built again
        self.assertEqual(str(new._tabControl.select()), str(new._tab_list[4].tab))
        self.assertEqual(new._tab_list[4]._inner.index(new._tab_list[4]._inner.select()), 2)

    def test_the_port_is_found_by_its_id_when_the_tabs_move(self):
        from cfg.popt_config import POPT_CFG
        win = self.window()
        page = self.page(win, 'port')
        page.show_port(3)
        del POPT_CFG._config['port_cfgs'][1]                    # one port less before it: the index moves
        self.rebuild(win, through_save=False)
        new = win._tab_list['port']
        self.assertEqual(str(new._tabControl.select()), str(new._tab_list[3].tab))

    def test_prp_and_general_keep_their_inner_tab(self):
        win = self.window()
        prp = self.page(win, 'prp_settings')
        prp.pages.select(1)
        general = self.page(win, 'general_settings')
        general._inner_nb.select(2)
        self.rebuild(win)
        self.assertEqual(win._tab_list['general_settings']._inner_nb.index(
            win._tab_list['general_settings']._inner_nb.select()), 2)
        new_prp = self.page(win, 'prp_settings')                 # built when shown again: its view comes then
        self.assertIsNot(new_prp, prp)
        self.assertEqual(new_prp.pages.index(new_prp.pages.select()), 1)


if __name__ == '__main__':
    unittest.main()
