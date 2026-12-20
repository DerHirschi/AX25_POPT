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

import tk_main_thread_gc as tmg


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


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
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


if __name__ == '__main__':
    unittest.main()
