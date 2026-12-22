""" Icon bar (user 22.12., KOORDINATION>GUI-117): the init symbol counts the running inits and goes off only
OFF_DELAY seconds after the last one ended (no flicker between ports); the web icon is '☁' (U+2601, BMP).
Tk only for the fit test (xvfb-run -a). """
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import tkinter as tk
import types
import unittest
from unittest import mock

from core.port_manager import PortManager
from gui.guiMain import init_indicator as ii
from gui.guiMain.frames import guiMain_AlarmFrame as af
from gui.gui_classes.guiCL_status_icons import STAT_FRAME_DEF_STAT_KEY, StatusFrame


class _Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class TestIndicator(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.ind = ii.InitIndicator(off_delay=1.5, clock=self.clock)

    def test_idle_at_first(self):
        self.assertFalse(self.ind.busy())

    def test_counts_and_goes_off_late(self):
        self.ind.begin()
        self.ind.begin()                                    # two ports at once
        self.ind.end()
        self.clock.now += 10
        self.assertTrue(self.ind.busy())                    # one still runs
        self.ind.end()
        self.clock.now += 1.0
        self.assertTrue(self.ind.busy())                    # within the delay
        self.ind.begin()                                    # the next port: no gap, no flicker
        self.clock.now += 5
        self.assertTrue(self.ind.busy())
        self.ind.end()
        self.clock.now += 1.6
        self.assertFalse(self.ind.busy())

    def test_end_without_begin_never_negative(self):
        self.ind.end()
        self.ind.end()
        self.assertEqual(self.ind.running, 0)
        self.ind.begin()
        self.assertTrue(self.ind.busy())                    # one begin is enough after stray ends
        self.ind.end()
        self.clock.now += 2
        self.assertFalse(self.ind.busy())

    def test_threads(self):
        def work():
            for _ in range(500):
                self.ind.begin()
                self.ind.end()
        threads = [threading.Thread(target=work) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.ind.running, 0)

    def test_default_delay_one_to_two_seconds(self):
        self.assertTrue(1.0 <= ii.OFF_DELAY <= 2.0)


class TestIconBar(unittest.TestCase):
    def frame(self):
        clock = _Clock()
        bar = types.SimpleNamespace(set_icon_state=mock.Mock())
        frame = types.SimpleNamespace(init_indicator=ii.InitIndicator(clock=clock), _init_shown=True,
                                      _status_frame=bar)
        frame.init_indicator.begin()                        # the start, as in __init__
        frame._init_icon_tasker = lambda: af.AlarmIconFrame._init_icon_tasker(frame)
        return frame, bar, clock

    def test_symbol_follows_the_count(self):
        frame, bar, clock = self.frame()
        af.AlarmIconFrame.set_diesel(frame, True)               # a port re-init during the start
        af.AlarmIconFrame.set_diesel(frame, False)              # start done
        bar.set_icon_state.assert_not_called()              # still one init running
        af.AlarmIconFrame.set_diesel(frame, False)              # re-init done
        bar.set_icon_state.assert_not_called()              # delay
        clock.now += 2
        frame._init_icon_tasker()
        frame._init_icon_tasker()
        bar.set_icon_state.assert_called_once_with('diesel', False)      # once, on the change
        af.AlarmIconFrame.set_diesel(frame, True)
        bar.set_icon_state.assert_called_with('diesel', True)            # on at once

    def test_web_symbol(self):
        cfg = af.STATUS_FRM_CFG['icon_cfg']['web']['state_cfg'][STAT_FRAME_DEF_STAT_KEY]
        self.assertEqual(cfg['symbol'], '☁')
        self.assertLessEqual(ord(cfg['symbol']), 0xFFFF)                 # BMP: Tk under Python 3.8

    def test_web_icon_fits(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(root.destroy)
        frame = tk.Frame(root)
        frame.pack()
        bar = StatusFrame(frame, status_frame_cfg=af.STATUS_FRM_CFG)
        root.update_idletasks()
        web = bar.icon_tab['web'].icon
        self.assertEqual(web.cget('text'), '☁')
        others = max(i.icon.winfo_reqheight() for n, i in bar.icon_tab.items() if n != 'web')
        self.assertLessEqual(web.winfo_reqheight(), others)                  # the bar does not get higher
        self.assertLessEqual(web.winfo_reqwidth(), 40)


class TestPortReinit(unittest.TestCase):
    def pm(self, started=True, fail=False):
        api = mock.Mock()
        calls = []
        api.set_diesel.side_effect = lambda on=True: calls.append(('diesel', on))

        def add_thread(_th):
            calls.append(('thread', started))
            return started

        def reinit(pid):
            calls.append(('reinit', pid))
            if fail:
                raise RuntimeError('device gone')
        pm = types.SimpleNamespace(_popt_handler=types.SimpleNamespace(api=api),
                                   _thread_manager=types.SimpleNamespace(add_thread=add_thread),
                                   _reinit_lock=threading.RLock(), _reinit_port=reinit)
        pm._reinit_port_th = lambda pid: PortManager._reinit_port_th(pm, pid)
        return pm, calls

    def test_on_before_the_thread_off_when_done(self):
        pm, calls = self.pm()
        PortManager.reinit_port(pm, 3)
        PortManager._reinit_port_th(pm, 3)
        self.assertEqual(calls, [('diesel', True), ('thread', True), ('reinit', 3), ('diesel', False)])

    def test_off_also_after_an_error_or_no_thread(self):
        pm, calls = self.pm(fail=True)
        with self.assertRaises(RuntimeError):
            PortManager._reinit_port_th(pm, 1)
        self.assertEqual(calls[-1], ('diesel', False))
        pm, calls = self.pm(started=False)
        PortManager.reinit_port(pm, 1)
        self.assertEqual(calls, [('diesel', True), ('thread', False), ('diesel', False)])


if __name__ == '__main__':
    unittest.main()
