"""Right click on every Tk (R82, KOORDINATION>GUI-2-166, Mac M1/M2 of berichte/MAC_RISIKEN_R82.md).
One helper, guiCL_row_menu.mouse_buttons, names the mouse sequences of a context menu per Tk:
- Tk >= 8.7 / 9 has <<ContextMenu>>: its button sequences (Tk 9 aqua: Button-3 - Button-2 is the middle button
  there and opens no menu), on aqua with Ctrl+click;
- Tk 8.6 (the exe on Python 3.8): aqua Button-2 and Ctrl+click, X11 / Windows Button-3.
bind_menu binds a handler to all of them. No module of gui/ binds a right button on its own (guard below);
Linux and Windows keep their Button-3."""
import os
import re
import unittest
from types import SimpleNamespace

from tests.display_ok import display_ok

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELPER = 'gui/gui_classes/guiCL_row_menu.py'


def fake(ws, context=()):
    """ a widget stand-in: windowing system ws, <<ContextMenu>> = context (empty: Tk 8.6) """
    tk = SimpleNamespace(call=lambda *a: ws if a == ('tk', 'windowingsystem') else '')
    return SimpleNamespace(tk=tk, event_info=lambda virtual: tuple(context) if virtual == '<<ContextMenu>>' else ())


class TestMouseButtons(unittest.TestCase):
    def setUp(self):
        from gui.gui_classes.guiCL_row_menu import mouse_buttons
        self.mb = mouse_buttons

    def test_tk86(self):
        self.assertEqual(self.mb(fake('x11')), ('<Button-3>',))
        self.assertEqual(self.mb(fake('win32')), ('<Button-3>',))
        self.assertEqual(self.mb(fake('aqua')), ('<Button-2>', '<Control-Button-1>'))

    def test_tk9(self):
        self.assertEqual(self.mb(fake('x11', ['<Button-3>'])), ('<Button-3>',))
        self.assertEqual(self.mb(fake('win32', ['<Button-3>', '<Shift-F10>'])), ('<Button-3>',))
        aqua = self.mb(fake('aqua', ['<Button-3>']))
        self.assertEqual(aqua, ('<Button-3>', '<Control-Button-1>'))
        self.assertNotIn('<Button-2>', aqua)            # the middle button on Tk 9 aqua: no menu

    def test_tk9_aqua_with_ctrl_click_named(self):
        self.assertEqual(self.mb(fake('aqua', ['<Button-3>', '<Control-Button-1>'])),
                         ('<Button-3>', '<Control-Button-1>'))

    def test_bind_menu_binds_each(self):
        from gui.gui_classes.guiCL_row_menu import bind_menu
        seen = []
        widget = fake('aqua')
        widget.bind = lambda seq, func, add=None: seen.append((seq, add))
        self.assertEqual(bind_menu(widget, print), ('<Button-2>', '<Control-Button-1>'))
        self.assertEqual(seen, [('<Button-2>', '+'), ('<Control-Button-1>', '+')])


class TestNoDirectRightButton(unittest.TestCase):
    """ static: a right button bound outside the helper opens nothing on one of the Tks (M2: 9 of them) """
    RE = re.compile(r"""['"]<(?:Button(?:Press)?-[23]|Control-Button-1)>['"]""")

    def test_only_the_helper(self):
        found = []
        for base, _dirs, files in os.walk(os.path.join(REPO, 'gui')):
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(base, name)
                rel = os.path.relpath(path, REPO).replace(os.sep, '/')
                if rel == HELPER:
                    continue
                with open(path, encoding='utf-8') as f:
                    for n, line in enumerate(f, 1):
                        code = line.split('#', 1)[0]
                        if self.RE.search(code):
                            found.append(f'{rel}:{n}')
        self.assertEqual(found, [], 'bind a context menu through guiCL_row_menu.bind_menu / mouse_buttons')


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestRealTk(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.tk = tk
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_tk_own_right_button_is_bound(self):
        """ Tk's own <<ContextMenu>> (where it has one) is among the sequences; X11 / Windows: Button-3 """
        from gui.gui_classes.guiCL_row_menu import mouse_buttons
        seqs = mouse_buttons(self.root)
        tk_own = [s for s in self.root.event_info('<<ContextMenu>>') if 'Button' in s]
        for seq in tk_own:
            self.assertIn(seq, seqs)
        if self.root.tk.call('tk', 'windowingsystem') != 'aqua':
            self.assertEqual(seqs, ('<Button-3>',))

    def test_text_menu_and_context_menu_on_every_sequence(self):
        from gui.gui_classes import guiCL_text_menu as tm
        from gui.gui_classes.guiCL_row_menu import bind_menu, mouse_buttons
        from gui.gui_classes.guiRightClick_Menu import ContextMenu
        tm.install(self.root)
        txt = self.tk.Text(self.root)
        ContextMenu(txt)
        canvas = self.tk.Canvas(self.root)
        bind_menu(canvas, lambda e: None, add=None)
        for seq in mouse_buttons(self.root):
            self.assertIn('_popup', self.root.bind_class('Text', seq), seq)
            self.assertTrue(txt.bind(seq), seq)
            self.assertTrue(canvas.bind(seq), seq)
        if self.root.tk.call('tk', 'windowingsystem') == 'aqua' and self.root.event_info('<<ContextMenu>>'):
            self.assertFalse(canvas.bind('<Button-2>'))     # Tk 9 aqua: the middle button opens no menu


if __name__ == '__main__':
    unittest.main()
