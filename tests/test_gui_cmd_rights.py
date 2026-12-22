"""Command rights list (gui/gui_classes/guiCL_cmd_rights.py): switching, filter, group, all/none, disabled rows.
No rights knowledge: keys and groups are invented here."""
import tkinter as tk
import unittest
from types import SimpleNamespace

from gui.gui_classes.guiCL_cmd_rights import CmdRights, matches, CHECK, GIVEN

ROWS = [('QUIT', 'general'), ('NODES', 'routing'), ('ROUTES', 'routing'), ('MH', 'mh'), ('LMH', 'mh'),
        ('QUIT', 'other')]       # a key twice: the first group counts
TEXTS = {'NODES': 'Nodes list', 'MH': 'Heard list'}
TR = {'cmd_rights_all_groups': '*all*', 'cmd_rights_count': '{}/{}'}


class TestCmdRights(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.changes = []
        self.box = CmdRights(self.root, rows=ROWS, checked={'QUIT', 'XYZ'}, get_text=lambda k: TEXTS.get(k, k),
                             on_change=self.changes.append, tr=lambda key: TR.get(key, key))
        self.box.pack()
        self.addCleanup(self.box.destroy)

    def marks(self):
        return {k: self.box.tree.set(k, 'check') for k in self.box.tree.get_children()}

    def test_rows_unique_and_checked_only_known_keys(self):
        self.assertEqual(list(self.box.tree.get_children()), ['QUIT', 'NODES', 'ROUTES', 'MH', 'LMH'])
        self.assertEqual(self.box.tree.set('QUIT', 'group'), 'general')
        self.assertEqual(self.box.get(), {'QUIT'})
        self.assertEqual(self.marks()['QUIT'], CHECK)
        self.assertEqual(self.box.tree.item('NODES', 'text'), 'Nodes list')
        self.assertEqual(self.box.count_label.cget('text'), '1/5')

    def test_toggle_selection_all_on_then_all_off(self):
        self.box.toggle(['QUIT', 'MH'])                 # one off -> both on
        self.assertEqual(self.box.get(), {'QUIT', 'MH'})
        self.assertEqual(self.changes, [{'MH'}])
        self.box.toggle(['QUIT', 'MH'])                 # all on -> all off
        self.assertEqual(self.box.get(), set())
        self.assertEqual(self.changes[-1], {'QUIT', 'MH'})

    def test_space_switches_the_selection(self):
        self.box.tree.selection_set(('NODES', 'ROUTES'))
        self.box.update()
        self.box.tree.focus_force()
        self.box.update()
        self.box.tree.event_generate('<space>', when='now')
        self.assertEqual(self.box.get(), {'QUIT', 'NODES', 'ROUTES'})

    def test_filter_text_key_and_group(self):
        self.box._filter_var.set('heard')
        self.assertEqual(list(self.box.tree.get_children()), ['MH'])
        self.box._filter_var.set('ROUT')
        self.assertEqual(list(self.box.tree.get_children()), ['NODES', 'ROUTES'])     # group 'routing'
        self.box._filter_var.set('')
        self.assertEqual(len(self.box.tree.get_children()), 5)
        self.assertTrue(matches('Nodes list routing', 'list NODES'))
        self.assertFalse(matches('Nodes list', 'heard'))

    def test_all_none_for_the_shown_rows_of_a_group(self):
        self.box._group_var.set('mh')
        self.box._refill()
        self.assertEqual(list(self.box.tree.get_children()), ['MH', 'LMH'])
        self.box.all_btn.invoke()
        self.assertEqual(self.box.get(), {'QUIT', 'MH', 'LMH'})
        self.box._group_var.set('*all*')
        self.box._refill()
        self.box._filter_var.set('quit')
        self.box.none_btn.invoke()
        self.assertEqual(self.box.get(), {'MH', 'LMH'})
        self.assertEqual(self.changes, [{'MH', 'LMH'}, {'QUIT'}])

    def test_checked_rows_survive_the_filter(self):
        self.box._filter_var.set('nodes')
        self.box.set({'MH'})                            # MH not shown now
        self.box._filter_var.set('')
        self.assertEqual(self.marks()['MH'], CHECK)
        self.assertEqual(self.changes, [])              # set() is no user change

    def test_disabled_rows_are_given_and_not_switched(self):
        self.box.set_disabled({'NODES'})
        self.assertEqual(self.marks()['NODES'], GIVEN)
        self.box.toggle(['NODES'])
        self.box.all_btn.invoke()
        self.assertNotIn('NODES', self.box.get())
        self.assertEqual(self.box.get(), {'QUIT', 'ROUTES', 'MH', 'LMH'})

    def test_double_click_switches_the_row(self):
        self.box.update()
        bbox = self.box.tree.bbox('ROUTES')
        if not bbox:
            self.skipTest('row not drawn')
        # Tk refuses to generate <Double-1>: call the bound handler with the event's y like Tk does
        self.assertTrue(self.box.tree.bind('<Double-1>'))
        self.assertEqual(self.box._on_double(SimpleNamespace(y=bbox[1] + 2)), 'break')
        self.assertIn('ROUTES', self.box.get())

    def test_no_context_menu(self):
        """ N5: no right click menu that switches; nothing bound """
        self.assertEqual(self.box.tree.bind('<Button-3>'), '')


if __name__ == '__main__':
    unittest.main()
