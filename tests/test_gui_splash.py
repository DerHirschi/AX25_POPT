import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GUI-71: splash at PoPT exit and port reinit – Tk-free model and (with a display) the windows."""
import os
import threading
import tkinter as tk
import unittest

from core.shutdown_steps import ShutdownCoordinator, ShutdownStep
from gui.splash_model import SplashState, ReinitWatch, MAX_LINES
from tests.display_ok import display_ok


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def ev(phase, scope=None, step='bbs', texts=(), remaining=5.0):
    return {'phase': phase, 'scope': scope, 'step': step, 'texts': list(texts), 'remaining': remaining}


class TestSplashState(unittest.TestCase):
    def test_exit_wait_and_done(self):
        st = SplashState(None)
        self.assertTrue(st.on_event(ev('begin', texts=['Forward an MD2XYZ'], remaining=5.0)))
        self.assertTrue(st.on_event(ev('wait', texts=['Forward an MD2XYZ'], remaining=2.0)))
        snap = st.snapshot()
        self.assertEqual(snap['waiting'], ['Forward an MD2XYZ'])
        self.assertAlmostEqual(snap['fraction'], 0.4)
        self.assertTrue(st.is_waiting)
        st.on_event(ev('done', step='', remaining=1.0))
        snap = st.snapshot()
        self.assertEqual(snap['waiting'], [])
        self.assertIsNone(snap['fraction'])
        self.assertFalse(st.is_waiting)
        self.assertTrue(st.had_wait)

    def test_longest_step_counts(self):
        """CORE>GUI-3: steps have their own limits (disconnect_all 10 s, others 5 s); the window shows the
        longest time still left, not the time of whichever step reported last."""
        st = SplashState(None)
        st.on_event(ev('begin', step='disconnect_all', texts=['L2 MD2XYZ (Port 0)'], remaining=10.0))
        st.on_event(ev('begin', step='bbs', texts=['Forward an TEST01'], remaining=5.0))
        self.assertEqual(st.snapshot()['remaining'], 10.0)
        st.on_event(ev('wait', step='disconnect_all', texts=['L2 MD2XYZ (Port 0)'], remaining=8.0))
        st.on_event(ev('wait', step='bbs', texts=['Forward an TEST01'], remaining=3.0))
        snap = st.snapshot()
        self.assertEqual(snap['remaining'], 8.0)
        self.assertAlmostEqual(snap['fraction'], 0.8)
        st.on_event(ev('force', step='disconnect_all', texts=['L2 MD2XYZ (Port 0)'], remaining=0.0))
        self.assertEqual(st.snapshot()['remaining'], 3.0)       # only bbs is left
        st.on_event(ev('wait', step='bbs', texts=[], remaining=2.0))
        self.assertEqual(st.snapshot()['remaining'], 2.0)       # nothing waits: time of the event
        st.on_event(ev('done', step='', remaining=0.0))
        self.assertIsNone(st.snapshot()['remaining'])

    def test_other_scope_and_garbage_ignored(self):
        st = SplashState(None)
        self.assertFalse(st.on_event(ev('begin', scope=3, texts=['x'])))
        self.assertFalse(st.on_event('nonsense'))
        self.assertTrue(st.on_event({'phase': 'wait', 'scope': None, 'remaining': 'bad'}))
        self.assertEqual(st.snapshot()['waiting'], [])

    def test_force_and_lines(self):
        st = SplashState(None)
        st.on_event(ev('begin', texts=['Forward an MD2XYZ']))
        st.on_event(ev('force', texts=['Forward an MD2XYZ'], remaining=0.0))
        self.assertEqual(st.snapshot()['forced'], ['Forward an MD2XYZ'])
        for i in range(MAX_LINES + 3):
            st.add_line(f'line {i}')
        st.add_line(f'line {MAX_LINES + 2}')          # same as the last one: dropped
        st.add_line('   ')
        lines = st.snapshot()['lines']
        self.assertEqual(len(lines), MAX_LINES)
        self.assertEqual(lines[-1], f'line {MAX_LINES + 2}')


class TestReinitWatch(unittest.TestCase):
    def test_only_waiting_reinits_want_a_window(self):
        clock = Clock()
        rw = ReinitWatch(clock=clock, hold=1.5)
        self.assertFalse(rw.on_event(ev('begin', scope=None)))           # exit is not a reinit
        rw.on_event(ev('begin', scope=2, texts=[]))                      # nothing to wait for
        rw.on_event(ev('done', scope=2, step=''))
        self.assertEqual(rw.wanted(), [])
        rw.on_event(ev('begin', scope=1, texts=['Forward an MD2XYZ']))
        self.assertEqual(rw.wanted(), [1])
        rw.on_event(ev('done', scope=1, step=''))
        clock.t += 1.0
        self.assertEqual(rw.wanted(), [1])                               # short hold
        clock.t += 1.0
        self.assertEqual(rw.wanted(), [])
        rw.forget_done()
        self.assertIsNone(rw.state(1))

    def test_new_reinit_gets_a_new_state(self):
        clock = Clock()
        rw = ReinitWatch(clock=clock)
        rw.on_event(ev('begin', scope=1, texts=['a']))
        rw.on_event(ev('done', scope=1, step=''))
        first = rw.state(1)
        rw.on_event(ev('begin', scope=1, texts=['b']))
        self.assertIsNot(rw.state(1), first)
        self.assertEqual(rw.state(1).snapshot()['waiting'], ['b'])

    def test_with_the_real_coordinator(self):
        class Step(ShutdownStep):
            name = 'fake'

            def __init__(self):
                self.left = 2

            def pending(self, port_id=None):
                self.left -= 1
                return ['Forward an MD2XYZ'] if self.left > 0 else []
        coord = ShutdownCoordinator(deadline=5, poll=0.01, sleep=lambda s: None)
        coord.register(Step())
        rw = ReinitWatch()
        exit_state = SplashState(None)
        coord.add_listener(rw.on_event)
        coord.add_listener(exit_state.on_event)
        coord.run(port_id=4)
        self.assertTrue(rw.state(4).had_wait)
        self.assertEqual(exit_state.snapshot()['version'], 0)            # exit state saw nothing


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestSplashWindows(unittest.TestCase):
    def setUp(self):
        from gui import guiSplash
        self.mod = guiSplash
        self.root = tk.Tk()
        self.coord = ShutdownCoordinator()
        self.ctl = guiSplash.SplashController(self.root, self.coord)

    def tearDown(self):
        self.ctl.close()
        self.root.destroy()

    def _pump(self, ms=700):
        end = [False]
        self.root.after(ms, lambda: end.__setitem__(0, True))
        while not end[0]:
            self.root.update()

    def test_reinit_window_opens_and_closes(self):
        self.ctl._reinit = ReinitWatch(hold=0.2)
        t = threading.Thread(target=self.coord._emit, args=('begin', 1, 'bbs', ['Forward an MD2XYZ'], 5.0))
        t.start()
        t.join()
        self._pump()
        self.assertEqual(list(self.ctl._reinit_wins), [1])
        win = self.ctl._reinit_wins[1]
        self.assertIn('MD2XYZ', win._wait_var.get())
        self.coord._emit('done', 1, '', [], 0.0)
        self._pump(1200)
        self.assertEqual(self.ctl._reinit_wins, {})

    def test_exit_and_start_look_alike(self):
        """GUI-90: exit splash like the start splash - logo, no frame; reinit windows keep the frame."""
        self.ctl.start_exit()
        win = self.ctl._exit_win
        self.assertTrue(win.is_frameless)
        self.assertTrue(win.overrideredirect())
        self.assertIsNotNone(win.logo)                       # gui/popt_logo_128.png is in the repository
        start = self.mod.StartSplash(self.root, '2.127.x')
        try:
            self.assertTrue(start.is_frameless)
            self.assertTrue(start._win.overrideredirect())
            self.assertIsNotNone(start.logo)
        finally:
            start.close()
        reinit = self.mod.SplashWin(self.root, 'Port 1', SplashState(1))
        try:
            self.assertFalse(reinit.is_frameless)
            self.assertFalse(reinit.overrideredirect())
            self.assertIsNone(reinit.logo)
        finally:
            reinit.destroy()

    def test_never_topmost(self):
        """R25A MUSS-1/SOLL-2: neither splash stays above every program."""
        self.ctl.start_exit()
        self.assertFalse(int(self.ctl._exit_win.attributes('-topmost')))
        start = self.mod.StartSplash(self.root)
        try:
            self.assertFalse(int(start._win.attributes('-topmost')))
        finally:
            start.close()

    def test_exit_window_closes_itself_when_the_shutdown_hangs(self):
        now = [100.0]
        win = self.mod.SplashWin(self.root, 'x', SplashState(None), plain=True, max_s=30, clock=lambda: now[0])
        now[0] = 129.0
        win._poll()
        self.assertTrue(win.winfo_exists())
        now[0] = 130.0
        win._poll()
        self.assertFalse(self.root.winfo_children())             # gone, poll timer cancelled

    def test_exit_time_limit_follows_the_setting(self):
        from unittest import mock
        with mock.patch.object(self.mod.POPT_CFG, 'get_CFG_by_key', return_value={'disconnect_timeout': 25}):
            self.assertEqual(self.mod.exit_max_s(), 25 + self.mod.EXIT_EXTRA_S)
        with mock.patch.object(self.mod.POPT_CFG, 'get_CFG_by_key', side_effect=KeyError('x')):
            self.assertEqual(self.mod.exit_max_s(), 10 + self.mod.EXIT_EXTRA_S)

    def test_frameless_exit_window_is_lifted_now_and_then(self):
        from unittest import mock
        now = [0.0]
        win = self.mod.SplashWin(self.root, 'x', SplashState(None), plain=True, clock=lambda: now[0])
        with mock.patch.object(win, 'lift') as lift:
            now[0] = 0.5
            win._poll()
            now[0] = 2.5
            win._poll()
            win._poll()
        self.assertEqual(lift.call_count, 1)
        win.destroy()

    def test_without_logo_and_without_frameless(self):
        from unittest import mock
        with mock.patch.object(self.mod, 'logo_image', return_value=None):
            self.ctl.start_exit()
        win = self.ctl._exit_win
        self.assertIsNone(win.logo)                          # only the text
        with mock.patch.object(tk.Toplevel, 'overrideredirect', side_effect=tk.TclError('no')):
            start = self.mod.StartSplash(self.root)
        try:
            self.assertFalse(start.is_frameless)             # keeps its frame, still shown
            self.assertIsNotNone(start._win)
        finally:
            start.close()

    def test_exit_window_shows_lines_and_wait(self):
        self.ctl.add_line('ignored before exit')
        self.ctl.start_exit()
        self.ctl.add_line('Closing BBS')
        self.coord._emit('begin', None, 'bbs', ['Forward an MD2XYZ'], 5.0)
        self.coord._emit('wait', None, 'bbs', ['Forward an MD2XYZ'], 2.5)
        self._pump(500)
        win = self.ctl._exit_win
        self.assertEqual(win._lines_var.get(), 'Closing BBS')
        self.assertIn('MD2XYZ', win._wait_var.get())
        self.assertEqual(int(float(win._bar.cget('value'))), 500)
        self.root.destroy()                                  # main window takes the splash with it
        self.root = tk.Tk()                                  # for tearDown


    def test_start_window_without_event_loop(self):
        self.root.withdraw()
        start = self.mod.StartSplash(self.root, 'Version 9.9.9')
        start.step('splash_start_icons')
        self.assertTrue(start._win.winfo_ismapped())                 # drawn by update_idletasks only
        self.assertEqual(start._step_var.get(), self.mod._tr('splash_start_icons'))
        start.close()
        start.close()                                                # twice is fine
        start.step('splash_start_win')                               # after close: nothing happens
        self.root.deiconify()



class TestSplashNeverStopsClosing(unittest.TestCase):
    """Review R17b: a splash error must never keep PoPT from closing (close_popt) or hide the main window."""

    def test_exit_start_and_lines_swallow_any_error(self):
        from types import SimpleNamespace
        from gui.guiMain.guiMain import PoPT_GUI_Main

        def boom(*_a):
            raise RuntimeError('splash broken')
        fake = SimpleNamespace(splash=SimpleNamespace(start_exit=boom, add_line=boom), _logTag='GUI-Main: ',
                               _getTabStr=lambda k: k)
        with self.assertLogs('PoPT', level='ERROR'):
            PoPT_GUI_Main._splash_exit_start(fake)           # no exception: _destroy_win goes on to close_popt
        with self.assertLogs('PoPT', level='ERROR'):
            PoPT_GUI_Main.splash_line(fake, 'Closing BBS')

    def test_controller_methods_never_raise(self):
        from gui import guiSplash
        ctl = guiSplash.SplashController.__new__(guiSplash.SplashController)     # nothing set up: every call fails
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertIsNone(ctl.start_exit())
        with self.assertLogs('PoPT', level='ERROR'):
            ctl.on_event({'phase': 'begin', 'scope': 1})
        ctl.exit_state = 'not a state'
        with self.assertLogs('PoPT', level='ERROR'):
            ctl.add_line('x')


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestSplashErrorsWithDisplay(unittest.TestCase):
    def test_reinit_watch_survives_an_error(self):
        from gui import guiSplash
        root = tk.Tk()
        try:
            ctl = guiSplash.SplashController(root, None)
            calls = []

            def bad_once():
                calls.append(1)
                if len(calls) == 1:
                    raise RuntimeError('first round fails')
            ctl._watch_once = bad_once
            with self.assertLogs('PoPT', level='ERROR'):
                ctl._watch()
            self.assertIsNotNone(ctl._watch_after)                   # rescheduled
            ctl._watch()
            self.assertEqual(len(calls), 2)
            ctl.close()
        finally:
            root.destroy()

    def test_main_window_shows_again_after_an_init_error(self):
        from gui import guiSplash
        from gui.guiMain.guiMain import PoPT_GUI_Main
        holder = {}

        class Broken(PoPT_GUI_Main):
            def _init_and_run(self, popt_handler):
                self.main_win = holder['win'] = tk.Tk()
                self.main_win.withdraw()
                self._start_splash = guiSplash.StartSplash(self.main_win, 'Version 0')
                raise ValueError('init failed')
        with self.assertRaises(ValueError):
            Broken(None)
        win = holder['win']
        try:
            self.assertEqual(win.state(), 'normal')
            self.assertEqual([w for w in win.winfo_children() if isinstance(w, tk.Toplevel)], [])   # splash closed
        finally:
            win.destroy()


if __name__ == '__main__':
    unittest.main()
