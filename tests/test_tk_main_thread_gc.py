import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Tk objects of the tests are freed in the main thread (Tcl_AsyncDelete abort, report DEV-DB).

Importing tk_main_thread_gc here installs it for the whole run: unittest imports every test module before the first
test runs."""
import gc
import os
import threading
import tkinter as tk
import unittest
import weakref
from unittest import mock

import tk_main_thread_gc as tmg
from tests.display_ok import display_ok


class TestInstalled(unittest.TestCase):
    def test_hooks_are_installed_once(self):
        self.assertTrue(tmg._state['installed'])
        before = unittest.TestSuite._removeTestAtIndex
        tmg.install()
        self.assertIs(unittest.TestSuite._removeTestAtIndex, before)
        self.assertTrue(hasattr(tk.Variable.__init__, '__wrapped__'))

    def test_no_collect_without_tk_or_outside_the_main_thread(self):
        tmg._state['tk_used'] = False
        self.assertFalse(tmg.collect_if_tk_used())
        tmg._state['tk_used'] = True
        got = []
        t = threading.Thread(target=lambda: got.append(tmg.collect_if_tk_used()))
        t.start()
        t.join()
        self.assertEqual(got, [False])
        self.assertTrue(tmg._state['tk_used'])                     # still pending for the main thread
        self.assertTrue(tmg.collect_if_tk_used())
        self.assertFalse(tmg._state['tk_used'])


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestCycleFreedInMainThread(unittest.TestCase):
    def test_tk_objects_in_a_cycle_go_at_the_collect(self):
        gc.collect()
        root = tk.Tk()
        root.withdraw()
        self.assertTrue(tmg._state['tk_used'])

        class Holder:
            pass
        holder = Holder()
        holder.var = tk.StringVar(root, value='x')
        holder.me = holder                                          # cycle: only the cyclic GC frees it
        freed = []
        weakref.finalize(holder.var, lambda: freed.append(threading.current_thread() is threading.main_thread()))
        root.destroy()
        del root, holder
        self.assertEqual(freed, [])
        self.assertTrue(tmg.collect_if_tk_used())
        self.assertEqual(freed, [True])

    def test_cycle_released_by_a_thread_later_is_freed_in_the_main_thread(self):
        """ TK-GC1: a helper thread drops the last outside reference after the test; allocations in other threads
        must not free it (automatic GC off), the next after_test() does, in the main thread """
        gc.collect()
        root = tk.Tk()
        root.withdraw()

        class Holder:
            pass
        holder = Holder()
        holder.var = tk.StringVar(root, value='x')
        holder.me = holder
        freed = []
        weakref.finalize(holder.var, lambda: freed.append(threading.current_thread() is threading.main_thread()))
        box = [holder]
        del holder
        root.destroy()
        del root
        tmg.after_test()                                            # the test ends: still held by the thread
        self.assertEqual(freed, [])

        def worker():
            box.clear()                                             # last outside reference dropped here
            junk = [[i] for i in range(200000)]                     # would trigger the automatic GC here
            for item in junk:
                item.append(item)                                   # cycles: generation 0 overflows many times
        t = threading.Thread(target=worker)
        t.start()
        t.join()
        self.assertEqual(freed, [])                                 # not in the worker thread
        tmg.after_test()
        if not freed:
            gc.collect()
        self.assertEqual(freed, [True])


class TestAutomaticGcOff(unittest.TestCase):
    def test_off_and_due_generation_collected(self):
        self.assertFalse(gc.isenabled())
        gc.enable()                                                 # a test switched it on: switched off again
        tmg._state['tk_used'] = False
        with mock.patch.object(tmg, 'generation_due', return_value=0), \
                mock.patch.object(tmg.gc, 'collect', wraps=gc.collect) as collect:
            self.assertTrue(tmg.after_test())
        collect.assert_called_once_with(0)
        self.assertFalse(gc.isenabled())
        with mock.patch.object(tmg, 'generation_due', return_value=None):
            self.assertFalse(tmg.after_test())

    def test_generation_due(self):
        with mock.patch.object(tmg.gc, 'get_count', return_value=(800, 3, 1)), \
                mock.patch.object(tmg.gc, 'get_threshold', return_value=(700, 10, 10)):
            self.assertEqual(tmg.generation_due(), 0)
        with mock.patch.object(tmg.gc, 'get_count', return_value=(800, 11, 11)), \
                mock.patch.object(tmg.gc, 'get_threshold', return_value=(700, 10, 10)):
            self.assertEqual(tmg.generation_due(), 2)
        with mock.patch.object(tmg.gc, 'get_count', return_value=(5, 0, 0)), \
                mock.patch.object(tmg.gc, 'get_threshold', return_value=(700, 10, 10)):
            self.assertIsNone(tmg.generation_due())


if __name__ == '__main__':
    unittest.main()
