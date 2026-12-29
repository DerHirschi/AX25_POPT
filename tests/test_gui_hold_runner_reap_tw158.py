"""TW-158 (Testwache, R82): the message center's timers end with the window.
HoldRunner.stop(widget) took back late jobs with an after chain (_reap) that nobody cancelled: closed with a job
still running, or the thread just ending, its timer called a deleted command when Tk was gone ('invalid command
name ..._reap', in a later test or at PoPT's end). Now stop() waits STOP_JOIN_S for a thread that is just ending,
and a chain for a slow job ends with Tk (root <Destroy>: cancelled, the rest taken back in the Tk thread) - other
<Destroy> bindings of the root stay (Python 3.8's unbind(seq, funcid) would drop them all).
PortWriter.close() cancels the time-outs of running write steps; no on_done after it. Needs a display (xvfb).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import gc
import threading
import tkinter as tk
import unittest
from unittest import mock

from gui.bbs_gui.bbs_MSGcenter_gui import hold_view as hv
from gui.msgcenter import port_model as pm


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


def _timers(root):
    return set(root.tk.splitlist(root.tk.call('after', 'info')))


class _TkCase(unittest.TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)          # last: cycles go in the main thread
        self.root = _tk_root()
        self.addCleanup(self._destroy)

    def _destroy(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass                                # the test destroyed it already


class TestHoldRunnerStop(_TkCase):
    def test_quick_thread_leaves_no_timer(self):
        runner = hv.HoldRunner(name='TW158a')
        runner.submit(lambda: 1)
        before = _timers(self.root)
        runner.stop(self.root)
        self.assertFalse(runner.is_alive())
        self.assertEqual(_timers(self.root) - before, set())
        self.assertIsNone(runner._reap_bind)

    def test_slow_job_chain_ends_with_tk(self):
        gate, seen = threading.Event(), []
        runner = hv.HoldRunner(name='TW158b')
        self.addCleanup(gate.set)
        self.root.bind('<Destroy>', lambda e: seen.append(str(e.widget)), add='+')
        runner.submit(gate.wait, 5, on_done=lambda *_a: self.fail('no callback after stop'))
        with mock.patch.object(hv, 'STOP_JOIN_S', 0.01):
            runner.stop(self.root)
        self.assertTrue(runner.is_alive())
        self.assertIsNotNone(runner._reap_id)                   # the chain runs for the slow job
        self.root.destroy()
        self.assertIsNone(runner._reap_id)                      # ... and was cancelled with Tk
        self.assertIsNone(runner._reap_bind)
        self.assertIn('.', seen)                                # the other <Destroy> binding still ran
        gate.set()
        runner._thread.join(2)
        self.assertFalse(runner.is_alive())

    def test_chain_ends_when_the_thread_ends(self):
        gate = threading.Event()
        runner = hv.HoldRunner(name='TW158c')
        self.addCleanup(gate.set)
        marker = []
        self.root.bind('<Destroy>', lambda e: marker.append(1), add='+')
        runner.submit(gate.wait, 5)
        with mock.patch.object(hv, 'STOP_JOIN_S', 0.01):
            runner.stop(self.root)
        gate.set()
        runner._thread.join(2)
        for _ in range(50):
            if runner._reap_id is None:
                break
            self.root.after(hv.POLL_MS + 10)
            self.root.update()
        self.assertIsNone(runner._reap_id)
        self.assertIsNone(runner._reap_bind)
        self.assertEqual(runner._done.qsize(), 0)               # the late job was taken back in this thread
        self.root.destroy()
        self.assertEqual(marker, [1])                           # the binding of others survived the unbind


class TestPortWriterClose(_TkCase):
    def test_close_cancels_the_write_timeouts(self):
        done = []
        writer = pm.PortWriter(object(), self.root.after)
        before = _timers(self.root)
        with mock.patch.object(pm, 'core_call_then', return_value=True):
            writer.run([('set_new', ('MD1ABC-1', True))], lambda *a: done.append(a))
        self.assertEqual(len(_timers(self.root) - before), 1)  # the WRITE_WAIT_MS time-out of the step
        writer.close()
        self.assertEqual(_timers(self.root) - before, set())
        self.assertEqual(done, [])

    def test_no_on_done_after_close(self):
        done, calls = [], []
        writer = pm.PortWriter(object(), self.root.after)
        with mock.patch.object(pm, 'core_call_then', side_effect=lambda o, n, cb, **a: calls.append(cb) or True):
            writer.run([('set_new', ('MD1ABC-1', True)), ('set_new', ('MD1ABC-2', True))], lambda *a: done.append(a))
            writer.close()
            calls[0](True, '')                                 # a late answer after the window closed
        self.assertEqual((len(calls), done), (1, []))


if __name__ == '__main__':
    unittest.main()
