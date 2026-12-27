"""
R73 (live 2.127.90, KOORDINATION PRIO, push blocker): port settings were not saved - "Settings: window
PortSettingsWin without a way to the core, not saved: port_cfgs". gui/settings/cfg_write._chain_mirror walks
UP_ATTRS; PortSettingsWin keeps the settings window as setting_win_root (not in UP_ATTRS), PRPSettings did not keep
it at all. Since R67 (6caf15b7a) such a window gets _RefusedTx in PoPT and every core area is refused.

Structure test: the real settings window (fake main window with a config mirror, registered as in PoPT), EVERY page
of it - shown or not (GPIO, 1-Wire, hidden modules) - built as the window builds it, and every widget of a page
whose module writes with cfg_tx: each finds the main window's mirror over _chain_mirror. None ends in _RefusedTx.
"""
import inspect
import unittest

from cfg.cfg_mirror import CfgMirror
from gui.settings import cfg_write

try:
    from tests.test_gui_settings_nav import _Window, settings_window
except ImportError:
    from test_gui_settings_nav import _Window, settings_window


def widgets(top):
    """ every widget below top, and the PoPT objects they hold (PortSetTab in PortSettingsWin._tab_list is no
        widget) - in attributes, lists, tuples and dict values, two levels deep """
    import tkinter
    out, seen, todo = [], set(), [(top, 0)]
    while todo:
        obj, depth = todo.pop()
        if id(obj) in seen:
            continue
        seen.add(id(obj))
        out.append(obj)
        if isinstance(obj, tkinter.Misc):
            todo += [(w, 0) for w in obj.winfo_children()]
        if depth >= 2:
            continue
        try:
            values = list(vars(obj).values())
        except TypeError:
            continue
        for value in values:
            items = list(value.values()) if isinstance(value, dict) else \
                list(value) if isinstance(value, (list, tuple)) else [value]
            for item in items:
                if isinstance(item, tkinter.Misc) or not str(type(item).__module__).startswith('gui.'):
                    continue
                todo.append((item, depth + 1))
    return out


_WRITES = {}


def writes_cfg(widget) -> bool:
    """ the widget's class (or one it inherits from, PoPT's own) writes the config with cfg_tx """
    for cls in type(widget).__mro__:
        if not str(cls.__module__).startswith('gui.'):
            continue
        if cls not in _WRITES:
            try:
                _WRITES[cls] = 'cfg_tx(' in inspect.getsource(cls)
            except (OSError, TypeError):
                _WRITES[cls] = False
        if _WRITES[cls]:
            return True
    return False


class TestEveryPageReachesTheCore(_Window):

    def setUp(self):
        super().setUp()
        self.addCleanup(cfg_write._CORE_MAINS.clear)
        from cfg.popt_config import POPT_CFG
        # the main window's mirror: a real one on the config (the pages read through it), not the local one that
        # cfg_write would take without a way (_LOCAL) - the identity tells them apart
        self.mirror = CfgMirror(cfg=POPT_CFG, cache=False)

    def window(self, lang=0, size=(1280, 720)):
        win = super().window(lang, size)
        main = win._root_win
        main.cfg_mirror = self.mirror                       # as guiMain: ui_client, cfg_mirror
        main.ui_client = object()
        cfg_write.register_main(main)
        return win

    def test_every_page_and_tab_finds_the_mirror(self):
        from gui.settings import guiSettingsMain as gsm
        from tkinter import ttk
        win = self.window()
        pages = dict(win._all_pages, **{'1-Wire': gsm.OneWireSettings, 'GPIO': gsm.GPIOSettings})
        self.assertIn('port', pages)
        self.assertIn('prp_settings', pages)
        checked = set()
        for name, page_cls in pages.items():
            with self.subTest(page=name):
                area = ttk.Frame(win)
                page = page_cls(area, win)                  # as settings_nav.PageStack.page() builds it
                win.update_idletasks()
                lost = [f'{type(w).__module__}.{type(w).__name__}' for w in widgets(page)
                        if writes_cfg(w) and cfg_write._chain_mirror(w) is not self.mirror]
                self.assertEqual(lost, [], name)
                checked.update(type(w).__name__ for w in widgets(page) if writes_cfg(w))
                if hasattr(page, 'destroy_win'):
                    try:
                        page.destroy_win()
                    except Exception:               # noqa: some pages close more than their frame
                        pass
                area.destroy()
        # the live finding and its sub tabs are among the checked ones
        self.assertTrue({'PortSettingsWin', 'PRPSettings'} <= checked, checked)

    def test_the_port_page_saves_through_the_mirror_not_refused(self):
        """ the live case end to end in cfg_write: the port page's transaction is the mirror's, not _RefusedTx """
        win = self.window()
        page = win._tabControl.page('port')
        self.assertIs(cfg_write.mirror_of(page), self.mirror)
        tabs = [w for w in widgets(page) if type(w).__name__ == 'PortSetTab']
        self.assertTrue(tabs)                               # the port tabs write too (tab.py, over _main_cl)
        self.assertEqual([t for t in tabs if cfg_write._chain_mirror(t) is not self.mirror], [])


if __name__ == '__main__':
    unittest.main()
