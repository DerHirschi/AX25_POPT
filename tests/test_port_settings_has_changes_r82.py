import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>DIREWOLF-71: the port page says whether it has unsaved input (settings_base.has_changes). It was
missing: on the remote GUI, GUI-281 (SettingsMain.cfg_reloaded) built the pages again when the station's values came
and an unsaved new port was gone - P176 window:dw_all_hints saw its dialog destroyed. Cancel asks the same.
Counter-check: a port tab only built (every type) has nothing unsaved, Cancel does not ask for nothing."""
import unittest
from types import SimpleNamespace

from test_gui_port_settings_scroll import _Tk
from gui.settings.guiPortSettings import PortSettingsWin


def _page(*need):
    tabs = {n: SimpleNamespace(need_reinit=lambda v=v: v) for n, v in enumerate(need)}
    return SimpleNamespace(_tab_list=tabs, _need_GUI_reinit=False)


class TestHasChanges(unittest.TestCase):
    def test_any_port_with_input(self):
        self.assertFalse(PortSettingsWin.has_changes(_page()))
        self.assertFalse(PortSettingsWin.has_changes(_page(False, False)))
        self.assertTrue(PortSettingsWin.has_changes(_page(False, True)))

    def test_deleted_port_is_no_input(self):
        """ _need_GUI_reinit: a port the core deleted already - nothing to keep """
        page = _page(False)
        page._need_GUI_reinit = True
        self.assertFalse(PortSettingsWin.has_changes(page))


class TestTabs(_Tk):
    def inst(self, **kw):
        from core.ext_process import direwolf_gen as dwg
        return dwg.new_instance_cfg(name='dw-port1')

    def test_built_tab_has_nothing_unsaved(self):
        for typ in ('KISSTCP', 'KISSSER', 'AXIP', 'DIREWOLF', '6PACK'):
            with self.subTest(typ=typ):
                tab = self.tab_in(self.window(1064, 570), typ)
                self.assertFalse(tab.need_reinit())

    def test_new_port_and_type_change(self):
        from tkinter import ttk
        from gui.settings.guiPortSettings import PortSetTab
        top = self.window(1064, 570)
        popt, setting = self.popt('DIREWOLF')
        main = SimpleNamespace(get_popt_handler=lambda: popt, style_name='default', switch_mcast_chb=lambda *a: None)
        nb = ttk.Notebook(top)
        nb.pack(fill='both', expand=True)
        tab = PortSetTab(main, setting, nb, -1)
        tab.set_need_reinit()                       # as PortSettingsWin._new_port_btn_cmd
        self.assertTrue(PortSettingsWin.has_changes(SimpleNamespace(_tab_list={0: tab}, _need_GUI_reinit=False)))
        old = self.tab_in(self.window(1064, 570), 'KISSTCP')
        self.assertFalse(old.need_reinit())
        old._type_var.set('DIREWOLF')
        old._on_type_change()
        self.assertTrue(old.need_reinit())


if __name__ == '__main__':
    unittest.main()
