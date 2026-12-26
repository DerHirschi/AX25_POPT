import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""N131 M4 c (SKIZZE_GUI_MODULE 4): the sign ⧉ of the alarm bar - shown with the number of hidden modules that are
active (gui/module_activity), neutral, gone when none; its click opens the list (gui/guiMain/module_activity_list)
with 'Show module' per module: the tick set, the GUI rebuilt, the row gone. sched.plan only while 'auto' is hidden,
over query_async (never a wait in the Tk thread), at most every ACT_PLAN_S."""
import tkinter as tk
import tkinter.ttk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui import gui_modules as gm

ALL = gm.make_cfg(gm.MODULE_IDS)
TERM = gm.make_cfg(gm.PROFILES['term'])
PLAN = {'entries': [{'kind': 'BEACON', 'enabled': True}, {'kind': 'BEACON', 'enabled': True},
                    {'kind': 'FWD', 'enabled': False}]}


class TestItemText(unittest.TestCase):
    def test_module_named_once(self):
        from gui.guiMain.module_activity_list import item_text
        self.assertEqual(item_text(('bbs', 'act_new_mail', ()), 0), 'Mailbox: neue Post')
        self.assertEqual(item_text(('auto', 'act_plan_tx', (2,)), 1).count('2'), 1)


class TestSign(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
        tm = NS(open_security_win=lambda tab='': None, open_RoutingTab_win=lambda: None,
                open_settings_window=lambda key: None, get_settings_windows=lambda: [],
                open_BlockList_win=lambda: None, open_MH_win=lambda: None, open_window=lambda key: None)
        self.cfg = ALL
        self.applied = []
        self.gui = NS(get_PH_mainGUI=lambda: NS(), toplevel_manager=tm, ui_client=None, main_win=self.root,
                      _guiUtils=NS(modules_cfg=lambda: self.cfg), apply_modules=lambda: self.applied.append(1))
        self.asked = []

        def ask(owner, name, done, /, **args):
            self.asked.append((name, done))
            return len(self.asked)
        for target, kw in (('core_query_async', {'side_effect': ask}),
                           ('core_query', {'side_effect': AssertionError('waits in the Tk thread')})):
            patcher = mock.patch('gui.guiMain.ui_access.' + target, **kw)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.frame = AlarmIconFrame(self.root, self.gui)
        self.sign = self.frame._act_sign

    def tick(self):
        self.frame.activity_tasker()
        self.root.update_idletasks()

    def test_nothing_hidden_no_sign(self):
        self.frame._status_frame.set_icon_alarm_state('new_mail', True)
        self.tick()
        self.assertNotEqual(self.sign.winfo_manager(), 'pack')
        self.assertEqual(self.asked, [])                          # 'auto' shown: no sched.plan

    def test_hidden_and_active_shows_the_number(self):
        self.cfg = TERM
        self.tick()
        self.assertNotEqual(self.sign.winfo_manager(), 'pack')   # hidden, but nothing runs
        self.frame._status_frame.set_icon_alarm_state('new_mail', True)
        self.tick()
        self.assertEqual((self.sign.winfo_manager(), self.sign.cget('text')), ('pack', '⧉ 1'))
        self.assertIn('1', self.frame._act_tip())
        self.frame._status_frame.set_icon_alarm_state('new_mail', False)
        self.tick()
        self.assertNotEqual(self.sign.winfo_manager(), 'pack')   # gone with the activity

    def test_plan_over_query_async_only_while_auto_hidden(self):
        self.cfg = TERM
        self.tick()
        self.assertEqual([n for n, _d in self.asked], ['sched.plan'])
        self.tick()
        self.assertEqual(len(self.asked), 1)                      # one on its way, then at most every 10 s
        self.asked[0][1](True, '', PLAN)
        self.tick()
        self.assertEqual(self.sign.cget('text'), '⧉ 1')
        self.assertIn(('auto', 'act_plan_tx', (2,)), self.frame._act_items)
        self.cfg = ALL
        self.tick()
        self.assertIsNone(self.frame._act_plan)                   # shown again: the planner line is gone

    def test_list_show_module(self):
        self.cfg = TERM
        self.frame._status_frame.set_icon_alarm_state('new_mail', True)
        self.tick()
        self.frame.open_activity_list()
        win = self.frame._act_win
        buttons = [w for w in win._body.winfo_children() if isinstance(w, tk.ttk.Button)]
        self.assertEqual(len(buttons), 1)
        with mock.patch('gui.guiMain.module_hint.show_module') as show:
            buttons[0].invoke()
        show.assert_called_once_with(self.gui, 'bbs')
        self.assertEqual(self.applied, [1])
        self.assertEqual(win._items, [])                          # its row left the list
        self.frame.open_activity_list()
        self.assertIs(self.frame._act_win, win)                   # one list only
        win.destroy()
        self.assertIsNone(self.frame._act_win)                    # destroyed: forgotten

    def test_open_list_follows(self):
        self.cfg = TERM
        self.frame.open_activity_list()
        win = self.frame._act_win
        self.assertEqual(win._items, [])
        self.frame._status_frame.set_icon_alarm_state('new_mail', True)
        self.tick()
        self.assertEqual([i[0] for i in win._items], ['bbs'])
        win.close()


if __name__ == '__main__':
    unittest.main()
