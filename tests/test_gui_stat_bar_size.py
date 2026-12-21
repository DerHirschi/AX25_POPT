import cli  # noqa: F401  (import order: avoids circular imports)
""" User 22.12.: font size and padding of the upper and the lower status bar, adjustable in Settings > General,
applied at once. Default = as before (STAT_BAR_SIZE, pady 0). The fit at 1280x720 with the largest setting is a
smoke step ('v3 status bar size max fit'). Needs a display: xvfb-run -a. """
import tkinter as tk
import unittest
from unittest.mock import patch

from gui.guiMain.frames import statusbar_compact as sb
from gui.settings import general_model as model
from test_cfg_general_settings import TabTest, start

FAMILY = 'Arial'


class TestBarCfg(unittest.TestCase):
    def test_default_as_before(self):
        self.assertEqual(sb.bar_cfg('top', get=lambda key: None), (sb.STAT_BAR_SIZE, 0))
        self.assertEqual(sb.bar_cfg('bottom', get=lambda key: 'x'), (sb.STAT_BAR_SIZE, 0))

    def test_values_are_clamped(self):
        cfg = {'gui_parm_stat_bar_top_size': 99, 'gui_parm_stat_bar_top_pad': -3}
        self.assertEqual(sb.bar_cfg('top', get=cfg.get), (sb.STAT_BAR_SIZE_RANGE[1], sb.STAT_BAR_PAD_RANGE[0]))
        cfg = {'gui_parm_stat_bar_bottom_size': '11', 'gui_parm_stat_bar_bottom_pad': 2}
        self.assertEqual(sb.bar_cfg('bottom', get=cfg.get), (11, 2))

    def test_default_within_limits(self):
        low, high = sb.STAT_BAR_SIZE_RANGE
        self.assertTrue(low <= sb.STAT_BAR_SIZE <= high)
        self.assertEqual(sb.STAT_BAR_PAD_RANGE[0], 0)


class TestApplySize(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.bar = tk.Frame(self.root)
        inner = tk.Frame(self.bar)
        inner.pack()
        self.plain = tk.Label(inner, text='a', font=(FAMILY, sb.STAT_BAR_SIZE))
        self.bold = tk.Label(inner, text='b', font=(FAMILY, sb.STAT_BAR_SIZE, 'bold'))
        self.small = tk.Label(inner, text='c', font=(FAMILY, sb.STAT_BAR_SIZE - 1))
        self.named = tk.Label(inner, text='d')                  # default font: left alone
        for w in (self.plain, self.bold, self.small, self.named):
            w.pack(side='left')
        sb.compact(self.bar)

    def tearDown(self):
        self.root.destroy()

    def font(self, w):
        return tuple(self.root.tk.splitlist(w.cget('font')))

    def test_size_keeps_style_and_offset(self):
        named = self.named.cget('font')
        sb.apply_size(self.bar, 12, 3)
        self.assertEqual(self.font(self.plain), (FAMILY, '12'))
        self.assertEqual(self.font(self.bold), (FAMILY, '12', 'bold'))
        self.assertEqual(self.font(self.small), (FAMILY, '11'))
        self.assertEqual(self.named.cget('font'), named)
        self.assertEqual(int(str(self.plain.cget('pady'))), 3)

    def test_back_to_default_is_as_before(self):
        before = [self.font(w) for w in (self.plain, self.bold, self.small)]
        sb.apply_size(self.bar, sb.STAT_BAR_SIZE_RANGE[1], sb.STAT_BAR_PAD_RANGE[1])
        sb.apply_size(self.bar, sb.STAT_BAR_SIZE, 0)
        self.assertEqual([self.font(w) for w in (self.plain, self.bold, self.small)], before)
        self.assertEqual(int(str(self.bold.cget('pady'))), 0)

    def test_bigger_font_makes_the_bar_higher(self):
        self.root.update_idletasks()
        h0 = self.bar.winfo_reqheight()
        sb.apply_size(self.bar, sb.STAT_BAR_SIZE_RANGE[1], 0)
        self.root.update_idletasks()
        h1 = self.bar.winfo_reqheight()
        sb.apply_size(self.bar, sb.STAT_BAR_SIZE_RANGE[1], 2)
        self.root.update_idletasks()
        self.assertGreater(h1, h0)
        self.assertEqual(self.bar.winfo_reqheight(), h1 + 4)


class TestModel(unittest.TestCase):
    def test_round_trip_old_config_without_keys(self):
        gui, unit, log = start()
        for key in model.STAT_BAR_KEYS:
            gui.pop(key, None)
        form = model.form_from_cfg(gui, unit, log)
        self.assertEqual((form['sb_top_size'], form['sb_bottom_pad']), (str(sb.STAT_BAR_SIZE), '0'))
        result, errors = model.collect(form, gui, unit, log)
        self.assertEqual(errors, [])
        self.assertNotIn('gui', model.changed_parts(result, gui, unit, log))

    def test_change_and_limits(self):
        gui, unit, log = start()
        form = model.form_from_cfg(gui, unit, log)
        form['sb_top_size'] = '12'
        form['sb_bottom_pad'] = '2'
        result, errors = model.collect(form, gui, unit, log)
        self.assertEqual(errors, [])
        self.assertEqual((result['gui']['gui_parm_stat_bar_top_size'], result['gui']['gui_parm_stat_bar_bottom_pad']),
                         (12, 2))
        self.assertIn('gui', model.changed_parts(result, gui, unit, log))
        form['sb_top_size'] = str(model.STAT_BAR_SIZE_RANGE[1] + 1)
        form['sb_bottom_pad'] = 'x'
        _result, errors = model.collect(form, gui, unit, log)
        self.assertEqual(sorted(e[0] for e in errors), ['sb_bottom_pad', 'sb_top_size'])

    def test_remote_form_keeps_stored_value(self):
        gui, unit, log = start()
        gui['gui_parm_stat_bar_top_size'] = 11
        form = {k: v for k, v in model.form_from_cfg(gui, unit, log).items() if not k.startswith('sb_')}
        result, _errors = model.collect(form, gui, unit, log)
        self.assertEqual(result['gui']['gui_parm_stat_bar_top_size'], 11)

    def test_same_limits_as_the_bars(self):
        self.assertEqual(model.STAT_BAR_SIZE_RANGE, sb.STAT_BAR_SIZE_RANGE)
        self.assertEqual(model.STAT_BAR_PAD_RANGE, sb.STAT_BAR_PAD_RANGE)


class TestTab(TabTest):
    def setUp(self):
        super().setUp()
        self.applied = []
        test = self

        class MainGui:
            @staticmethod
            def apply_stat_bar_size():
                test.applied.append(1)

        self.tab._root_win.get_root_gui = lambda: MainGui()

    def test_spinboxes_present_with_defaults(self):
        for field in model.STAT_BAR_FIELDS:
            self.assertIn(field, self.tab._vars)
        self.assertEqual(self.tab._vars['sb_top_size'].get(), str(sb.STAT_BAR_SIZE))
        self.assertFalse(self.tab.has_changes())

    def test_save_applies_at_once(self):
        self.tab._vars['sb_bottom_size'].set('12')
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.applied, [1])
        if 'gui_parm_stat_bar_bottom_size' in self.cfg.load_guiPARM_main():
            self.assertEqual(self.cfg.load_guiPARM_main()['gui_parm_stat_bar_bottom_size'], 12)

    def test_error_applies_nothing(self):
        self.tab._vars['sb_top_pad'].set('99')
        self.assertFalse(self.tab.save_config())
        self.assertEqual(self.applied, [])

    def test_remote_hidden(self):
        for key in model.STAT_BAR_KEYS:
            self.assertIn(key, self.tab.REMOTE_HIDDEN)


del TabTest     # run the base tests only in their own module

if __name__ == '__main__':
    unittest.main()
