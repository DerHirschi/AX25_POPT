import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R43 (KOORDINATION>GUI-133/135, SKIZZE_R43_EINGANGSMODUS 2.4, test 7): the menu 'Connections', the Set > GL switch
and the status bar icon use the global incoming mode of the security center - since R62b only over the S2 facade of
DEV-Security: read from the snapshot security.icon ('incoming'), set by the command security.incoming_set(mode) (the
core stores and audits it with who='gui'). Before, the GUI set the ports directly
(guiMain.set_port_blocking): the mode was lost at the next port reinit / restart and the security center showed
'open'. Closing PoPT still holds the ports for the rest of the run, without storing a mode.
"""
import contextlib
import inspect
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import incoming_mode as im
from tests.log_assert import assert_no_logs


class FakeFacade:
    """ security.icon and security.incoming_set of DEV-Security (R62b), answered at once """
    def __init__(self, mode='allow', errors=None, sent=True):
        self.mode, self.calls, self.errors, self.sent = mode, [], errors or [], sent

    def snapshot(self, _owner, name):
        return {'incoming': self.mode} if name == 'security.icon' else None

    def call(self, _owner, name, done, **args):
        self.calls.append((name, args))
        if not self.sent:
            return 0
        if not self.errors:
            self.mode = args['mode']
        done(True, '', {'ok': not self.errors, 'errors': [list(e) for e in self.errors]})
        return 7

    def patch(self):
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(im, 'snapshot', self.snapshot))
        stack.enter_context(mock.patch.object(im, 'core_call_result', self.call))
        return stack


class TestHelper(unittest.TestCase):
    def test_set_goes_over_the_command(self):
        fake, got = FakeFacade(), []
        with fake.patch():
            self.assertTrue(im.set_mode(None, 'ignore', got.append))
            self.assertEqual(im.current_mode(None), 'ignore')
        self.assertEqual(fake.calls, [('security.incoming_set', {'mode': 'ignore'})])
        self.assertEqual(got, [[]])

    def test_errors_come_back(self):
        fake, got = FakeFacade(errors=[('incoming_mode', 'security system not running')]), []
        with fake.patch():
            im.set_mode(None, 'reject', got.append)
            self.assertEqual(im.current_mode(None), 'allow')
        self.assertEqual(got, [[('incoming_mode', 'security system not running')]])

    def test_refused_and_not_sent(self):
        got = []
        with mock.patch.object(im, 'core_call_result', lambda _o, _n, done, **_a: done(False, 'role too low') or 7):
            im.set_mode(None, 'reject', got.append)
        self.assertEqual(got, [[('incoming_mode', 'role too low')]])
        fake = FakeFacade(sent=False)
        with fake.patch():
            self.assertFalse(im.set_mode(None, 'reject', got.append))
        self.assertEqual(len(got), 1)                       # done is not called when nothing was sent

    def test_no_answer_or_unreadable_is_unknown_and_logs_throttled(self):
        """ R62b (RECHTE>KOORDINATION-80 SOLL 1): what the core does not tell is 'unknown', never a mode """
        with mock.patch.object(im, 'snapshot', lambda _o, _n: None):
            self.assertEqual(im.current_mode(None), im.MODE_UNKNOWN)
        for told in ('open', 'unknown', None, 3):
            with mock.patch.object(im, 'snapshot', lambda _o, _n, t=told: {'incoming': t}):
                self.assertEqual(im.current_mode(None), im.MODE_UNKNOWN, told)
        with mock.patch.object(im, 'snapshot', lambda _o, _n: 1 / 0), \
                self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(im.current_mode(None), im.MODE_UNKNOWN)
            self.assertEqual(im.current_mode(None), im.MODE_UNKNOWN)       # the tasker asks every second
        self.assertEqual(len([r for r in logs.records if 'incoming mode unreadable' in r.getMessage()]), 1)

    def test_unknown_icon_and_its_text(self):
        from fnc.str_fnc import get_strTab
        self.assertFalse(im.icon_on(im.MODE_UNKNOWN, 0))      # never shown as closed (KOORDINATION, R62b)
        self.assertTrue(im.icon_on(im.MODE_UNKNOWN, 1))       # a real hold of the ports is closed
        self.assertTrue(im.icon_unknown(im.MODE_UNKNOWN))
        self.assertFalse(any(im.icon_unknown(m) for m in im.MODES))
        self.assertEqual(im.tip_key(im.MODE_UNKNOWN), 'sec_incoming_state_unknown')
        self.assertEqual(im.tip_key('nonsense'), 'sec_incoming_state_unknown')
        text = get_strTab('sec_incoming_state_unknown', 0)
        self.assertTrue(text and text != 'sec_incoming_state_unknown')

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
        gui, fake = self._gui(), FakeFacade()
        with fake.patch(), assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertTrue(gui.set_incoming_mode('reject'))
        self.assertEqual(fake.calls, [('security.incoming_set', {'mode': 'reject'})])
        gui._popt_handler.port_manager.block_all_ports.assert_not_called()
        gui.sysMsg_to_monitor.assert_not_called()
        gui._GuiTasker.add_tasker_q.assert_called_once_with(gui._GuiTasker.check_port_blocking)

    def test_refused_says_so(self):
        gui, fake = self._gui(), FakeFacade(errors=[('incoming_mode', 'not saved')])
        with fake.patch():
            self.assertTrue(gui.set_incoming_mode('ignore'))        # sent; the answer says why not
        gui.sysMsg_to_monitor.assert_called_once_with('incoming_mode_failed not saved')

    def test_not_sent_says_so(self):
        gui, fake = self._gui(), FakeFacade(sent=False)
        with fake.patch():
            self.assertFalse(gui.set_incoming_mode('ignore'))
        gui.sysMsg_to_monitor.assert_called_once_with('incoming_mode_failed no core')

    def test_closing_holds_the_ports_without_a_stored_mode(self):
        """ S2: command port.block_all (on the port manager) in the last core rounds, tests/test_gui_core_boot """
        gui, fake = self._gui(), FakeFacade()
        with fake.patch(), mock.patch('gui.guiMain.guiMain.core_call_then', return_value=0) as call:
            gui._block_ports_for_closing()
        self.assertEqual(call.call_args[0][1], 'port.block_all')
        self.assertEqual(call.call_args[1], {'state': 1})
        self.assertEqual(fake.calls, [])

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
        with FakeFacade('ignore').patch():
            tasker._check_port_blocking_task()
        tasker._Alarm_Frame.set_PortBlocking.assert_called_with(set_on=True, mode='ignore')
        with FakeFacade('allow').patch():
            tasker._check_port_blocking_task()
            tasker._Alarm_Frame.set_PortBlocking.assert_called_with(set_on=False, mode='allow')
            manager._glb_port_blocking = 1                  # start until the release / closing: held
            tasker._check_port_blocking_task()
        tasker._Alarm_Frame.set_PortBlocking.assert_called_with(set_on=True, mode='allow')


class TestStatusIconUnknown(unittest.TestCase):
    """ R62b: the status icon at 'unknown' blinks (alarm state), steady only for a real hold of the ports """
    def frame(self):
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
        frame = AlarmIconFrame.__new__(AlarmIconFrame)
        alarms = set()
        frame._status_frame = mock.Mock(
            set_icon_alarm_state=mock.Mock(side_effect=lambda n, on: alarms.add(n) if on else alarms.discard(n)),
            get_icon_alarm_state=mock.Mock(side_effect=lambda n: n in alarms))
        frame._glb_port_blocking, frame._incoming_mode = False, 'allow'
        return frame, alarms

    def test_unknown_blinks_and_is_not_closed(self):
        frame, alarms = self.frame()
        frame.set_PortBlocking(set_on=im.icon_on(im.MODE_UNKNOWN, 0), mode=im.MODE_UNKNOWN)
        self.assertEqual(alarms, {'conn_block'})
        frame._status_frame.set_icon_state.assert_not_called()      # stays off: not closed
        self.assertEqual(frame._incoming_mode, im.MODE_UNKNOWN)
        alarms.clear()                                              # a short warning blink ended it
        frame.set_PortBlocking(set_on=False, mode=im.MODE_UNKNOWN)
        self.assertEqual(alarms, {'conn_block'})
        frame.set_PortBlocking(set_on=im.icon_on('ignore', 0), mode='ignore')
        self.assertEqual(alarms, set())
        frame._status_frame.set_icon_state.assert_called_once_with('conn_block', True)


class TestFrozenSnapshot(unittest.TestCase):
    """ R62b: the core hands snapshots out frozen (core.ui_port.plain.freeze: MappingProxyType) - a check for dict
    took the remote lock for 'no answer' and showed it locked forever """
    def test_mode_and_lock_read_from_a_frozen_snapshot(self):
        from core.ui_port.plain import freeze
        from gui.guiMain.frames import side_global as sg
        snap = freeze({'incoming': 'reject', 'remote_lock': {'locked': False, 'by': 'gui', 'since': 5.0,
                                                             'error': ''}})
        with mock.patch.object(im, 'snapshot', lambda _o, _n: snap):
            self.assertEqual(im.current_mode(None), 'reject')
        with mock.patch.object(sg, 'snapshot', lambda _o, _n: snap):
            self.assertIs(sg._rlock_state(None), False)
            self.assertEqual(sg._rlock_info(None), {'locked': False, 'by': 'gui', 'since': 5.0, 'error': ''})
            self.assertIs(type(sg._rlock_info(None)), dict)

    def test_alarm_frame_reads_the_frozen_lock(self):
        from core.ui_port.plain import freeze
        from gui.guiMain.frames import guiMain_AlarmFrame as af
        frame = af.AlarmIconFrame.__new__(af.AlarmIconFrame)
        frame._main_gui, frame._service_state, frame._sec_level = None, {}, None
        snap = freeze({'active': True, 'level': 'ok', 'notices_open': 0,
                       'remote_lock': {'locked': False, 'by': '', 'since': 0.0, 'error': ''}})
        with mock.patch.object(af, 'snapshot', lambda _o, _n: snap):
            self.assertIs(frame._security_read()[2]['locked'], False)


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
