"""
PRIO 111 (user, KOORDINATION>GUI-226, DEV-GUI/berichte/SKIZZE_PRIO111_MONITOR_FILTER_VERLAUF.md): the monitor
filter works on the history too. One store of raw frames and system lines (gui/guiMain/mon_history.py) for text
and table; a change of filter, port switch or decoder switch draws it again, one chunk per Tk round (no hang with
10000 frames: measured per chunk); the pause keeps only its mark (no copies) and a filter change during it draws
the paused view again; resume draws what came, filtered as then. Tk part: xvfb-run -a. Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import MON_BATCH_TO_PROCESS, MON_HISTORY_MAX
from gui.guiMain import mon_format
from gui.guiMain import mon_history as mh
from gui.guiMain.frames import guiMain_MonFrame as mf
from gui.guiMain.mon_filter_model import MonitorFilter
from gui.guiMain.mon_freeze import MonitorFreeze

ON = SimpleNamespace(get=lambda: True)
OFF = SimpleNamespace(get=lambda: False)


def frame(nr, port=0, fm='MD1AAA', to='MD2BBB'):
    return {'from_call_str': fm, 'to_call_str': to, 'ctl_flag': 'UI', 'pid_hex': '0xf0', 'port': port, 'nr': nr,
            'port_conf': {'parm_PortNr': port}}


def line_of(conf, mon_conf, *_a, **_k):
    return f"frame {conf['nr']}{' aprs' if mon_conf.get('aprs_dec') else ''}\n"


# ------------------------------------------------------------------ the model
class TestHistory(unittest.TestCase):
    def test_frames_only_when_iterated_and_the_oldest_go(self):
        h = mh.MonHistory(maxlen=4)
        h.append(frame(0))
        h.add_sys('SYS x\n')
        for i in (1, 2, 3):
            h.append(frame(i))
        self.assertEqual([f['nr'] for f in h], [1, 2, 3])          # the oldest frame went, sys line too
        self.assertEqual((len(h), h.total, h.dropped, h.maxlen), (4, 5, 1, 4))

    def test_entries_until_a_mark(self):
        h = mh.MonHistory(maxlen=3)
        for i in range(2):
            h.append(frame(i))
        mark = h.mark()
        for i in range(2, 5):
            h.append(frame(i))
        self.assertEqual(h.entries(mark), [])                     # the paused view is gone from memory
        h = mh.MonHistory(maxlen=10)
        for i in range(5):
            h.append(frame(i))
        self.assertEqual([e['nr'] for e in h.entries(3)], [0, 1, 2])
        self.assertEqual(h.frames_after(3), 2)
        self.assertEqual(MON_HISTORY_MAX, 10000)
        self.assertEqual(mh.MonHistory().maxlen, MON_HISTORY_MAX)

    def test_replay_plan(self):
        entries = [frame(i, port=i % 2) for i in range(10)]
        entries.insert(4, {mh.SYS: 'S\n'})
        keep = mh.frame_filter({0: ON, 1: OFF}, None)
        plan, shown, seen = mh.replay_plan(entries, keep, 100, 2)
        self.assertEqual(plan, [('frames', [entries[0], entries[2]]), (mh.SYS, 'S\n'),
                                ('frames', [entries[5], entries[7]]), ('frames', [entries[9]])])
        self.assertEqual((shown, seen), (5, 10))
        plan, shown, _seen = mh.replay_plan(entries, keep, 2, 80)   # only the newest
        self.assertEqual([f['nr'] for _k, p in plan for f in p], [6, 8])

    def test_frame_filter(self):
        flt = MonitorFilter({'enabled': True, 'calls': {'mode': 'show', 'patterns': ['MD3CCC'],
                                                        'fields': ['from', 'to']}})
        keep = mh.frame_filter({0: ON}, flt)
        self.assertTrue(keep(frame(1, fm='MD3CCC')))
        self.assertFalse(keep(frame(2)))
        self.assertFalse(keep(frame(3, port=5, fm='MD3CCC')))     # no switch for the port: not shown (as live)


class TestFreeze(unittest.TestCase):
    def test_full_before_the_history_loses_frames_of_the_pause(self):
        fz = MonitorFreeze(max_raw=MON_HISTORY_MAX)
        fz.freeze(7)
        self.assertFalse(fz.hold(0, 0, raw=MON_HISTORY_MAX - 1))
        self.assertTrue(fz.hold(0, 0, raw=1))
        self.assertEqual(fz.thaw()[0], 7)


# ------------------------------------------------------------------ the text monitor (Tk)
class _Scroller:
    def __init__(self, text):
        self._text = text

    def at_end(self):
        return True

    def cut_top(self, n):
        self._text.delete('1.0', f'{n + 1}.0')

    def after_insert(self, *_a):
        pass


class TkBase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.text = tk.Text(self.root)
        self.aprs = tk.BooleanVar(self.root, value=False)
        var = lambda v: SimpleNamespace(get=lambda: v)        # noqa: E731
        self.hist = mh.MonHistory()
        self.ports = {0: tk.BooleanVar(self.root, value=True), 1: tk.BooleanVar(self.root, value=True)}
        self.gui = SimpleNamespace(mon_colors=None, mon_history=self.hist, mon_port_on_vars=self.ports,
                                   mon_filter=None)
        mon = mf.MonitorFrame.__new__(mf.MonitorFrame)
        mon.__dict__.update(mon_txt=self.text, _gui_root=self.gui, _mon_dec_dist_var=var(False),
                            _mon_dec_aprs_var=self.aprs, _mon_dec_nr_var=var(False), _mon_prp_dec_var=var('off'),
                            _mon_dec_hex_var=var(False), _setting_mon_encoding=var('Auto'),
                            _scroller=_Scroller(self.text), _redraw=None, _redraw_gen=0, redraw_stats={},
                            _getTabStr=lambda k: {'mon_hist_redrawn': 'shown {} of {}',
                                                  'mon_hist_older_gone': 'older gone'}.get(k, k))
        self.steps = []
        mon.after = lambda _ms, fnc: self.steps.append(fnc)
        self.mon = mon
        p = mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=line_of)
        p.start()
        self.addCleanup(p.stop)

    def run_steps(self, limit=10000):
        n = 0
        while self.steps and n < limit:
            self.steps.pop(0)()
            n += 1
        return n

    def lines(self):
        return [x for x in self.text.get('1.0', 'end').split('\n') if x]

    def live(self, frames):
        for f in frames:
            self.hist.append(f)
        mf.MonitorFrame.monitor_q_task(self.mon, frames)


class TestRedraw(TkBase):
    def test_port_off_and_filter_on_the_history(self):
        self.live([frame(i, port=i % 2, fm='MD3CCC' if i == 4 else 'MD1AAA') for i in range(6)])
        self.ports[1].set(False)
        self.assertTrue(mf.MonitorFrame.redraw_history(self.mon, hint=True))
        self.run_steps()
        self.assertEqual(self.lines(), [self.lines()[0], 'frame 0', 'frame 2', 'frame 4'])
        self.assertIn('shown 3 of 6', self.lines()[0])
        self.gui.mon_filter = MonitorFilter({'enabled': True, 'calls': {'mode': 'show', 'patterns': ['MD3CCC'],
                                                                         'fields': ['from']}})
        mf.MonitorFrame.redraw_history(self.mon)
        self.run_steps()
        self.assertEqual(self.lines(), ['frame 4'])
        self.gui.mon_filter = None                  # filter off: everything again
        self.ports[1].set(True)
        mf.MonitorFrame.redraw_history(self.mon)
        self.run_steps()
        self.assertEqual(self.lines(), [f'frame {i}' for i in range(6)])

    def test_decoder_switch_draws_the_history_again(self):
        self.live([frame(0), frame(1)])
        self.assertEqual(self.lines(), ['frame 0', 'frame 1'])
        self.aprs.set(True)
        mf.MonitorFrame.redraw_history(self.mon)
        self.run_steps()
        self.assertEqual(self.lines(), ['frame 0 aprs', 'frame 1 aprs'])

    def test_system_lines_stay_in_place(self):
        self.live([frame(0)])
        with mock.patch.object(mf, 'datetime') as dt:
            dt.now.return_value.strftime.return_value = '12:00:00'
            mf.MonitorFrame.sysMsg_to_monitor_task(self.mon, 'hello')
        self.live([frame(1)])
        self.ports[0].set(False)
        mf.MonitorFrame.redraw_history(self.mon)
        self.run_steps()
        self.assertEqual(self.lines(), ['SYS 12:00:00: *** hello'])

    def test_one_chunk_per_round(self):
        self.live([frame(i) for i in range(MON_BATCH_TO_PROCESS * 3 + 5)])
        mf.MonitorFrame.redraw_history(self.mon)
        self.assertEqual(self.lines(), [])          # cleared, nothing drawn before the first round
        sizes = []
        while self.steps:
            self.steps.pop(0)()
            sizes.append(len(self.lines()))
        steps = [b - a for a, b in zip([0] + sizes, sizes)]
        self.assertEqual(steps[:4], [MON_BATCH_TO_PROCESS] * 3 + [5])
        self.assertEqual(self.mon.redraw_stats['chunks'], 4)
        self.assertEqual(self.mon.redraw_stats['frames'], MON_BATCH_TO_PROCESS * 3 + 5)

    def test_live_frames_wait_for_the_redraw(self):
        self.live([frame(i) for i in range(MON_BATCH_TO_PROCESS + 1)])
        mf.MonitorFrame.redraw_history(self.mon)
        self.steps.pop(0)()
        self.live([frame(900)])                     # comes while the redraw runs
        mf.MonitorFrame.sysMsg_to_monitor_task(self.mon, 'meanwhile')
        self.run_steps()
        got = self.lines()
        self.assertEqual(got[:MON_BATCH_TO_PROCESS + 1], [f'frame {i}' for i in range(MON_BATCH_TO_PROCESS + 1)])
        self.assertEqual(got[-2], 'frame 900')
        self.assertIn('meanwhile', got[-1])
        self.assertFalse(self.mon.redrawing)

    def test_a_new_redraw_ends_the_old(self):
        self.live([frame(i) for i in range(MON_BATCH_TO_PROCESS * 2)])
        mf.MonitorFrame.redraw_history(self.mon)
        self.steps.pop(0)()
        self.live([frame(999)])                     # in the history and in the old redraw's tail
        self.ports[0].set(False)
        mf.MonitorFrame.redraw_history(self.mon)
        self.run_steps()
        self.assertEqual(self.lines(), [])          # neither the old chunks nor its tail come back

    def test_older_gone_named(self):
        self.gui.mon_history = self.hist = mh.MonHistory(maxlen=3)
        self.live([frame(i) for i in range(5)])
        mf.MonitorFrame.redraw_history(self.mon, hint=True)
        self.run_steps()
        self.assertIn('older gone', self.lines()[0])
        self.assertEqual(self.lines()[1:], ['frame 2', 'frame 3', 'frame 4'])

    def test_without_history_nothing(self):
        self.gui.mon_history = None
        self.assertFalse(mf.MonitorFrame.redraw_history(self.mon))


class TestPause(TkBase):
    def test_paused_view_filtered_again_and_resume_draws_the_rest(self):
        self.live([frame(0, port=0), frame(1, port=1)])
        fz = MonitorFreeze()
        fz.freeze(self.hist.mark())
        for f in (frame(2, port=0), frame(3, port=1)):
            self.hist.append(f)                     # the tasker: into the history only
        self.ports[1].set(False)                    # changed during the pause
        mf.MonitorFrame.redraw_history(self.mon, until=fz.mark)
        self.run_steps()
        self.assertEqual(self.lines(), ['frame 0'])     # the paused view, filtered anew; nothing of the pause
        mark, _rows, _lines = fz.thaw()
        mf.MonitorFrame.monitor_resume_task(self.mon, mark)
        self.run_steps()
        self.assertEqual(self.lines(), ['frame 0', 'frame 2'])

    def test_resume_leaves_system_lines_of_the_pause(self):
        self.live([frame(0)])
        mark = self.hist.mark()
        mf.MonitorFrame.sysMsg_to_monitor_task(self.mon, 'paused')     # shown at once, as before
        self.hist.append(frame(1))
        mf.MonitorFrame.monitor_resume_task(self.mon, mark)
        self.run_steps()
        got = self.lines()
        self.assertEqual(len(got), 3)
        self.assertIn('paused', got[1])
        self.assertEqual(got[2], 'frame 1')


class TestTable(unittest.TestCase):
    def tree(self, frozen=False, mark=0):
        from gui.guiMain.frames.guiMain_MonTreeFrame import MonitorTreeFrame
        hist = mh.MonHistory()
        drawn = []
        gui = SimpleNamespace(mon_port_on_vars={0: ON, 1: OFF}, mon_filter=None,
                              mon_freeze=SimpleNamespace(frozen=frozen, mark=mark),
                              monitor_tree_update=lambda b: drawn.extend(f['nr'] for f in b))
        tf = MonitorTreeFrame.__new__(MonitorTreeFrame)
        tf.__dict__.update(_gui_root=gui, mon_pack_buff=hist, _mon_tree=SimpleNamespace(
            get_children=lambda: [], delete=lambda *_a: None))
        for i in range(6):
            hist.append(frame(i, port=i % 2))
        hist.add_sys('SYS x\n')
        return tf, drawn

    def test_rebuild_from_the_history(self):
        tf, drawn = self.tree()
        tf.rebuild()
        self.assertEqual(drawn, [0, 2, 4])

    def test_paused_table_up_to_the_mark(self):
        tf, drawn = self.tree(frozen=True, mark=3)
        tf.rebuild()
        self.assertEqual(drawn, [0, 2])

    def test_shares_the_main_windows_history(self):
        from gui.guiMain.frames import guiMain_MonTreeFrame as tm
        src = open(tm.__file__, encoding='utf-8').read()
        self.assertIn("hist = getattr(gui_root_cl, 'mon_history', None)", src)
        self.assertNotIn('deque(', src)             # no second store of frames


# ------------------------------------------------------------------ main window wiring
class TestMainWindow(unittest.TestCase):
    def main(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        main = PoPT_GUI_Main.__new__(PoPT_GUI_Main)
        self.after = []
        main.main_win = SimpleNamespace(after=lambda ms, fnc: self.after.append((ms, fnc)) or 'id1',
                                        after_cancel=lambda _i: None)
        main._mon_redraw_after = None
        main.mon_freeze = MonitorFreeze()
        main.monFrame = mock.Mock()
        main.mon_tree_frame = mock.Mock()
        return main

    def test_requests_come_together(self):
        main = self.main()
        for _ in range(3):
            main.request_mon_redraw()
        self.assertEqual(len(self.after), 1)
        self.after[0][1]()
        main.monFrame.redraw_history.assert_called_once_with(until=None, hint=True)
        main.mon_tree_frame.rebuild.assert_called_once()
        main.request_mon_redraw()
        self.assertEqual(len(self.after), 2)        # a new request after the redraw ran

    def test_paused_redraw_up_to_the_mark(self):
        main = self.main()
        main.mon_freeze.freeze(12)
        main.mon_redraw()
        main.monFrame.redraw_history.assert_called_once_with(until=12, hint=True)

    def test_set_mon_filter_redraws_at_once(self):
        main = self.main()
        main._update_mon_filter_views = lambda: None
        main.set_mon_filter({'enabled': False})
        main.monFrame.redraw_history.assert_called_once()
        self.assertEqual(self.after, [])

    def test_switches_traced(self):
        from gui.guiMain import guiMain as gm
        src = open(gm.__file__, encoding='utf-8').read()
        self.assertIn("var.trace_add('write', lambda *_a: self.request_mon_redraw())     # PRIO 111", src)
        for name in ('mon_dec_aprs_var', 'mon_dec_nr_var', 'mon_dec_dist_var', 'mon_dec_hex_var',
                     'mon_prp_dec_var', 'setting_mon_encoding'):
            self.assertIn(f'self.{name}', src[src.index('a decoder switch changes how'):][:600])

    def test_port_var_traced(self):
        try:
            root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        root.withdraw()
        self.addCleanup(root.destroy)
        main = self.main()
        main.main_win = root
        main.mon_port_on_vars = {}
        asked = []
        main.request_mon_redraw = lambda: asked.append(1)
        var = main.mon_port_on_var(3)
        var.set(False)
        self.assertEqual(asked, [1])


# ------------------------------------------------------------------ time per chunk, real formatting
class TestTimePerChunk(unittest.TestCase):
    def test_full_history_in_chunks(self):
        """ 10000 real frames (UI, APRS position) formatted chunk by chunk as the redraw does; the time per
        chunk is printed (pi_suite measures it on the Pis too) """
        from ax25.ax25_l2.ax25dec_enc import AX25Frame
        from tests.device_fakes import ui_frame_bytes
        raw = ui_frame_bytes('MD1AAA', 'APRS', b'!4903.50N/07201.75W-PoPT test position')
        ax = AX25Frame()
        ax.decode_ax25frame(raw)
        conf = dict(ax.get_frame_conf())
        conf.update(port=0, tx=False, port_conf={'parm_PortNr': 0, 'parm_PortName': 'P0'})
        entries = [dict(conf) for _ in range(MON_HISTORY_MAX)]
        plan, shown, _seen = mh.replay_plan(entries, mh.frame_filter({0: ON}, None), MON_HISTORY_MAX,
                                            MON_BATCH_TO_PROCESS)
        mon_conf = mon_format.mon_conf_from(distance=True, aprs_dec=True, nr_dec=True, prp_dec='1')
        worst, total = 0.0, 0.0
        for _kind, part in plan:
            t0 = time.monotonic()
            mon_format.format_batch(part, mon_conf, None, [], pacsat=True)
            ms = (time.monotonic() - t0) * 1000.0
            worst, total = max(worst, ms), total + ms
        print(f'\n[prio111] {shown} frames, {len(plan)} chunks of {MON_BATCH_TO_PROCESS}: '
              f'max {worst:.1f} ms a chunk, {total:.0f} ms in all')
        self.assertEqual(shown, MON_HISTORY_MAX)
        self.assertEqual(len(plan), -(-MON_HISTORY_MAX // MON_BATCH_TO_PROCESS))
        self.assertLess(worst, 1000.0)              # far above the measured value; a hang would be seconds


if __name__ == '__main__':
    unittest.main()
