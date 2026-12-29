import cli  # noqa: F401  (import order: avoids circular imports)
""" R81 'close the GUI only' (PLAN-HEADLESS>CORE-42, KOORDINATION>PLAN-HEADLESS-43): the Tk window goes, the core runs
on - its beat moves to an own thread (PoPTCoreTasker.start_own, popt_core.gui_detached) and back to the thread
that builds the GUI again (stop_own, gui_attached). Twice there and back without a thread left; never two beats:
a round that does not end within the deadline keeps the own thread beating and gui_attached says False. Tk-free,
the rounds are counted by a stand-in (no real task runs). """
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import cfg_notices
from core import core_tasker as ct
from core.popt_core import PoPTCore


def wait(cond, budget=3.0):
    end = time.monotonic() + budget
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def own_threads():
    return [t for t in threading.enumerate() if t.name == 'core_tasker' and t.is_alive()]


class Handler:
    def __init__(self):
        self.is_running = True
        self.ui_tasker_thread = None
        self.ui_jobs = SimpleNamespace(on_fast=None)
        self.ui_rounds = 0

    def ui_task(self):
        self.ui_rounds += 1


class _Base(unittest.TestCase):
    def tasker(self, round_s=0.0):
        handler = Handler()
        with mock.patch.object(ct.POPT_CFG, 'load_guiPARM_main', return_value={}):
            tasker = ct.PoPTCoreTasker(handler, gui_app=True)
        tasker.rounds = []

        def round_():
            tasker.rounds.append(threading.current_thread())
            if round_s:
                time.sleep(round_s)
        tasker.popt_core_task = round_

        def end():
            handler.is_running = False
            tasker.stop(timeout=5)
        self.addCleanup(end)
        return handler, tasker


class Tasker(_Base):
    def test_twice_there_and_back_no_thread_left(self):
        before = len(own_threads())
        handler, tasker = self.tasker()
        main = threading.current_thread()
        self.assertIs(handler.ui_tasker_thread, main)       # gui_app: the Tk thread beats
        for _ in range(2):
            self.assertTrue(tasker.start_own())
            self.assertTrue(wait(lambda: len(tasker.rounds) > 0))
            own = tasker.rounds[-1]
            self.assertIsNot(own, main)
            self.assertIs(handler.ui_tasker_thread, own)
            self.assertEqual(handler.ui_jobs.on_fast, tasker.wake_ui)     # fast UI jobs wake the own thread
            self.assertTrue(tasker.stop_own())
            self.assertFalse(own.is_alive())
            self.assertIs(handler.ui_tasker_thread, main)
            self.assertIsNone(handler.ui_jobs.on_fast)                   # as with the GUI before
            self.assertTrue(handler.is_running)                          # the core never stopped
            n = len(tasker.rounds)
            time.sleep(ct.ROUND_PAUSE_S + 0.1)
            self.assertEqual(len(tasker.rounds), n)                      # no beat left in another thread
            tasker.rounds.clear()
        self.assertEqual(len(own_threads()), before)

    def test_idempotent(self):
        _handler, tasker = self.tasker()
        self.assertTrue(tasker.stop_own())                  # none ran: fine
        self.assertTrue(tasker.start_own())
        th = tasker._tasker_th
        self.assertTrue(tasker.start_own())
        self.assertIs(tasker._tasker_th, th)                # one thread only
        self.assertTrue(tasker.stop_own())
        self.assertTrue(tasker.stop_own())

    def test_a_round_over_the_deadline_keeps_beating(self):
        handler, tasker = self.tasker(round_s=0.6)
        self.assertTrue(tasker.start_own())
        self.assertTrue(wait(lambda: len(tasker.rounds) > 0))
        self.assertFalse(tasker.stop_own(timeout=0.1))      # the round runs: no GUI now
        th = tasker._tasker_th
        self.assertTrue(th.is_alive())
        n = len(tasker.rounds)
        self.assertTrue(wait(lambda: len(tasker.rounds) > n, 3.0))       # it beats on
        self.assertEqual(handler.ui_jobs.on_fast, tasker.wake_ui)
        self.assertTrue(tasker.stop_own(timeout=5))
        self.assertFalse(th.is_alive())

    def test_the_core_ends_while_the_gui_is_gone(self):
        handler, tasker = self.tasker()
        self.assertTrue(tasker.start_own())
        self.assertTrue(wait(lambda: len(tasker.rounds) > 0))
        th = tasker._tasker_th
        handler.is_running = False                          # [B] / a signal: close_popt
        self.assertTrue(tasker.stop(timeout=5))
        self.assertFalse(th.is_alive())

    def test_not_after_the_end(self):
        handler, tasker = self.tasker()
        handler.is_running = False
        self.assertFalse(tasker.start_own())
        self.assertEqual(own_threads(), [])

    def test_a_fast_job_wakes_the_own_thread(self):
        handler, tasker = self.tasker()
        self.assertTrue(tasker.start_own())
        self.assertTrue(wait(lambda: len(tasker.rounds) > 0))
        time.sleep(0.02)
        n = handler.ui_rounds
        handler.ui_jobs.on_fast()
        self.assertTrue(wait(lambda: handler.ui_rounds > n, ct.ROUND_PAUSE_S / 2))


class Core(_Base):
    def core(self):
        handler, tasker = self.tasker()
        core = SimpleNamespace(is_running=True, _core_tasker=tasker, _gui=object(), ui_tasker_thread=None,
                               set_gui=mock.Mock())
        handler.is_running = True
        return core, handler, tasker

    def test_detached_and_attached(self):
        core, _handler, tasker = self.core()
        with mock.patch.object(cfg_notices, 'set_sink') as sink:
            self.assertTrue(PoPTCore.gui_detached(core))
        self.assertIsNone(core._gui)
        core.set_gui.assert_called_once_with(None)          # the window's subscription is gone
        sink.assert_called_once_with(None)                  # notices kept again until a window comes
        self.assertTrue(tasker.own_running())
        self.assertTrue(PoPTCore.gui_attached(core))
        self.assertFalse(tasker.own_running())
        self.assertIs(core.ui_tasker_thread, threading.current_thread())

    def test_detached_twice_no_effect(self):
        """ PLAN-HEADLESS>CORE-44: guiMain calls it in the Tk thread after the loop ended (before root.destroy),
        PoPT.py once more after - the second call changes nothing; the window is dropped before the beat moves """
        core, _handler, tasker = self.core()
        order = []
        core.set_gui = mock.Mock(side_effect=lambda gui=None: order.append(('set_gui', tasker.own_running())))
        with mock.patch.object(cfg_notices, 'set_sink'):
            self.assertTrue(PoPTCore.gui_detached(core))
            th = tasker._tasker_th
            self.assertTrue(PoPTCore.gui_detached(core))
        self.assertIs(tasker._tasker_th, th)                # one own thread
        self.assertEqual(order[0], ('set_gui', False))      # the window was gone before the own thread ran
        self.assertEqual(len([t for t in threading.enumerate() if t.name == 'core_tasker' and t.is_alive()]), 1)
        self.assertTrue(PoPTCore.gui_attached(core))

    def test_not_when_the_core_ends(self):
        core, _handler, tasker = self.core()
        core.is_running = False
        with mock.patch.object(cfg_notices, 'set_sink'):
            self.assertFalse(PoPTCore.gui_detached(core))
        self.assertFalse(PoPTCore.gui_attached(core))
        self.assertFalse(tasker.own_running())


if __name__ == '__main__':
    unittest.main()
