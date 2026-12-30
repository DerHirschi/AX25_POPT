"""KOORDINATION (live v.100 30.12.): after "close GUI only" the core stood still 15 min - a core thread freed Tk
variables of the closed window, each Variable.__del__ waited ~1 s for a Tk main loop (stack ui_snapshots.refresh ->
plain()). gui/guiMain/tk_del_guard.py: the __del__ of Variable, Image (PhotoImage) and Font call Tcl only in the Tk
thread; the interpreter objects are kept (never deleted in a core thread). Real core, real window, closed with
close_gui_only, then built again. Without the guard (R82 head) the core thread needs about 1 s per variable."""
import cli  # noqa: F401  (import order)
import gc
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest

from tests.display_ok import display_ok

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
N_VARS = 60
MAX_S = 5.0             # the core thread's collection: without the guard about N_VARS seconds


def _work_dir(base):
    work = os.path.join(base, 'w')
    os.makedirs(os.path.join(work, 'data'))
    for entry in os.listdir(ROOT):
        if entry not in ('data', '.git') and not entry.startswith('.'):
            os.symlink(os.path.join(ROOT, entry), os.path.join(work, entry))
    for sub in ('help', 'image', 'sound'):
        if os.path.isdir(os.path.join(ROOT, 'data', sub)):
            os.symlink(os.path.join(ROOT, 'data', sub), os.path.join(work, 'data', sub))
    return work


class TestGuard(unittest.TestCase):
    def test_every_tcl_calling_del_is_wrapped(self):
        import inspect
        import tkinter.font
        from gui.guiMain import tk_del_guard as g
        g.install()
        for cls in (tk.Variable, tk.StringVar, tk.IntVar, tk.BooleanVar, tk.DoubleVar, tk.Image, tk.PhotoImage,
                    tk.BitmapImage, tkinter.font.Font):
            self.assertTrue(hasattr(cls.__del__, '__wrapped__'), cls)
        # no other class of tkinter has a __del__ of its own that calls Tcl (tkinter.dnd: not used by PoPT)
        own = sorted(n for n, c in vars(tk).items() if inspect.isclass(c) and '__del__' in vars(c))
        self.assertEqual(own, ['Image', 'Variable'])
        self.assertFalse(g.install())                           # once; the thread is updated all the same

    def test_another_thread_calls_nothing(self):
        from gui.guiMain import tk_del_guard as g
        g.install()
        calls = []

        class Fake:
            pass
        wrapped = g._guard(lambda self: calls.append(threading.current_thread().name), lambda self: ('x', 0, '', ()))
        th = threading.Thread(target=lambda: wrapped(Fake()), name='core-x')
        th.start()
        th.join()
        self.assertEqual(calls, [])
        wrapped(Fake())
        self.assertEqual(calls, [threading.current_thread().name])

    @unittest.skipUnless(display_ok(), 'needs a display (xvfb)')
    def test_left_out_while_the_gui_runs_is_done_by_the_tk_thread(self):
        """ CORE>GUI-57: a variable another thread let go is unset in Tcl by the Tk thread's next round """
        from gui.guiMain import tk_del_guard as g
        root = tk.Tk()
        root.withdraw()
        try:
            g.install(root.tk)
            box = [tk.StringVar(root, value='x')]
            name = str(box[0])
            th = threading.Thread(target=box.clear, name='core-y')
            th.start()
            th.join()
            exists = lambda: bool(root.tk.getboolean(root.tk.call('info', 'exists', name)))   # noqa: E731
            self.assertTrue(exists())                           # not touched from the other thread
            g._LATER.append(('var', object(), 'gc_other_interp', ()))    # CORE>GUI-59: of another interpreter
            self.assertEqual(g.drain(), 1)                      # the other one dropped without a call
            self.assertEqual(len(g._LATER), 0)
            self.assertFalse(exists())
        finally:
            g.stop()
            root.destroy()
        self.assertEqual(len(g._LATER), 0)

    def test_the_tasker_installs_it_with_the_interpreter(self):
        import inspect
        from gui.guiMain import guiMain_Tasker
        src = inspect.getsource(guiMain_Tasker.GuiTasker.start_tk_gc)
        self.assertIn("tk_del_guard.install(getattr(self._gui_main_win, 'tk', None))", src)
        self.assertIn("self._guarded('gc_before_destroy', gc.collect)", inspect.getsource(guiMain_Tasker.GuiTasker))
        with open(os.path.join(ROOT, 'PoPT.py'), encoding='utf-8') as fh:
            text = fh.read()
        self.assertIn('del win\n', text)
        self.assertLess(text.index('del win\n'), text.index('_drop_tk_rests()\n        logger.info("PoPT: GUI closed'))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb)')
class TestNoMainLoop(unittest.TestCase):
    """ DEV-Core's reproduction (CORE>GUI-57/58): Tk without a running main loop, Tk variables freed in another
    thread - by the GC (each in a cycle) and by reference counting. Without the guard 1.0 s per variable """
    N = 20

    def setUp(self):
        from gui.guiMain import tk_del_guard
        self.root = tk.Tk()
        self.root.withdraw()
        tk_del_guard.install(self.root.tk)
        self.addCleanup(self.root.destroy)
        self.addCleanup(tk_del_guard.stop)

    def other_thread(self, fnc) -> float:
        out = {}

        def run():
            t0 = time.perf_counter()
            fnc()
            out['s'] = time.perf_counter() - t0
        th = threading.Thread(target=run, name='core-z')
        th.start()
        th.join(60)
        return out.get('s', 99.0)

    def test_gc_in_another_thread(self):
        holder = []
        for _ in range(self.N):
            c = {'v': tk.StringVar(self.root, value='x')}
            c['self'] = c
            holder.append(c)
        del holder, c
        was = gc.isenabled()
        gc.disable()
        try:
            self.assertLess(self.other_thread(gc.collect), 0.5)
        finally:
            if was:
                gc.enable()

    def test_last_reference_in_another_thread(self):
        box = [tk.StringVar(self.root, value='x') for _ in range(self.N)]
        self.assertLess(self.other_thread(box.clear), 0.5)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb)')
class TestCloseGuiOnlyWithARealCore(unittest.TestCase):
    def test_core_thread_frees_tk_rests_at_once_and_the_gui_opens_again(self):
        with tempfile.TemporaryDirectory(prefix='gui_tkdel_') as base:
            proc = subprocess.run([sys.executable, os.path.join(HERE, 'gui_only_core_gc_tkdel.py')],
                                  cwd=_work_dir(base), env=dict(os.environ, GO_ROOT=ROOT, GO_VARS=str(N_VARS)),
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        lines = [ln for ln in proc.stdout.splitlines() if ln.startswith('RESULT ')]
        out = proc.stdout[-3000:] + proc.stderr[-3000:]
        self.assertEqual(proc.returncode, 0, out)
        self.assertEqual(len(lines), 1, out)
        got = json.loads(lines[0][len('RESULT '):])
        self.assertTrue(got['closed1'] and got['closed2'], got)
        self.assertFalse(got['core_ended'], got)                        # the core ran on
        self.assertTrue(got['gc_enabled_after_close'], got)             # the headless core collects again
        self.assertIsNotNone(got['core_thread_s'], got)
        refcount_s, gc_s = got['core_thread_s']
        self.assertLess(refcount_s, MAX_S, got)                         # the last reference let go there
        self.assertLess(gc_s, MAX_S, got)                               # the GC there: no core standing still
        self.assertGreaterEqual(got['skipped'], 2 * N_VARS, got)
        self.assertTrue(got['tcl_unset_in_tk_thread'], got)              # opened again: __del__ works there
        self.assertNotIn('Tcl_AsyncDelete', out)


if __name__ == '__main__':
    unittest.main()
