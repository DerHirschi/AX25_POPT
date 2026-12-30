"""Tk objects of the tests must be freed in the main thread.

Many GUI tests leave Tk objects (roots, variables, widgets, images) in reference cycles, e.g. through closures over
the test case. Python's cyclic GC then frees them whenever it runs next - often in a background thread of a later
test (CFG writer, core threads). Freeing a Tcl interpreter outside its thread aborts the whole run:
``Tcl_AsyncDelete: async handler deleted by the wrong thread`` (DEV-DB: 2 of 6 full runs).

``install()`` (done on import) marks every test that creates a Tk object and, as soon as unittest has released
that test (TestSuite._removeTestAtIndex), runs ``gc.collect()`` in the main thread; again when a whole class or
module suite with Tk objects is released (setUpClass fixtures). Tests without Tk cost nothing.
The test module test_tk_main_thread_gc.py imports this, so a full ``discover`` run always has it (unittest imports
every test module before the first test runs). Single GUI test modules can import it too.

TK-GC1 (r42, Testwache): a collect at the end of a test is not enough. A cycle that becomes garbage later - when a
helper thread of the test ends and drops the last outside reference (BBS HoldRunner) - was freed by the automatic
GC in whatever thread allocated next ('main thread is not in main loop' 820x, then the abort). So, like the GUI
itself (gui/guiMain/tk_gc.py, PRIO 28), the automatic GC is off for the whole run and the cyclic GC runs only in
the main thread: after every test the generation Python would have run (same thresholds), a full collect after a
test with Tk objects. Reference counting is not touched.
Python >= 3.8, stdlib only.
"""
import gc
import threading
import tkinter
import unittest

_state = {'tk_used': False, 'tk_in_suite': False, 'installed': False, 'collects': 0, 'due_collects': 0}


def _wrap_init(cls):
    orig = cls.__init__

    def init(self, *args, **kwargs):
        _state['tk_used'] = _state['tk_in_suite'] = True
        orig(self, *args, **kwargs)
    init.__wrapped__ = orig
    cls.__init__ = init


def collect_if_tk_used(suite_level: bool = False) -> bool:
    """gc.collect() in the main thread if a Tk object was made since the last call (per test), or since the last
    suite-level collect when a whole class/module suite was released (setUpClass fixtures). True if collected."""
    key = 'tk_in_suite' if suite_level else 'tk_used'
    if not _state[key] or threading.current_thread() is not threading.main_thread():
        return False
    _state['tk_used'] = False
    if suite_level:
        _state['tk_in_suite'] = False
    gc.collect()
    _state['collects'] += 1
    return True


def generation_due():
    """ the generation the automatic GC would collect now, or None (as gui/guiMain/tk_gc.py) """
    counts, limits = gc.get_count(), gc.get_threshold()
    due = None
    for gen in range(min(len(counts), len(limits))):
        if limits[gen] and counts[gen] > limits[gen]:
            due = gen
        elif gen > 0:
            break
    return due


def after_test(suite_level: bool = False) -> bool:
    """ main thread, after a test (or a class / module suite): a full collect if Tk objects were made, else the
    generation that is due. The automatic GC stays off (a test may have switched it on). True if collected. """
    if threading.current_thread() is not threading.main_thread():
        return False
    if gc.isenabled():
        gc.disable()
    if collect_if_tk_used(suite_level):
        return True
    gen = generation_due()
    if gen is None:
        return False
    gc.collect(gen)
    _state['due_collects'] += 1
    return True


def install():
    if _state['installed']:
        return
    _state['installed'] = True
    if threading.current_thread() is threading.main_thread():
        gc.disable()                            # cycles only in the main thread, see the module text
    for cls in (tkinter.Tk, tkinter.BaseWidget, tkinter.Variable, tkinter.Image):
        _wrap_init(cls)
    remove = getattr(unittest.TestSuite, '_removeTestAtIndex', None)
    if remove is not None:
        def remove_and_collect(self, index):
            try:
                suite_level = isinstance(self._tests[index], unittest.TestSuite)
            except (IndexError, TypeError, AttributeError):
                suite_level = False
            remove(self, index)
            after_test(suite_level)
        unittest.TestSuite._removeTestAtIndex = remove_and_collect
    else:                                       # no such hook: collect at the end of each test instead
        run = unittest.TestCase.run

        def run_and_collect(self, *args, **kwargs):
            try:
                return run(self, *args, **kwargs)
            finally:
                after_test()
        unittest.TestCase.run = run_and_collect


install()

# Windows fit stage 1 (KOORDINATION>TESTWACHE-178): the runner imports this module first - with
# POPT_FUNK_FIT_WIN=1 the Windows font and scaling are set up before the first Tk (tests/fit_win.py); without it
# nothing is imported
import os as _os
if _os.environ.get('POPT_FUNK_FIT_WIN', '').strip() == '1':
    import fit_win  # noqa: F401,E402
