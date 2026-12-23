"""DEV-Core T2: settings window restarts only ports that need it, never disconnects other ports."""
import types
import unittest
from unittest import mock

from gui.settings import guiPortSettings as gps


class _Tab:
    def __init__(self, changed=True):
        self._changed = changed

    def set_vars_to_cfg(self):
        return True

    def need_reinit(self):
        return self._changed

    def error_lines(self):
        return []


class _PM:
    def __init__(self, answers, conns=None):
        self.answers = answers
        self.conns = conns or {}
        self.reinit = []
        self.unblocked = 0

    def apply_port_cfg(self, port_id):
        return self.answers[port_id]

    def get_port_by_id(self, port_id):
        return types.SimpleNamespace(connections=self.conns.get(port_id, {}))

    def reinit_port(self, port_id):
        self.reinit.append(port_id)

    def unblock_all_ports(self):
        self.unblocked += 1


def _win(pm, tabs):
    handler = types.SimpleNamespace(
        port_manager=pm,
        get_all_connections=lambda: {1: object()},
        connection_manager=mock.Mock())
    return types.SimpleNamespace(_tab_list=tabs, _popt_handler=handler, _need_GUI_reinit=False,
                                 _lang=0, _retitle_tabs=lambda: None), handler     # GUI-121: tab texts


class TestSaveConfigT2(unittest.TestCase):

    def test_live_no_restart_but_gui_refresh(self):
        # CORE-9: a live change (name, monitor colours) must make _save_cfg redraw the GUI
        pm = _PM({0: 'live', 1: 'none'})
        win, handler = _win(pm, {0: _Tab(), 1: _Tab()})
        with mock.patch.object(gps, 'messagebox') as box:
            self.assertTrue(gps.PortSettingsWin.save_config(win))
        self.assertEqual(pm.reinit, [])
        self.assertEqual(pm.unblocked, 0)
        self.assertFalse(win._need_GUI_reinit)
        box.showinfo.assert_not_called()
        handler.connection_manager.disco_all_Conn.assert_not_called()

    def test_none_only_no_refresh(self):
        pm = _PM({0: 'none'})
        win, _h = _win(pm, {0: _Tab()})
        with mock.patch.object(gps, 'messagebox'):
            self.assertFalse(gps.PortSettingsWin.save_config(win))
        self.assertEqual(pm.reinit, [])

    def test_restart_only_this_port(self):
        pm = _PM({0: 'live', 1: 'reinit'}, conns={1: {'x': object()}})
        win, handler = _win(pm, {0: _Tab(), 1: _Tab()})
        with mock.patch.object(gps, 'messagebox') as box:
            self.assertTrue(gps.PortSettingsWin.save_config(win))
        self.assertEqual(pm.reinit, [1])
        self.assertEqual(box.showinfo.call_count, 1)
        handler.connection_manager.disco_all_Conn.assert_not_called()

    def test_restart_without_connections_no_message(self):
        pm = _PM({1: 'reinit'})
        win, _h = _win(pm, {1: _Tab()})
        with mock.patch.object(gps, 'messagebox') as box:
            gps.PortSettingsWin.save_config(win)
        box.showinfo.assert_not_called()
        self.assertEqual(pm.reinit, [1])

    def test_unchanged_tab_not_applied(self):
        pm = _PM({})
        win, _h = _win(pm, {1: _Tab(changed=False)})
        with mock.patch.object(gps, 'messagebox'):
            gps.PortSettingsWin.save_config(win)
        self.assertEqual(pm.reinit, [])


class TestColourOnly(unittest.TestCase):
    """ R17 C1: only a monitor colour chosen -> port marked changed -> 'live' -> GUI refresh. """

    def _tab(self, colour):
        from gui.settings.port_settings import tab as tab_mod
        t = types.SimpleNamespace(port_setting={'parm_mon_clr_tx': '#000000'}, _main_cl=None,
                                  _need_reinit=False, _show_colors=lambda: None, _get=lambda k: k)
        t.set_need_reinit = lambda event=None: tab_mod.PortSetTab.set_need_reinit(t)
        t.need_reinit = lambda: tab_mod.PortSetTab.need_reinit(t)
        t.set_vars_to_cfg = lambda: True
        t.error_lines = lambda: []
        with mock.patch.object(tab_mod, 'askcolor', return_value=((1, 2, 3), colour)):
            tab_mod.PortSetTab._choose_color(t, 'TX')
        return t

    def test_colour_marks_change_and_refreshes(self):
        t = self._tab('#ff0000')
        self.assertTrue(t.need_reinit())
        self.assertEqual(t.port_setting['parm_mon_clr_tx'], '#ff0000')
        pm = _PM({0: 'live'})
        win, _h = _win(pm, {0: t})
        with mock.patch.object(gps, 'messagebox'):
            self.assertTrue(gps.PortSettingsWin.save_config(win))
        self.assertEqual(pm.reinit, [])

    def test_same_colour_or_cancel_no_change(self):
        self.assertFalse(self._tab('#000000').need_reinit())
        self.assertFalse(self._tab(None).need_reinit())


class TestSaveCfgRefresh(unittest.TestCase):
    """ CORE-9: a live port change makes the settings window redraw tags and port names. """

    def test_port_tab_true_redraws(self):
        from gui.settings import guiSettingsMain as gsm
        root = mock.Mock()
        win = types.SimpleNamespace(
            _tab_list={'port': types.SimpleNamespace(save_config=lambda: True, errors=None)},
            _root_win=root, _lang=0, _reinit_tabs=mock.Mock())
        self.assertEqual(gsm.SettingsMain._save_cfg(win), '')
        win._reinit_tabs.assert_called_once_with()
        root.tabbed_sideFrame.update_mon_port_id.assert_called_once_with()
        root.set_text_tags.assert_called_once_with()

    def test_port_tab_false_no_redraw(self):
        from gui.settings import guiSettingsMain as gsm
        root = mock.Mock()
        win = types.SimpleNamespace(
            _tab_list={'port': types.SimpleNamespace(save_config=lambda: False, errors=None)},
            _root_win=root, _lang=0, _reinit_tabs=mock.Mock())
        gsm.SettingsMain._save_cfg(win)
        win._reinit_tabs.assert_not_called()
        root.set_text_tags.assert_not_called()


if __name__ == '__main__':
    unittest.main()
