import cli  # noqa: F401  (import order: avoids circular imports)
""" Sketch accepted by the user 22.12.: the text windows (QSO, monitor, input) use a Unicode capable monospace font
- the one from the GUI settings if installed, else the first of a chain, else Courier as before.
Needs a display for the Tk part: xvfb-run -a. """
import tkinter as tk
import unittest
from unittest import mock

from cfg.constant import FONT
from gui.guiMain.frames import text_font as tf
from gui.settings import general_model as model
from test_cfg_general_settings import start


class TestResolve(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        tf.forget()

    def tearDown(self):
        tf.forget()
        self.root.destroy()

    def with_fonts(self, names):
        return mock.patch.object(tf.tkfont, 'families', return_value=tuple(names))

    def test_first_of_the_chain(self):
        with self.with_fonts(['Courier', 'Noto Sans Mono', 'DejaVu Sans Mono']):
            self.assertEqual(tf.resolve(self.root, ''), 'DejaVu Sans Mono')
        tf.forget()
        with self.with_fonts(['Courier', 'Noto Sans Mono']):
            self.assertEqual(tf.resolve(self.root, ''), 'Noto Sans Mono')

    def test_setting_wins_when_installed(self):
        with self.with_fonts(['DejaVu Sans Mono', 'Hack']):
            self.assertEqual(tf.resolve(self.root, 'Hack'), 'Hack')
            self.assertEqual(tf.resolve(self.root, 'Not There'), 'DejaVu Sans Mono')

    def test_nothing_of_it_courier_as_before(self):
        with self.with_fonts(['Some Sans']):
            self.assertEqual(tf.resolve(self.root, ''), FONT)

    def test_setting_from_the_config(self):
        with mock.patch.object(tf, 'wanted_family', return_value='Hack'), self.with_fonts(['Hack']):
            self.assertEqual(tf.resolve(self.root), 'Hack')

    def test_choices_chain_first_and_only_monospace(self):
        names = tf.choices(self.root)
        installed = tf.installed(self.root)
        chain = [n for n in tf.CHAIN if n.lower() in installed]
        self.assertEqual(names[:len(chain)], chain)
        for fam in names[len(chain):len(chain) + 5]:
            self.assertTrue(tf.tkfont.Font(root=self.root, family=fam, size=10).metrics('fixed'), fam)


class TestModel(unittest.TestCase):
    def test_old_config_is_automatic_and_unchanged(self):
        gui, unit, log = start()
        gui.pop(model.TEXT_FONT_KEY, None)
        form = model.form_from_cfg(gui, unit, log)
        self.assertEqual(form['text_font'], '')
        result, errors = model.collect(form, gui, unit, log)
        self.assertEqual(errors, [])
        self.assertNotIn('gui', model.changed_parts(result, gui, unit, log))

    def test_change_is_stored(self):
        gui, unit, log = start()
        form = model.form_from_cfg(gui, unit, log)
        form['text_font'] = ' Hack '
        result, _errors = model.collect(form, gui, unit, log)
        self.assertEqual(result['gui'][model.TEXT_FONT_KEY], 'Hack')
        self.assertIn('gui', model.changed_parts(result, gui, unit, log))

    def test_remote_form_without_field_keeps_it(self):
        gui, unit, log = start()
        gui[model.TEXT_FONT_KEY] = 'Hack'
        form = model.form_from_cfg(gui, unit, log)
        del form['text_font']
        result, _errors = model.collect(form, gui, unit, log)
        self.assertEqual(result['gui'][model.TEXT_FONT_KEY], 'Hack')


class TestTextWindowsUseIt(unittest.TestCase):
    def test_no_plain_courier_left_in_the_text_windows(self):
        import inspect
        from gui.guiMain.frames import guiMain_QsoFrame, guiMain_MonFrame, guiMain_PreTxtFrame
        from gui.guiMain import guiMain_Utilities
        for mod in (guiMain_QsoFrame, guiMain_MonFrame, guiMain_PreTxtFrame, guiMain_Utilities):
            src = inspect.getsource(mod)
            self.assertNotIn('(FONT,', src, mod.__name__)
            self.assertIn('text_font.resolve(', src, mod.__name__)


if __name__ == '__main__':
    unittest.main()
