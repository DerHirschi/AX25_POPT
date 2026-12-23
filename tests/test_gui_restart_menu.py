""" R43 (CORE>GUI-19): menu entry 'Restart PoPT' in 'Connections', next to 'Quit'. Active only when the core can
restart now (checked when the menu opens), asks first (default No), then core.request_restart(by='gui') once;
False -> an error message. The audit entry and the closing are the core's / the existing stop path's. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.guiMain import menubar_model as mb


class TestRestartMenu(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.core = mock.Mock(can_restart=True)
        self.core.request_restart.return_value = True

    def utils(self):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        u = object.__new__(GuiUtilities)
        u._main_win = self.root
        u._getTabStr = lambda k: get_strTab(k, 0)
        u._toplevelMng = mock.MagicMock()
        u._root_cl = mock.MagicMock(view_mode=None)
        u._root_cl.get_PH_mainGUI.return_value = self.core
        u._guiChannels = mock.MagicMock()
        u.init_menubar()
        return u

    def entry(self, u):
        bar = u.menubar
        menu = self.root.nametowidget(bar.entrycget(0, 'menu'))
        labels = [menu.entrycget(i, 'label') if menu.type(i) != 'separator' else ''
                  for i in range(menu.index('end') + 1)]
        index = labels.index('PoPT neu starten …')
        return menu, index, labels

    def test_next_to_quit(self):
        _menu, index, labels = self.entry(self.utils())
        self.assertEqual(labels[index + 1], 'Beenden')
        self.assertEqual(dict((a, h) for h, _l, a, _k in mb.entries())[mb.RESTART], 'connections')

    def test_state_when_the_menu_opens(self):
        u = self.utils()
        menu, index, _labels = self.entry(u)
        self.core.can_restart = False
        u._restart_entry_state(menu, index)
        self.assertEqual(menu.entrycget(index, 'state'), 'disabled')
        self.core.can_restart = True
        u._restart_entry_state(menu, index)
        self.assertEqual(menu.entrycget(index, 'state'), 'normal')
        self.assertTrue(str(menu.cget('postcommand')))                  # bound to the opening of the menu

    def test_no_does_nothing(self):
        u = self.utils()
        with mock.patch('gui.guiMain.guiMain_Utilities.messagebox.askyesno', return_value=False) as ask:
            u._menu_actions()[mb.RESTART]()
        self.assertEqual(ask.call_args.kwargs.get('default'), 'no')
        self.core.request_restart.assert_not_called()

    def test_yes_asks_the_core_once(self):
        u = self.utils()
        with mock.patch('gui.guiMain.guiMain_Utilities.messagebox.askyesno', return_value=True), \
                mock.patch('gui.guiMain.guiMain_Utilities.messagebox.showerror') as err:
            u._menu_actions()[mb.RESTART]()
        self.core.request_restart.assert_called_once_with(by='gui', call='')
        err.assert_not_called()

    def test_refused_says_so(self):
        self.core.request_restart.return_value = False
        u = self.utils()
        with mock.patch('gui.guiMain.guiMain_Utilities.messagebox.askyesno', return_value=True), \
                mock.patch('gui.guiMain.guiMain_Utilities.messagebox.showerror') as err:
            u._menu_actions()[mb.RESTART]()
        self.assertIn('nicht möglich', err.call_args.args[1])

    def test_cannot_restart_asks_nothing(self):
        self.core.can_restart = False
        u = self.utils()
        with mock.patch('gui.guiMain.guiMain_Utilities.messagebox.askyesno') as ask:
            u._menu_actions()[mb.RESTART]()
        ask.assert_not_called()
        self.core.request_restart.assert_not_called()

    def test_texts(self):
        for key in ('restart_popt', 'restart_ask', 'restart_failed'):
            texts = [get_strTab(key, lang, warning=False) for lang in range(11)]
            self.assertNotIn(key, texts)
            self.assertTrue(all(t.strip() for t in texts))


if __name__ == '__main__':
    unittest.main()
