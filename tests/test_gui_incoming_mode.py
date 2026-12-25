import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R43 (KOORDINATION>GUI-133/135, SKIZZE_R43_EINGANGSMODUS 2.4, test 7): the menu 'Connections', the Set > GL switch
and the status bar icon use the global incoming mode of the security center - set only through
sec.set_incoming_mode(mode, who='gui'), read through sec.incoming_mode(). Before, the GUI set the ports directly
(guiMain.set_port_blocking): the mode was lost at the next port reinit / restart and the security center showed
'open'. Closing PoPT still holds the ports for the rest of the run, without storing a mode.
"""
import inspect
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import incoming_mode as im
from tests.log_assert import assert_no_logs


class FakeSec:
    def __init__(self, mode='allow', errors=None):
        self.mode, self.calls, self.errors = mode, [], errors or []

    def incoming_mode(self):
        return self.mode

    def set_incoming_mode(self, mode, who='', save=True):
        self.calls.append((mode, who))
        if not self.errors:
            self.mode = mode
        return self.errors


class TestHelper(unittest.TestCase):
    def test_set_goes_through_the_api_with_who_gui(self):
        sec = FakeSec()
        with mock.patch.object(im, 'get_security', return_value=sec):
            self.assertEqual(im.set_mode('ignore'), [])
            self.assertEqual(im.current_mode(), 'ignore')
        self.assertEqual(sec.calls, [('ignore', 'gui')])

    def test_errors_come_back(self):
        sec = FakeSec(errors=[('incoming_mode', 'security system not running')])
        with mock.patch.object(im, 'get_security', return_value=sec):
            self.assertEqual(im.set_mode('reject'), [('incoming_mode', 'security system not running')])
            self.assertEqual(im.current_mode(), 'allow')

    def test_unreadable_mode_never_shows_open_and_logs_throttled(self):
        broken = SimpleNamespace(incoming_mode=lambda: 1 / 0)
        with mock.patch.object(im, 'get_security', return_value=broken), \
                self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(im.current_mode(), 'ignore')
            self.assertEqual(im.current_mode(), 'ignore')       # the tasker asks every second
        self.assertEqual(len([r for r in logs.records if 'incoming mode unreadable' in r.getMessage()]), 1)

    def test_menu_ids_and_icon(self):
        self.assertEqual(im.MENU_MODES, {'port_unblock_all': 'allow', 'port_block_ignore_all': 'ignore',
                                         'port_block_reject_all': 'reject'})
        self.assertFalse(im.icon_on('allow', 0))
        self.assertTrue(im.icon_on('ignore', 0))
        self.assertTrue(im.icon_on('reject', 0))
        self.assertTrue(im.icon_on('allow', 1))          # start until the release, --start-blocked, closing
        self.assertEqual(im.tip_key('reject'), 'sec_incoming_state_reject')

    def test_tip_texts_exist(self):
        from fnc.str_fnc import get_strTab
        for mode in im.MODES:
            text = get_strTab(im.tip_key(mode), 0)
            self.assertTrue(text and text != im.tip_key(mode), mode)


class TestMainWindow(unittest.TestCase):
    def _gui(self):
        from gui.guiMain import guiMain
        gui = guiMain.PoPT_GUI_Main.__new__(guiMain.PoPT_GUI_Main)
        gui._GuiTasker = mock.Mock()
        gui.sysMsg_to_monitor = mock.Mock()
        gui._getTabStr = lambda key: key + ' {}'
        gui._popt_handler = mock.Mock()
        return gui

    def test_menu_sets_the_mode_not_the_ports(self):
        gui, sec = self._gui(), FakeSec()
        with mock.patch.object(im, 'get_security', return_value=sec), assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertTrue(gui.set_incoming_mode('reject'))
        self.assertEqual(sec.calls, [('reject', 'gui')])
        gui._popt_handler.port_manager.block_all_ports.assert_not_called()
        gui.sysMsg_to_monitor.assert_not_called()

    def test_refused_says_so(self):
        gui, sec = self._gui(), FakeSec(errors=[('incoming_mode', 'not saved')])
        with mock.patch.object(im, 'get_security', return_value=sec):
            self.assertFalse(gui.set_incoming_mode('ignore'))
        gui.sysMsg_to_monitor.assert_called_once_with('incoming_mode_failed not saved')

    def test_closing_holds_the_ports_without_a_stored_mode(self):
        """ S2: command port.block_all (on the port manager) in the last core rounds, tests/test_gui_core_boot """
        gui, sec = self._gui(), FakeSec()
        with mock.patch.object(im, 'get_security', return_value=sec), \
                mock.patch('gui.guiMain.guiMain.core_call_then', return_value=0) as call:
            gui._block_ports_for_closing()
        self.assertEqual(call.call_args[0][1], 'port.block_all')
        self.assertEqual(call.call_args[1], {'state': 1})
        self.assertEqual(sec.calls, [])

    def test_menu_actions_use_it(self):
        from gui.guiMain import guiMain_Utilities as gu
        src = inspect.getsource(gu.GuiUtilities._menu_actions)
        for action in im.MENU_MODES:
            self.assertIn(f"set_incoming_mode(MENU_MODES['{action}'])", src)


class TestTaskerAndIcon(unittest.TestCase):
    def test_icon_follows_the_stored_mode(self):
        from gui.guiMain import guiMain_Tasker as gt
        tasker = gt.GuiTasker.__new__(gt.GuiTasker)
        # Fern-GUI S2: the ports' hold from the snapshot core_state, built by the core's own code
        from gui_fake_client import CoreRowsClient
        manager = SimpleNamespace(_glb_port_blocking=0, ax25_ports={}, rx_echo_on=False)
        tasker._gui_root = SimpleNamespace(ui_client=CoreRowsClient(dict, port_manager=manager))
        tasker._Alarm_Frame = mock.Mock()
        with mock.patch.object(im, 'get_security', return_value=FakeSec('ignore')):
            tasker._check_port_blocking_task()
        tasker._Alarm_Frame.set_PortBlocking.assert_called_with(set_on=True, mode='ignore')
        with mock.patch.object(im, 'get_security', return_value=FakeSec('allow')):
            tasker._check_port_blocking_task()
            tasker._Alarm_Frame.set_PortBlocking.assert_called_with(set_on=False, mode='allow')
            manager._glb_port_blocking = 1                  # start until the release / closing: held
            tasker._check_port_blocking_task()
        tasker._Alarm_Frame.set_PortBlocking.assert_called_with(set_on=True, mode='allow')


class TestNoDirectPortSetting(unittest.TestCase):
    def test_no_gui_code_sets_the_ports_for_a_mode(self):
        """ only the closing hold may call block_all_ports; set_port_blocking is gone """
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'gui')
        hits = []
        for base, _dirs, files in os.walk(root):
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(base, name)
                with open(path, encoding='utf-8') as file:
                    text = file.read()
                if 'set_port_blocking' in text.replace('the old guiMain.set_port_blocking', ''):
                    hits.append(path)
                # unblock_all_ports() is the port manager's release: it puts the STORED mode on the ports (R43)
                if re.search(r'(?<!un)block_all_ports\(', text) and not path.endswith(os.path.join('guiMain',
                                                                                                    'guiMain.py')):
                    hits.append(path)
        self.assertEqual(hits, [])


if __name__ == '__main__':
    unittest.main()
