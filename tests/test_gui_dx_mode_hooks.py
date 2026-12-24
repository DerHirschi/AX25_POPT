"""PRIO 53 DX mode: the hooks of DEV-GUI for the DX mode switch of DEV-Plan-Automation.

- menu 'Network' > 'DX mode ...' (action dx_mode), shown only when gui/automation/guiDxMode.py is there
- ToplevelManager.open_window('dx_mode') opens DxModeWin, lifts an open one
- alarm bar of the main window: 'DX bis 23:45' + end button, only while the mode is on; the bar keeps its
  height; Tk only gets a new text when the line changed; the end button stops the mode
Fern-GUI S2: the bar reads the snapshot dx_state and stops with the command dx.stop(reason='gui').
The view (automation/dx_mode_view.py) is faked here: these tests run without the branch of DEV-Plan-Automation.
"""
import inspect
import re
import sys
import tkinter as tk
import types
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from core.ui_port.client import UiClient
from gui.guiMain import menubar_model as mb


class FakeView:
    """ the texts of automation/dx_mode_view.py the alarm bar uses """
    def __init__(self):
        self.line = ''
        self.calls = 0

    def status_line(self, _dx, lang=None):
        self.calls += 1
        return self.line

    @staticmethod
    def status_tip(_dx, lang=None):
        return 'DX-Modus: Port 1'



class DxClient(UiClient):
    """ the UI client of the window: snapshot dx_state, command dx.stop """
    origin, role, client_id = 'local', 'admin', 'local1'
    def __init__(self):
        self.state = {'available': True, 'active': True, 'ports': [1], 'by': 'hand', 'since': 0.0, 'end': 0.0}
        self.calls, self.version = [], 0

    def snapshot_version(self, name):
        self.version += 1
        return self.version

    def query(self, name, **_args):
        assert name == 'dx_state', name
        return dict(self.state)

    def call(self, name, **args):
        self.calls.append((name, args))
        return len(self.calls)


class TestMenu(unittest.TestCase):
    def test_entry_in_network_menu(self):
        heads = {action: head for head, _label, action, _acc in mb.entries()}
        self.assertEqual(heads.get('dx_mode'), 'mb_network')

    def test_optional_only_with_its_module(self):
        self.assertTrue(mb.available('mh'))
        with mock.patch('importlib.util.find_spec', return_value=None):
            self.assertFalse(mb.available('dx_mode'))
        with mock.patch('importlib.util.find_spec', return_value=object()):
            self.assertTrue(mb.available('dx_mode'))
        with mock.patch('importlib.util.find_spec', side_effect=ModuleNotFoundError('gui.automation')):
            self.assertFalse(mb.available('dx_mode'))


class TestWindowManager(unittest.TestCase):
    def test_open_and_lift(self):
        from gui.guiMain import guiMain_ToplevelManager as tmm
        made = []

        class DxModeWin:
            def __init__(self, root_win):
                made.append(root_win)
                root_win.toplevel_manager.dx_mode_win = self
                self.lifted = 0

            def lift(self):
                self.lifted += 1

        fake = types.ModuleType('gui.automation.guiDxMode')
        fake.DxModeWin = DxModeWin
        tm = tmm.ToplevelManager.__new__(tmm.ToplevelManager)
        # every window slot __init__ sets to None (other packages add slots, e.g. route_audit_win in r38)
        src = inspect.getsource(tmm.ToplevelManager.__init__)
        for name in re.findall(r'self\.(\w+)\s*=\s*None', src):
            setattr(tm, name, None)
        root = NS(toplevel_manager=tm)
        tm._gui_root = root
        with mock.patch.dict(sys.modules, {'gui.automation': types.ModuleType('gui.automation'),
                                           'gui.automation.guiDxMode': fake}):
            tm.open_window('dx_mode')
            tm.open_window('dx_mode')
        self.assertEqual(made, [root])
        self.assertEqual(tm.dx_mode_win.lifted, 1)


class TestAlarmBar(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
        self.opened = []
        tm = NS(open_security_win=lambda tab='': None, open_RoutingTab_win=lambda: None,
                open_settings_window=lambda key: None, get_settings_windows=lambda: [],
                open_BlockList_win=lambda: None, open_MH_win=lambda: None, open_window=self.opened.append)
        self.client = DxClient()
        gui = NS(get_PH_mainGUI=lambda: NS(), toplevel_manager=tm, ui_client=self.client)
        self.root.geometry('900x60')
        self.frame = AlarmIconFrame(self.root, gui)
        self.view = FakeView()
        self.frame._dx_view = self.view
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_off_shows_nothing(self):
        self.frame.dx_tasker()
        self.root.update()
        self.assertFalse(self.frame._dx_frame.winfo_ismapped())

    def test_on_shows_the_line_in_the_same_row(self):
        height = self.frame.winfo_reqheight()
        self.view.line = 'DX bis 23:45'
        self.frame.dx_tasker()
        self.root.update()
        self.assertTrue(self.frame._dx_frame.winfo_ismapped())
        self.assertEqual(self.frame._dx_label.cget('text'), 'DX bis 23:45')
        self.assertEqual(self.frame.winfo_reqheight(), height, 'the bar must not grow')
        self.assertEqual(self.frame._dx_tip.text, 'DX-Modus: Port 1')

    def test_tk_only_on_change(self):
        self.view.line = 'DX bis 23:45'
        self.frame.dx_tasker()
        with mock.patch.object(self.frame._dx_label, 'configure') as conf:
            self.frame.dx_tasker()
            conf.assert_not_called()
            self.view.line = 'DX bis 23:50'
            self.frame.dx_tasker()
            conf.assert_called_once_with(text='DX bis 23:50')

    def test_end_button_stops_and_hides(self):
        self.view.line = 'DX bis 23:45'
        self.frame.dx_tasker()
        self.root.update()
        self.frame._dx_end.event_generate('<Button-1>')
        self.root.update()
        self.assertEqual(self.client.calls, [('dx.stop', {'reason': 'gui'})])
        self.assertFalse(self.frame._dx_frame.winfo_ismapped())         # at once, before the core round
        self.frame.dx_tasker()                                          # stop failed, still on: back again
        self.root.update()
        self.assertTrue(self.frame._dx_frame.winfo_ismapped())

    def test_click_on_the_line_opens_the_window(self):
        self.view.line = 'DX bis 23:45'
        self.frame.dx_tasker()
        self.root.update()
        self.frame._dx_label.event_generate('<Button-1>')
        self.assertEqual(self.opened, ['dx_mode'])

    def test_off_in_the_core_hides(self):
        self.view.line = 'DX bis 23:45'
        self.frame.dx_tasker()
        self.client.state = {'available': True, 'active': False, 'ports': []}
        self.view.line = ''
        self.frame.dx_tasker()
        self.root.update()
        self.assertFalse(self.frame._dx_frame.winfo_ismapped())
        self.client.state = {'available': False}
        self.frame.dx_tasker()
        self.assertIsNone(self.frame._dx)

    def test_no_answer_keeps_the_line(self):
        self.view.line = 'DX bis 23:45'
        self.frame.dx_tasker()
        self.frame._main_gui = NS()                                     # no client: no answer
        self.frame.dx_tasker()
        self.root.update()
        self.assertTrue(self.frame._dx_frame.winfo_ismapped())

    def test_without_the_view_nothing_happens(self):
        self.frame._dx_view = None
        self.frame.dx_tasker()
        self.frame.dx_end()
        self.root.update()
        self.assertFalse(self.frame._dx_frame.winfo_ismapped())

    def test_runs_in_the_bar_tick(self):
        self.view.line = 'DX bis 23:45'
        with mock.patch.object(self.frame, 'service_icons_tasker'):
            self.frame._flip05 = False
            self.frame.statusbar_tasker()
        self.assertTrue(self.view.calls)


if __name__ == '__main__':
    unittest.main()
