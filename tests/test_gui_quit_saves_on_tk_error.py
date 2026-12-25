"""R65 GUI-2 (latency report side find): monitor mode switched twice without the mode in between left two text
panes, and _save_pw_pos raised a TclError ('sash index 1 out of range') at shutdown; quit_popt then stopped
before close_core - PoPT hung and saved nothing. Now _switch_mon_mode removes only a pane that is there,
_save_pw_pos keeps the stored ratios without three panes, save_all_data saves each part on its own and
_destroy_win always reaches close_core. Stand-ins for the window; real ttk panes."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain as gm

Main = gm.PoPT_GUI_Main


class Base(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.geometry('800x600')
        self.saved = {}
        p = mock.patch.object(gm, 'gui_cfg_set', lambda _o, area, value: self.saved.__setitem__(area, value))
        p.start()
        self.addCleanup(p.stop)
        for name, value in (('load_guiPARM_main', lambda: {'gui_parm_text_pan_ratio': (0.2, 0.4)}),
                            ('get_guiCFG_textWin_pos', lambda: (0, 1, 2))):
            p = mock.patch.object(gm.POPT_CFG, name, value)
            p.start()
            self.addCleanup(p.stop)

    def window(self):
        r = self.root
        main_pw = ttk.Panedwindow(r, orient='horizontal')
        main_pw.pack(fill='both', expand=True)
        left, side_pw = ttk.Frame(main_pw), ttk.Panedwindow(main_pw, orient='vertical')
        main_pw.add(left, weight=1)
        main_pw.add(side_pw, weight=1)
        side_pw.add(ttk.Frame(side_pw, height=100), weight=1)
        side_pw.add(ttk.Frame(side_pw, height=100), weight=1)
        pw = ttk.Panedwindow(left, orient='vertical')
        pw.pack(fill='both', expand=True)
        frames = [ttk.Frame(pw, height=100) for _ in range(3)]
        for f in frames:
            pw.add(f, weight=1)
        g = SimpleNamespace(main_win=r, _main_pw=main_pw, _side_pw=side_pw, _pw=pw, _mon_pw=tk.Frame(r),
                            _mon_mode=0, _TXT_upper_frame=frames[0], _TXT_mid_frame=frames[1],
                            _TXT_lower_frame=frames[2], _load_pw_pos=lambda: None)
        g._save_pw_pos = lambda: Main._save_pw_pos(g)
        r.update()
        return g


class MonModeTest(Base):
    def test_second_switch_without_mode_no_error(self):
        g = self.window()
        Main._switch_mon_mode(g)
        self.assertEqual(len(g._pw.panes()), 2)
        Main._switch_mon_mode(g)                         # raised 'sash index 1 out of range' before
        self.assertEqual(len(g._pw.panes()), 2)

    def test_save_pw_pos_with_two_panes_keeps_ratios(self):
        g = self.window()
        g._pw.remove(g._TXT_mid_frame)
        self.root.update()
        Main._save_pw_pos(g)                             # raised before
        self.assertEqual(self.saved['gui_main_parm']['gui_parm_text_pan_ratio'], (0.2, 0.4))

    def test_save_pw_pos_three_panes_reads_ratios(self):
        g = self.window()
        Main._save_pw_pos(g)
        self.assertNotEqual(self.saved['gui_main_parm']['gui_parm_text_pan_ratio'], (0.2, 0.4))

    def test_mode_round_trip_unchanged(self):
        g = self.window()
        Main._switch_mon_mode(g)
        g._mon_mode = 1
        Main._switch_mon_mode(g)
        self.assertEqual(len(g._pw.panes()), 3)


class QuitTest(unittest.TestCase):
    def stub(self, **fail):
        calls = []

        def part(name):
            def f(*_a, **_k):
                calls.append(name)
                if name in fail:
                    raise fail[name]
            f.__name__ = name
            return f
        g = SimpleNamespace(_quit=False, _GuiTasker=SimpleNamespace(quit=False),
                            monFrame=SimpleNamespace(sysMsg_to_monitor_task=part('sysmsg')),
                            _save_pacman=part('pacman'), _save_GUIvars=part('guivars'),
                            _save_pw_pos=part('pw_pos'),
                            guiChannels=SimpleNamespace(save_Channel_Vars=part('channel_vars')),
                            _block_ports_for_closing=part('block'), _splash_exit_start=part('splash'),
                            core_boot=SimpleNamespace(close_sound=part('close_sound'), close_core=part('close_core')),
                            dw_monitor=SimpleNamespace(stop=part('dw_stop')),
                            toplevel_manager=SimpleNamespace(destroy_win=part('toplevels')),
                            _getTabStr=lambda k: k)
        g.save_all_data = lambda save_cfg=True: Main.save_all_data(g, save_cfg)
        return g, calls

    def test_tk_error_in_pw_pos_still_saves_rest_and_closes(self):
        g, calls = self.stub(pw_pos=tk.TclError('sash index 1 out of range'))
        with self.assertLogs('PoPT', 'ERROR'):
            Main._destroy_win(g)
        for name in ('pacman', 'guivars', 'pw_pos', 'channel_vars', 'close_core'):
            self.assertIn(name, calls)
        self.assertTrue(g._quit)

    def test_any_save_error_never_skips_close_core(self):
        for bad in ('pacman', 'guivars', 'channel_vars', 'toplevels', 'dw_stop', 'sysmsg'):
            g, calls = self.stub(**{bad: RuntimeError('x')})
            with self.assertLogs('PoPT', 'ERROR'):
                Main._destroy_win(g)
            self.assertEqual(calls[-1], 'close_core', bad)
            self.assertIn('channel_vars', calls, bad) if bad != 'channel_vars' else None

    def test_clean_quit_order_unchanged(self):
        g, calls = self.stub()
        Main._destroy_win(g)
        self.assertEqual(calls, ['block', 'splash', 'close_sound', 'dw_stop', 'sysmsg', 'toplevels', 'sysmsg',
                                 'pacman', 'guivars', 'pw_pos', 'channel_vars', 'sysmsg', 'close_core'])


if __name__ == '__main__':
    unittest.main()
