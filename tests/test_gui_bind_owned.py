"""PRIO 28 (GUI long-run): bind_class/bind_all bindings must not keep closed windows alive (gui_classes/guiCL_bind).

Measured with tests/soak/gui_longrun.py: every closed window with a table (schema, routing, port groups ...) stayed
in memory, because bind_deselect() bound its handlers with tkinter's bind_class(), whose Tcl command is never
deleted. Each test has its counter-check with the plain tkinter call."""
import gc
import unittest
import weakref

try:
    import tkinter as tk
    from tkinter import ttk
    _root = tk.Tk()
    _root.withdraw()
except Exception:           # no display
    _root = None

from gui.gui_classes.guiCL_bind import bind_all_owned, bind_class_owned


def n_cmds() -> int:
    return len(_root.tk.call('info', 'commands'))


@unittest.skipIf(_root is None, 'no display')
class TestOwnedBindings(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
