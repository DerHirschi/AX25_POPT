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
Python >= 3.8, stdlib only.
"""
import gc
import threading
import tkinter
import unittest

_state = {'tk_used': False, 'tk_in_suite': False, 'installed': False, 'collects': 0}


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


def install():
    if _state['installed']:
        return
    _state['installed'] = True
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
            collect_if_tk_used(suite_level)
        unittest.TestSuite._removeTestAtIndex = remove_and_collect
    else:                                       # no such hook: collect at the end of each test instead
        run = unittest.TestCase.run

        def run_and_collect(self, *args, **kwargs):
            try:
                return run(self, *args, **kwargs)
            finally:
                collect_if_tk_used()
        unittest.TestCase.run = run_and_collect


install()
