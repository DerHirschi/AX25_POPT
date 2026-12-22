"""PRIO 28 (GUI long-run): bind_class/bind_all bindings must not keep closed windows alive (gui_classes/guiCL_bind).

Measured with tests/soak/gui_longrun.py: every closed window with a table (schema, routing, port groups ...) stayed
in memory, because bind_deselect() bound its handlers with tkinter's bind_class(), whose Tcl command is never
deleted. Each test has its counter-check with the plain tkinter call."""
import gc
import unittest
import weakref

import tkinter as tk
from tkinter import ttk

from gui.gui_classes.guiCL_bind import bind_all_owned, bind_class_owned, trace_owned

_root = None


def n_cmds() -> int:
    return len(_root.tk.call('info', 'commands'))


class TestOwnedBindings(unittest.TestCase):
    # the root lives only while these tests run: a root made at import time becomes tkinter's default root,
    # and PhotoImages of later tests (made without a master) landed in it ("image ... doesn't exist")
    @classmethod
    def setUpClass(cls):
        global _root
        try:
            _root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('no display')
        _root.withdraw()

    @classmethod
    def tearDownClass(cls):
        global _root
        _root.destroy()
        _root = None

    def tearDown(self):
        for seq in ('<F13>', '<F14>'):
            _root.unbind_all(seq)

    def test_rebinding_registers_nothing_new(self):
        frame = ttk.Frame(_root)

        def wheel(_e):
            return None
        bind_all_owned(frame, '<F13>', wheel)
        before = n_cmds()
        for _ in range(50):                     # as on every mouse <Enter>
            bind_all_owned(frame, '<F13>', wheel)
        self.assertEqual(n_cmds(), before)
        frame.destroy()

    def test_counter_check_plain_bind_all_grows(self):
        before = n_cmds()
        for _ in range(50):
            _root.bind_all('<F13>', lambda _e: None)
        self.assertGreaterEqual(n_cmds() - before, 50)

    def test_destroy_deletes_command_and_all_binding(self):
        base = n_cmds()
        frame = ttk.Frame(_root)
        hits = []
        _root.bind_all('<F14>', lambda _e: hits.append('other'))
        other = _root.bind_all('<F14>')
        bind_all_owned(frame, '<F14>', lambda _e: hits.append('own'), add=True)
        self.assertIn('\n', _root.bind_all('<F14>').strip())      # two lines: the other one and ours
        frame.destroy()
        self.assertEqual(_root.bind_all('<F14>').strip(), other.strip())   # the other binding stays
        self.assertLessEqual(n_cmds(), base + 1)                  # + the other binding's command

    def test_window_with_deselect_table_is_freed(self):
        from gui.gui_classes.guiCL_tables import bind_deselect
        base = n_cmds()
        top = tk.Toplevel(_root)
        tree = ttk.Treeview(top)
        tree.pack()
        bind_deselect(tree)
        ref = weakref.ref(top)
        top.destroy()
        del top, tree
        gc.collect()
        self.assertIsNone(ref(), 'closed window still referenced')
        self.assertLessEqual(n_cmds(), base)

    def test_counter_check_plain_bind_class_keeps_window(self):
        top = tk.Toplevel(_root)
        tree = ttk.Treeview(top)
        tag = f'Probe{id(tree)}'
        tree.bind_class(tag, '<Button-1>', lambda _e, t=tree: t.selection())
        ref = weakref.ref(top)
        top.destroy()
        del top, tree
        gc.collect()
        self.assertIsNotNone(ref(), 'plain bind_class no longer leaks: guiCL_bind may be obsolete')

    def test_class_binding_removed_on_destroy(self):
        tree = ttk.Treeview(_root)
        tag = f'Own{id(tree)}'
        bind_class_owned(tree, tag, '<Button-1>', lambda _e: None)
        self.assertTrue(_root.bind_class(tag, '<Button-1>'))
        tree.destroy()
        self.assertFalse(_root.bind_class(tag, '<Button-1>').strip())

    def test_deselect_still_works(self):
        from gui.gui_classes.guiCL_tables import bind_deselect
        top = tk.Toplevel(_root)
        tree = ttk.Treeview(top, columns=('a',))
        tree.pack()
        tree.insert('', 'end', iid='r1', values=('x',))
        tree.selection_set('r1')
        bind_deselect(tree)
        tree.focus_force()
        _root.update()
        tree.event_generate('<Escape>')
        _root.update()
        self.assertEqual(tree.selection(), ())
        top.destroy()


    def _traced_window(self, owned: bool):
        top = tk.Toplevel(_root)
        frame = ttk.Frame(top)
        frame.pack()
        frame.var = tk.StringVar(frame, value='')
        frame.hits = []
        if owned:
            trace_owned(frame, frame.var, 'write', lambda *_a, f=frame: f.hits.append(1))
        else:
            frame.var.trace_add('write', lambda *_a, f=frame: f.hits.append(1))
        frame.var.set('x')
        self.assertEqual(frame.hits, [1])
        ref = weakref.ref(top)
        top.destroy()
        del top, frame
        gc.collect()
        return ref

    def test_trace_owned_window_freed(self):
        base = n_cmds()
        self.assertIsNone(self._traced_window(True)(), 'window with a trace still referenced')
        self.assertLessEqual(n_cmds(), base)

    def test_counter_check_plain_trace_keeps_window(self):
        self.assertIsNotNone(self._traced_window(False)(),
                             'plain trace_add no longer leaks: trace_owned may be obsolete')


if __name__ == '__main__':
    unittest.main()
