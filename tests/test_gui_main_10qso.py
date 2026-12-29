""" Bug hunt main window (KOORDINATION, 22.12.): 10 ports (MAX_PORTS) as INTERN pairs, 10 busy channels, window,
theme and language changes at run time. Two faults found:
1. channel buttons: packed by their text, 10 calls needed ~700 px of the 536 px of the left part at 1280x720 -
   channels 8 to 10 were cut off. Now the same share for every channel, a call that does not fit is shortened (…).
2. monitor on/off per port: made only for the ports open at the start. A port set up later (settings, no
   restart) had its frames dropped with an ERROR each; a configured port that did not open at the start lost its
   stored 'monitor off' on the next save. Calls invented (MD1xxx). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import unittest
from tkinter import font as tkfont
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.frames import guiMain_ChBtnFrame as cb
from gui.guiMain.guiMain_Tasker import GuiTasker
from log_assert import assert_no_logs
from tests.display_ok import display_ok


class _Gui:
    channel_index = 1

    def __init__(self, conns):
        self.conns = conns
        self.vars = {}

    @property
    def ui_client(self):
        # Fern-GUI S2: the channel buttons read the snapshots channels/channel_states, built by the core's code
        from gui_fake_client import CoreRowsClient
        return CoreRowsClient(lambda: self.conns)

    def get_ch_var(self, ch_index=0):
        return self.vars.setdefault(ch_index, SimpleNamespace(new_data_tr=False))

    def switch_channel(self, ch):
        pass


def conn(call):
    return SimpleNamespace(to_call_str=call, is_link=False, pipe=None, comp_link=None)


class TkCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class TestFitText(TkCase):
    def test_short_long_and_before_layout(self):
        font = tkfont.Font(root=self.root, family='TkDefaultFont', size=9)
        self.assertEqual(cb.fit_text('MD1BBB', font, 500), 'MD1BBB')
        short = cb.fit_text('L>MD1BBB-15', font, font.measure('L>MD1…'))
        self.assertTrue(short.endswith('…') and short.startswith('L>MD1'), short)
        self.assertLessEqual(font.measure(short), font.measure('L>MD1…'))
        self.assertEqual(cb.fit_text('MD1BBB', font, 1), 'MD1BBB')      # not laid out yet: whole text
        self.assertEqual(cb.fit_text('MD1BBB', font, 3), 'M')


class TestTenChannels(TkCase):
    def build(self, width, conns):
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        top.geometry(f'{width}x40+0+0')
        frame = cb.ChBtnFrame(_Gui(conns), top)
        frame.pack(fill='x')
        frame.ch_btn_status_update()
        for _ in range(3):
            top.update()
        return top, frame

    def test_ten_calls_all_visible_in_the_left_part_at_1280(self):
        calls = {ch: conn(f'MD1B{ch:02d}-15' if ch % 2 else 'MD1AAA') for ch in range(1, 11)}
        top, frame = self.build(536, calls)
        widths = []
        for ch in range(1, 11):
            btn = frame._con_btn_dict[ch][0]
            self.assertTrue(btn.winfo_ismapped(), ch)
            self.assertLessEqual(btn.winfo_x() + btn.winfo_width(), frame.winfo_width(), ch)
            widths.append(btn.winfo_width())
            font = tkfont.Font(font=btn.cget('font'))
            self.assertLessEqual(font.measure(frame.shown_text(ch)), btn.winfo_width(), ch)
        self.assertLessEqual(max(widths) - min(widths), 1)              # the same share for every channel
        self.assertTrue(any(frame.shown_text(ch).endswith('…') for ch in range(1, 11)))
        self.assertEqual(frame._full_text[1], 'MD1B01-15')
        self.assertEqual(frame._tip_text(1), 'MD1B01-15')               # tooltip: the whole call
        self.assertEqual(frame._tip_text(2) if frame.shown_text(2) == 'MD1AAA' else '', '')

    def test_wide_enough_shows_whole_calls_and_free_numbers(self):
        top, frame = self.build(1400, {3: conn('MD1AAA')})
        self.assertEqual(frame.shown_text(3), 'MD1AAA')
        self.assertEqual(frame.shown_text(4), '4')
        self.assertEqual(frame._tip_text(3), '')                        # whole call shown: no tooltip
        top.geometry('300x40')
        for _ in range(3):
            top.update()
        self.assertNotEqual(frame.shown_text(3), 'MD1AAA')              # narrower: shortened
        top.geometry('1400x40')
        for _ in range(3):
            top.update()
        self.assertEqual(frame.shown_text(3), 'MD1AAA')                 # wide again: whole call

    def test_channel_freed_shows_its_number(self):
        conns = {2: conn('MD1AAA')}
        top, frame = self.build(800, conns)
        conns.clear()
        frame.ch_btn_status_update()
        self.assertEqual(frame.shown_text(2), '2')


class TestMonitorPortVars(TkCase):
    def gui(self, on):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        g = SimpleNamespace(main_win=self.root, mon_port_on_vars=dict(on), mon_tree_frame=SimpleNamespace(
            mon_pack_buff=[]), mon_filter=None, toplevel_manager=None, monFrame=SimpleNamespace(monitor_q_task='q'))
        g.mon_port_on_var = lambda pid: PoPT_GUI_Main.mon_port_on_var(g, pid)
        g.monitor_tree_update = lambda b: None
        return g

    def run_task(self, gui, frames):
        queued = []
        gui.ui_streams = SimpleNamespace(monitor_confs=lambda: frames)        # Fern-GUI S2: the monitor stream
        fake = SimpleNamespace(_gui_root=gui,
                               _logTag='T: ', add_tasker_q=lambda fn, batch, prio: queued.append(batch))
        fake._guarded = lambda name, fn, *a: GuiTasker._guarded(fake, name, fn, *a)
        fake._report_exc = mock.Mock()
        GuiTasker._monitor_task(fake)
        return queued

    def test_port_set_up_after_the_start_is_shown_without_error(self):
        gui = self.gui({0: tk.BooleanVar(self.root, value=True)})
        frames = [{'port': 3, 'from_call_str': 'MD1AAA', 'to_call_str': 'MD1BBB'}]
        with assert_no_logs(self, 'PoPT', level='ERROR'):
            queued = self.run_task(gui, frames)
        self.assertEqual(queued, [frames])
        self.assertTrue(gui.mon_port_on_vars[3].get())
        gui.mon_port_on_vars[3].set(False)                              # switched off like any other port
        self.assertEqual(self.run_task(gui, [dict(frames[0])]), [[]])

    def test_bad_port_id_still_reported(self):
        gui = self.gui({})
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(self.run_task(gui, [{'port': -1}]), [[]])

    def test_configured_port_not_open_keeps_monitor_off(self):
        """ port 2 configured but not open at the start, stored 'monitor off': kept (was dropped, then lost) """
        from cfg.popt_config import POPT_CFG
        from gui.guiMain.mon_filter_model import normalize_ports_off
        from gui.guiMain.guiMain import PoPT_GUI_Main
        g = SimpleNamespace(main_win=self.root, mon_port_on_vars={})
        with mock.patch.object(POPT_CFG, 'get_port_CFGs', return_value={0: {}, 2: {}}):
            for port_id in sorted(set(POPT_CFG.get_port_CFGs())):           # as in PoPT_GUI_Main.__init__
                PoPT_GUI_Main.mon_port_on_var(g, port_id)
        self.assertEqual(normalize_ports_off([2], g.mon_port_on_vars), [2])

    def test_init_takes_configured_ports(self):
        """ the constructor line itself (source check: building the whole main window needs the core) """
        import inspect
        from gui.guiMain import guiMain
        src = inspect.getsource(guiMain)
        # S2 (GUI-177): the configured ports only, the core's ports are not asked during the build
        # S2 rest (R57): read over the window's config mirror
        self.assertIn('for port_id in sorted(set(mirror_of(self).get_port_CFGs())):', src)
        # the method name is no attribute of the window too (first try was 'mon_port_var', a StringVar of the
        # monitor: with ports configured the start would have failed - the smoke has none)
        self.assertNotRegex(src, r'self\.mon_port_on_var\s*=')
        self.assertTrue(callable(getattr(guiMain.PoPT_GUI_Main, 'mon_port_on_var', None)))
        from gui.guiMain.frames import guiMain_TabbedSideFrame as side
        self.assertIn('sorted(self._root_class.mon_port_on_vars)', inspect.getsource(side))


if __name__ == '__main__':
    unittest.main()
