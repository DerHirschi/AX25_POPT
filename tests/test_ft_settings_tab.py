import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""S6: settings tab "File transfer" - Tk-free model (gui/settings/ft_model.py) and the tab itself."""
import os
import tkinter as tk
import unittest
from unittest import mock

from cfg.ft_cfg import RANGES, getNew_ft_cfg
from gui.settings import ft_model as fm


class TestModel(unittest.TestCase):
    def setUp(self):
        self.cfg = getNew_ft_cfg()
        self.form = fm.form_from_cfg(self.cfg, {'ft_log': False})

    def test_every_key_has_a_field_and_text(self):
        from cfg.string_tab_ft import STR_TABLE_FT
        keys = {k for k, _t, _e in fm.fields()}
        self.assertEqual(keys - {fm.LOG_KEY}, set(self.cfg) - fm.CONFIG_ONLY)
        self.assertTrue(set(k for k, t, _e in fm.fields() if t == 'int') <= set(RANGES))
        for key in keys:
            self.assertIn(fm.label_key(key), STR_TABLE_FT)
        for key, prefix in fm.CHOICE_TEXT.items():
            for value in dict((k, e) for k, _t, e in fm.fields())[key]:
                self.assertIn(prefix + value, STR_TABLE_FT)

    def test_unchanged_form(self):
        new, log_on, errors = fm.collect(self.form, self.cfg, {'ft_log': False})
        self.assertEqual((new, log_on, errors), (self.cfg, False, []))
        self.assertFalse(fm.has_changes(self.form, self.cfg, {'ft_log': False}))

    def test_values_and_limits(self):
        self.form.update(rx_ask_timeout_s='120', history_max='9', rx_max_size_kb='x',
                         rx_allow_calls='md1abc-7, MD2XYZ md1abc', rx_policy='known', ft_log=True)
        new, log_on, errors = fm.collect(self.form, self.cfg, {})
        self.assertEqual(sorted((f, k) for f, k, _a in errors), [('history_max', 'ft_err_range'),
                                                                 ('rx_max_size_kb', 'ft_err_int')])
        range_err = next(e for e in errors if e[0] == 'history_max')
        self.assertEqual(range_err[2][1:], RANGES['history_max'])
        self.assertEqual((new['rx_ask_timeout_s'], new['rx_allow_calls'], new['rx_policy'], log_on),
                         (120, ['MD1ABC', 'MD2XYZ'], 'known', True))
        self.assertTrue(fm.has_changes(self.form, self.cfg, {}))

    def test_bad_call_and_choice(self):
        self.form.update(rx_deny_calls='MD1ABC, 12345678', bin_tx_ok_line='bogus')
        new, _log, errors = fm.collect(self.form, self.cfg, {})
        self.assertEqual([(f, k) for f, k, _a in errors], [('rx_deny_calls', 'ft_err_call')])
        self.assertEqual(new['bin_tx_ok_line'], self.cfg['bin_tx_ok_line'])

    def test_rx_dir_not_in_file_area(self):
        from ax25.ax25_ft.share_area import SHARE_ROOT
        from ax25.ax25_ft.share_upload import UPLOAD_ROOT
        for bad in (SHARE_ROOT, os.path.join(UPLOAD_ROOT, 'MD1ABC'), 'dl\x07x'):
            self.form['rx_dir'] = bad
            self.assertEqual([k for _f, k, _a in fm.collect(self.form, self.cfg, {})[2]], ['ft_err_dir'], bad)
        self.form['rx_dir'] = os.path.dirname(SHARE_ROOT)               # the parent is fine
        self.assertEqual(fm.collect(self.form, self.cfg, {})[2], [])


class TestTab(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()

    def tearDown(self):
        self.tk.destroy()

    def test_build_change_save(self):
        from cfg.popt_config import POPT_CFG
        from gui.settings.guiFTSettings import FTSettings
        stored = {'ft': getNew_ft_cfg(), 'log': {'ft_log': False, 'level': 'INFO'}}
        with mock.patch.object(POPT_CFG, 'get_ft_cfg', lambda: dict(stored['ft'])), \
                mock.patch.object(POPT_CFG, 'set_ft_cfg', lambda c: stored.update(ft=c)), \
                mock.patch.object(POPT_CFG, 'get_logging_cfg', lambda: dict(stored['log'])), \
                mock.patch.object(POPT_CFG, 'set_logging_cfg', lambda c: stored.update(log=c)):
            tab = FTSettings(self.tk)
            self.assertFalse(tab.has_changes())
            self.assertFalse(tab.save_config())
            tab._vars['rx_policy'].set(fm.choice_text('rx_policy', 'known', tab._lang))
            self.assertTrue(tab._hint.cget('text'))                     # warning: calls can be spoofed
            tab._vars['ft_log'].set(True)
            self.assertTrue(tab.has_changes())
            self.assertTrue(tab.save_config())
            self.assertEqual(stored['ft']['rx_policy'], 'known')
            self.assertEqual(stored['log'], {'ft_log': True, 'level': 'INFO'})      # other log keys kept
            # R22c SOLL-1: a call remembered by the accept bar meanwhile is not overwritten by the open tab
            stored['ft']['rx_allow_calls'] = ['MD7NEW']
            tab._vars['rx_part_max'].set('7')
            self.assertTrue(tab.save_config())
            self.assertEqual((stored['ft']['rx_allow_calls'], stored['ft']['rx_part_max']), (['MD7NEW'], 7))
            tab._vars['history_days'].set('0')
            self.assertFalse(tab.save_config())
            self.assertIn('1', tab._error_label.cget('text'))
            self.assertEqual(stored['ft']['history_days'], 30)
            tab.destroy_win()


if __name__ == '__main__':
    unittest.main()
