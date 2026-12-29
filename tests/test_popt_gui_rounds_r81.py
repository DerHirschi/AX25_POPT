"""
R81 "close GUI only" (KOORDINATION>PLAN-HEADLESS-43), the PoPT.py/console side: the window closes, the core runs on,
the console prompt ([B] quit, [G] start GUI, [S] status) waits, [G] builds the window again with the same core -
twice in a row without leaking threads; the menu item is greyed out without a terminal. Window and core are
stand-ins here (their own tests: DEV-GUI, DEV-Core).
"""
import argparse
import threading
import time
import unittest

import PoPT
from core.console_prompt import ConsolePrompt, HEAD_GUI_OFF
from core.headless import ShutdownRequest, run_core


class _Tty:
    def __init__(self, tty):
        self._tty = tty

    def isatty(self):
        return self._tty


class _Core:
    def __init__(self):
        self.is_running = True
        self.detached = 0
        self.attached = 0
        self.closed = 0

    def gui_detached(self):
        self.detached += 1

    def gui_attached(self):
        self.attached += 1
        return self.attached > self.busy

    busy = 0

    def close_popt(self):
        self.closed += 1
        self.is_running = False


class _Win:
    def __init__(self, closed_only):
        self.gui_only_closed = closed_only


def _args(**kw):
    ns = argparse.Namespace(no_prompt=False, heartbeat=0)
    ns.__dict__.update(kw)
    return ns


class _Prompt:
    """ a prompt that answers at once: 'g' (start GUI) or 'b' (quit) """

    def __init__(self, shutdown, gui_start, answer):
        self._shutdown, self._gui_start, self._answer = shutdown, gui_start, answer
        self.stopped = False

    def start(self):
        if self._answer == 'g':
            self._gui_start()
        else:
            self._shutdown.request('test')

    def stop(self):
        self.stopped = True


class TestGuiOnlyState(unittest.TestCase):
    def test_terminal(self):
        self.assertEqual(PoPT.gui_only_state(_args(), _Tty(True), _Tty(True)), 'ok')

    def test_no_terminal_greyed(self):
        self.assertEqual(PoPT.gui_only_state(_args(), _Tty(False), _Tty(True)), 'no_console')
        self.assertEqual(PoPT.gui_only_state(_args(), _Tty(True), _Tty(False)), 'no_console')

    def test_no_prompt_greyed(self):
        self.assertEqual(PoPT.gui_only_state(_args(no_prompt=True), _Tty(True), _Tty(True)), 'no_prompt')


class TestGuiRounds(unittest.TestCase):
    def _run(self, wins, answers):
        core, shutdown = _Core(), ShutdownRequest(exit_fnc=lambda code: None)
        calls, answers = [], list(answers)

        def gui_main(c, stop_request=None, gui_only=None):
            self.assertIs(c, core)
            calls.append(gui_only)
            win = wins.pop(0)
            if not win.gui_only_closed:
                c.close_popt()          # the window's normal end closes the core
            return win

        def factory(c, sd, gui_start):
            return _Prompt(sd, gui_start, answers.pop(0))

        rc = PoPT._gui_rounds(core, shutdown, _args(), gui_main=gui_main, prompt_factory=factory)
        return rc, core, shutdown, calls

    def test_normal_end(self):
        rc, core, _sd, calls = self._run([_Win(False)], [])
        self.assertEqual(rc, 'closed')
        self.assertEqual((core.detached, core.attached, core.closed, len(calls)), (0, 0, 1, 1))

    def test_twice_again_then_window_quits(self):
        before = set(threading.enumerate())
        rc, core, _sd, calls = self._run([_Win(True), _Win(True), _Win(False)], ['g', 'g'])
        self.assertEqual(rc, 'closed')
        self.assertEqual((core.detached, core.attached, core.closed, len(calls)), (2, 2, 1, 3))
        time.sleep(0.05)
        self.assertEqual({t for t in threading.enumerate() if t.is_alive()} - before, set())

    def test_quit_from_console(self):
        rc, core, sd, _calls = self._run([_Win(True)], ['b'])
        self.assertEqual(rc, 'closed')
        self.assertEqual((core.detached, core.attached, core.closed), (1, 0, 1))
        self.assertTrue(sd.done.is_set())

    def test_failed_rebuild_back_to_console(self):
        core, shutdown = _Core(), ShutdownRequest(exit_fnc=lambda code: None)
        seq, answers = [_Win(True), RuntimeError('no display'), _Win(False)], ['g', 'g']

        def gui_main(c, stop_request=None, gui_only=None):
            item = seq.pop(0)
            if isinstance(item, Exception):
                raise item
            if not item.gui_only_closed:
                c.close_popt()
            return item

        rc = PoPT._gui_rounds(core, shutdown, _args(), gui_main=gui_main,
                              prompt_factory=lambda c, sd, gs: _Prompt(sd, gs, answers.pop(0)))
        self.assertEqual(rc, 'closed')
        self.assertEqual(core.closed, 1)
        self.assertEqual(core.detached, 2)

    def test_busy_core_no_second_driver(self):
        core, shutdown = _Core(), ShutdownRequest(exit_fnc=lambda code: None)
        core.busy = 1                   # the first hand-back fails: no window, [G] again
        wins, answers, calls = [_Win(True), _Win(False)], ['g', 'g'], []

        def gui_main(c, stop_request=None, gui_only=None):
            calls.append(1)
            w = wins.pop(0)
            if not w.gui_only_closed:
                c.close_popt()
            return w

        rc = PoPT._gui_rounds(core, shutdown, _args(), gui_main=gui_main,
                              prompt_factory=lambda c, sd, gs: _Prompt(sd, gs, answers.pop(0)))
        self.assertEqual(rc, 'closed')
        self.assertEqual((core.detached, core.attached, len(calls)), (1, 2, 2))

    def test_first_window_error_raises(self):
        core, shutdown = _Core(), ShutdownRequest(exit_fnc=lambda code: None)

        def gui_main(c, stop_request=None, gui_only=None):
            raise RuntimeError('broken')

        with self.assertRaises(RuntimeError):
            PoPT._gui_rounds(core, shutdown, _args(), gui_main=gui_main)
        self.assertTrue(shutdown.done.is_set())


class TestRunCoreGuiRequest(unittest.TestCase):
    def test_gui_request_keeps_core(self):
        core, sd, ev = _Core(), ShutdownRequest(exit_fnc=lambda code: None), threading.Event()
        ev.set()
        self.assertEqual(run_core(core, sd, poll=0.01, gui_request=ev), 'gui')
        self.assertEqual(core.closed, 0)
        self.assertFalse(sd.done.is_set())

    def test_stop_closes(self):
        core, sd = _Core(), ShutdownRequest(exit_fnc=lambda code: None)
        sd.request('test')
        self.assertIsNone(run_core(core, sd, poll=0.01, gui_request=threading.Event()))
        self.assertEqual(core.closed, 1)


class TestConsoleMenu(unittest.TestCase):
    """ the prompt with a stdin stand-in """

    def _prompt(self, lines, gui_start=None):
        sd, out, it = ShutdownRequest(exit_fnc=lambda code: None), [], iter(lines)

        def inp(_text):
            try:
                return next(it)
            except StopIteration:
                raise EOFError

        p = ConsolePrompt(sd, status=lambda: 'ports 1/1', gui_start=gui_start, desktop=True, inp=inp,
                          out=out.append, loggers=(), head=HEAD_GUI_OFF)
        return p, sd, out

    def test_text_names_all_three(self):
        p, _sd, _out = self._prompt([], gui_start=lambda: None)
        text = p.prompt_text()
        self.assertIn(HEAD_GUI_OFF, text)
        for item in ('[B]', '[G]', '[S]'):
            self.assertIn(item, text)

    def test_repeats_until_choice_then_gui(self):
        started = []
        p, sd, out = self._prompt(['', 'x', 's', 'g', 's'], gui_start=lambda: started.append(1))
        p._loop()
        self.assertEqual(started, [1])
        self.assertIn('Unknown answer.', out)
        self.assertIn('ports 1/1', out)
        self.assertEqual(out.count('ports 1/1'), 1)     # the reader ended after [G]: the last 's' not read
        self.assertFalse(sd.is_set())

    def test_quit_asks(self):
        p, sd, out = self._prompt(['b', 'n', 'b', 'y'])
        p._loop()
        self.assertIn('Not stopped.', out)
        self.assertTrue(sd.is_set())


if __name__ == '__main__':
    unittest.main()
