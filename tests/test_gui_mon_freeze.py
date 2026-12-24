""" Monitor pause without loss (user 22.12., KOORDINATION>GUI-103 point 3): N frames during the pause -> after
resume exactly N, in order, also past the text monitor's line limit; a full pause buffer resumes with a hint,
nothing is dropped. Tk part: xvfb-run -a. """
import cli  # noqa: F401  (import order: avoids circular imports)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import mon_format
from gui.guiMain.frames import guiMain_MonFrame as mf
from gui.guiMain.guiMain_Tasker import GuiTasker
from gui.guiMain.mon_freeze import MonitorFreeze


def frames(first, n):
    return [{'from_call_str': 'MD1TES', 'to_call_str': 'TEST01', 'ctl_flag': 'UI', 'pid_hex': '0xf0', 'port': 0,
             'nr': first + i, 'port_conf': {'parm_PortNr': 0}} for i in range(n)]


def line_of(conf, *_a, **_k):
    return f"frame {conf['nr']}\n"


class TestModel(unittest.TestCase):
    def test_hold_and_thaw_in_order(self):
        fz = MonitorFreeze(max_lines=100, max_rows=100)
        fz.freeze()
        self.assertFalse(fz.hold(frames(0, 3), frames(0, 3), 3))
        self.assertFalse(fz.hold(frames(3, 2), frames(3, 2), 2))
        self.assertEqual(fz.held, 5)
        text, table, lines = fz.thaw()
        self.assertEqual([f['nr'] for f in text], [0, 1, 2, 3, 4])
        self.assertEqual([f['nr'] for f in table], [0, 1, 2, 3, 4])
        self.assertEqual(lines, 5)
        self.assertFalse(fz.frozen)
        self.assertEqual(fz.held, 0)

    def test_full_by_lines_or_rows(self):
        fz = MonitorFreeze(max_lines=10, max_rows=100)
        fz.freeze()
        self.assertTrue(fz.hold(frames(0, 2), frames(0, 2), 10))
        fz = MonitorFreeze(max_lines=100, max_rows=3)
        fz.freeze()
        self.assertTrue(fz.hold(frames(0, 3), frames(0, 3), 3))


class _Scroller:
    def __init__(self, text):
        self._text = text

    def at_end(self):
        return True

    def cut_top(self, n):
        self._text.delete('1.0', f'{n + 1}.0')

    def after_insert(self, *_a):
        pass


class TestTextMonitor(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.text = tk.Text(self.root)
        var = lambda v: SimpleNamespace(get=lambda: v)        # noqa: E731
        self.mon = SimpleNamespace(mon_txt=self.text, _gui_root=SimpleNamespace(mon_colors=None),
                                   _mon_dec_dist_var=var(False), _mon_dec_aprs_var=var(False),
                                   _mon_dec_nr_var=var(False), _mon_prp_dec_var=var('off'),
                                   _mon_dec_hex_var=var(False), _setting_mon_encoding=var('Auto'),
                                   _scroller=_Scroller(self.text))
        self.mon.monitor_q_task = lambda b, keep_lines=0: mf.MonitorFrame.monitor_q_task(self.mon, b, keep_lines)
        self.patch = mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=line_of)
        self.patch.start()
        self.limit = mock.patch.object(mf, 'PARAM_MAX_MON_LEN', 5)
        self.limit.start()

    def tearDown(self):
        self.patch.stop()
        self.limit.stop()
        self.root.destroy()

    def lines(self):
        return [x for x in self.text.get('1.0', 'end').split('\n') if x]

    def test_resume_keeps_every_frame_past_the_limit(self):
        self.mon.monitor_q_task(frames(0, 3))
        fz = MonitorFreeze()
        fz.freeze()
        held = frames(100, 12)                      # more than the line limit of 5
        fz.hold(held, held, mf.MonitorFrame.count_mon_lines(self.mon, held))
        text, _table, lines = fz.thaw()
        self.assertEqual(lines, 12)
        mf.MonitorFrame.monitor_resume_task(self.mon, (text, lines))
        self.assertEqual(self.lines()[-12:], [f'frame {100 + i}' for i in range(12)])
        self.mon.monitor_q_task(frames(200, 1))     # afterwards the normal limit again
        self.assertLessEqual(len(self.lines()), 5)


class TestTaskerHolds(unittest.TestCase):
    """ the tasker keeps the frames while paused: nothing goes to text or table, then all of them in order """
    def setUp(self):
        on = SimpleNamespace(get=lambda: True)
        self.calls = []
        self.batches = []
        self.root = SimpleNamespace(
            toplevel_manager=None, mon_filter=None, mon_port_on_vars={0: on},
            mon_tree_frame=SimpleNamespace(mon_pack_buff=[]), mon_freeze=MonitorFreeze(max_lines=50, max_rows=50),
            monFrame=SimpleNamespace(count_mon_lines=len, monitor_q_task='text'),
            monitor_tree_update=lambda b: self.calls.append(('table', [f['nr'] for f in b])),
            set_mon_frozen=lambda on, reason='': self.calls.append(('resume', reason)))
        self.tasker = GuiTasker.__new__(GuiTasker)
        self.tasker._gui_root = self.root
        self.root.ui_streams = SimpleNamespace(monitor_confs=lambda: self.batches.pop(0))     # Fern-GUI S2
        self.tasker.add_tasker_q = lambda fnc, arg=None, prio=True: self.calls.append((fnc, [f['nr'] for f in arg]))

    def test_paused_frames_are_held(self):
        self.root.mon_freeze.freeze()
        self.batches = [frames(0, 4), frames(4, 3)]
        self.tasker._monitor_task()
        self.tasker._monitor_task()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.root.mon_tree_frame.mon_pack_buff and len(self.root.mon_tree_frame.mon_pack_buff), 7)
        text, table, lines = self.root.mon_freeze.thaw()
        self.assertEqual([f['nr'] for f in text], list(range(7)))
        self.assertEqual(lines, 7)

    def test_full_buffer_resumes_with_hint(self):
        self.root.mon_freeze = MonitorFreeze(max_lines=5, max_rows=50)
        self.root.mon_freeze.freeze()
        self.batches = [frames(0, 6)]
        self.tasker._monitor_task()
        self.assertEqual(self.calls, [('resume', 'full')])

    def test_not_paused_unchanged(self):
        self.batches = [frames(0, 2)]
        self.tasker._monitor_task()
        self.assertEqual(self.calls, [('table', [0, 1]), ('text', [0, 1])])


class TestMainResume(unittest.TestCase):
    def test_set_mon_frozen_resumes_in_order(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        calls = []
        main = PoPT_GUI_Main.__new__(PoPT_GUI_Main)
        main.mon_freeze = MonitorFreeze()
        main.setting_mon_freeze = SimpleNamespace(value=False, set=lambda v: calls.append(('var', v)))
        main._getTabStr = lambda k: k + ' {}'
        main.sysMsg_to_monitor = lambda t: calls.append(('sys', t))
        main.monitor_tree_update = lambda b: calls.append(('table', [f['nr'] for f in b]))
        main.monFrame = SimpleNamespace(monitor_resume_task='resume')
        main._GuiTasker = SimpleNamespace(add_tasker_q=lambda f, a, p=True: calls.append(
            (f, [x['nr'] for x in a[0]], a[1], p)))
        main.set_mon_frozen(True)
        main.mon_freeze.hold(frames(0, 3), frames(0, 3), 3)
        main.set_mon_frozen(False)
        self.assertEqual(calls, [('var', True), ('sys', 'glb_mon_pause_on {}'), ('var', False),
                                 ('table', [0, 1, 2]), ('resume', [0, 1, 2], 3, False)])


if __name__ == '__main__':
    unittest.main()
