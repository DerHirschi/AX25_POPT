"""
N131 M4 d: the window 'Modules …' says for an unticked module what keeps running in the core (gui/module_activity,
read from the alarm bar and sched.plan). Nothing is switched; the core is only asked for the planner table.
"""
import types
import unittest
from unittest import mock

from gui import gui_modules as gm

ALL = gm.make_cfg(gm.PROFILES['all'])
RUNNING = {'bbs': [('act_new_mail', ()), ('act_bbs_fwd', ())], 'aprs': [('act_tracer', ())],
           'node': [('act_rx_echo', ()), ('act_router', ())], 'auto': [('act_plan_tx', (12,))],
           'web': [('act_web', ())], 'sec': [('act_security', ()), ('act_remote_lock', ())]}


def _destroy(root):
    try:
        root.destroy()
    except Exception:
        pass


class TestWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()

    def make(self, lang=0, running=RUNNING, cfg=ALL):
        from gui.wizard.modules_app import ModulesWindow
        win = ModulesWindow(self.root, lang, cfg, lambda v: None, running=running)
        self.addCleanup(win.close)
        self.root.update_idletasks()
        return win

    def test_unticked_running_module_says_so(self):
        win = self.make()
        self.assertNotIn('läuft weiter', win.help_labels['bbs'].cget('text'))   # ticked: its help line
        win.select_profile('term')
        self.assertEqual(win.help_labels['bbs'].cget('text'),
                         'läuft weiter: Mailbox: neue Post (+1)')
        self.assertIn('12', win.help_labels['auto'].cget('text'))
        win.tick('bbs', True)
        self.assertNotIn('läuft weiter', win.help_labels['bbs'].cget('text'))

    def test_nothing_running_keeps_the_help(self):
        win = self.make(running={})
        win.select_profile('term')
        self.assertNotIn('läuft weiter', win.help_labels['bbs'].cget('text'))   # counter-check

    def test_fits_with_everything_running(self):
        from gui.gui_classes.guiCL_fit import overflow, scale_fonts
        from gui.wizard.modules_app import WIN_H, WIN_W
        for factor in (1.0, 1.1):
            if factor != 1.0:
                scale_fonts(self.root, factor)
            for lang in range(11):
                win = self.make(lang=lang, cfg=gm.make_cfg(gm.PROFILES['term']))
                for _w, height in ((1280, 720), (1536, 810)):
                    win.win.geometry(f'{WIN_W}x{min(WIN_H, height - 60)}')
                    win.win.update()
                    self.assertEqual(overflow(win.win), [], (factor, lang, height))
                win.close()


class TestRunningOf(unittest.TestCase):
    def bar(self):
        bar = mock.Mock(spec=['get_icon_state', 'get_icon_alarm_state'])
        bar.get_icon_state.side_effect = lambda n: {'new_mail': True, 'web': True}.get(n, False)
        bar.get_icon_alarm_state.side_effect = lambda n: n == 'new_mail'
        return bar

    def test_reads_bar_and_plan_asks_nothing(self):
        from gui.wizard import modules_app
        bar = self.bar()
        gui = types.SimpleNamespace(Alarm_Frame=types.SimpleNamespace(_status_frame=bar))
        with mock.patch('gui.guiMain.ui_access.core_query', side_effect=AssertionError('waits')), \
                mock.patch('gui.guiMain.ui_access.core_query_async', side_effect=AssertionError('asks')):
            out = modules_app.running_of(gui, [{'kind': 'BEACON', 'enabled': True}])
        self.assertEqual(out, {'bbs': [('act_new_mail', ())], 'auto': [('act_plan_tx', (1,))],
                               'web': [('act_web', ())]})
        self.assertEqual({c[0] for c in bar.mock_calls}, {'get_icon_state', 'get_icon_alarm_state'})
        self.assertNotIn('auto', modules_app.running_of(gui, None))      # planner unknown: no line

    def test_no_bar_no_plan(self):
        from gui.wizard import modules_app
        self.assertEqual(modules_app.running_of(types.SimpleNamespace()), {})

    def test_bar_plan_as_start_value(self):
        from gui.wizard import modules_app
        gui = types.SimpleNamespace(Alarm_Frame=types.SimpleNamespace(_act_plan=[{'kind': 'MAIL', 'enabled': True}]))
        self.assertEqual(modules_app.bar_plan(gui), [{'kind': 'MAIL', 'enabled': True}])
        self.assertIsNone(modules_app.bar_plan(types.SimpleNamespace(Alarm_Frame=types.SimpleNamespace(_act_plan=None))))


class TestOpenWithoutWaiting(unittest.TestCase):
    """ GUI>PLAN-WIZARD-13: sched.plan with query_async - never a wait in the Tk thread; the answer fills the
    planner line later, a closed window ignores it """

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        from gui.wizard import modules_app
        self.app = modules_app
        modules_app._OPEN.clear()
        self.addCleanup(modules_app._OPEN.clear)
        self.asked = []

        def ask(owner, name, done, /, **args):
            self.asked.append((name, done))
            return len(self.asked)
        for target, kw in (('core_query_async', {'side_effect': ask}),
                           ('core_query', {'side_effect': AssertionError('waits in the Tk thread')})):
            patcher = mock.patch('gui.guiMain.ui_access.' + target, **kw)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(self.app.POPT_CFG, 'get_guiCFG_language', return_value=0)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch('gui.guiMain.module_hint.modules_cfg', return_value=gm.make_cfg(gm.PROFILES['term']))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.gui = types.SimpleNamespace(main_win=self.root)

    def test_answer_fills_the_planner_line(self):
        win = self.app.open_modules_window(self.gui)
        self.addCleanup(win.close)
        self.assertEqual([name for name, _d in self.asked], ['sched.plan'])
        self.assertNotIn('läuft weiter', win.help_labels['auto'].cget('text'))
        self.asked[0][1](True, '', {'entries': [{'kind': 'BEACON', 'enabled': True}] * 3})
        self.assertIn('3', win.help_labels['auto'].cget('text'))
        self.assertIn('läuft weiter', win.help_labels['auto'].cget('text'))

    def test_refused_answer_keeps_the_window(self):
        win = self.app.open_modules_window(self.gui)
        self.addCleanup(win.close)
        self.asked[0][1](False, 'refused', None)
        self.assertNotIn('läuft weiter', win.help_labels['auto'].cget('text'))

    def test_answer_after_close_is_ignored(self):
        win = self.app.open_modules_window(self.gui)
        win.close()
        self.asked[0][1](True, '', {'entries': [{'kind': 'BEACON', 'enabled': True}]})     # no TclError

    def test_bar_entries_shown_at_once(self):
        self.gui.Alarm_Frame = types.SimpleNamespace(_act_plan=[{'kind': 'FWD', 'enabled': True}] * 2)
        win = self.app.open_modules_window(self.gui)
        self.addCleanup(win.close)
        self.assertIn('2', win.help_labels['auto'].cget('text'))


if __name__ == '__main__':
    unittest.main()
