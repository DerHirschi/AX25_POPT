"""
Gap audit R43 (KOORDINATION>APRS-40): fields for aprs_msg_retry_first/_cap/_max, aprs_msg_keep_days, aprs_msg_max,
aprs_bln_keep_days, be_tracer_runs_max/_keep_days/_ways_max (settings page "Retention"). Factory values stay
(unchanged keys are not written, so the sending behaviour stays), invalid input warns and keeps the old value,
the tracer gets new limits at once without reinit. Fit: no scrolling in 11 languages.
"""
from types import SimpleNamespace
from unittest import mock

from ax25aprs.aprs_msg_store import retry_params, store_limits
from ax25aprs.aprs_tracer_model import tracer_limits
from test_aprs_silent_errors import _TkCase

MOD = 'gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Store'


class TestStorePage(_TkCase):
    def setUp(self):
        super().setUp()
        self.root_win.cfg = {}                  # an old config: none of the keys present
        self.warn = self.patch(f'{MOD}.messagebox.showwarning')
        self.aprs = SimpleNamespace(set_tracer_limits=mock.Mock())
        self.root_win.get_AIS_mainGUI = lambda: self.aprs

    def page(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Store import APRSstoreSettings
        return APRSstoreSettings(self.root, self.root_win)

    def test_factory_values_shown_and_not_written(self):
        page = self.page()
        shown = {k: v.get() for k, v in page.vars.items()}
        self.assertEqual(shown, {'aprs_msg_retry_first': '30', 'aprs_msg_retry_cap': '480', 'aprs_msg_retry_max': '6',
                                 'aprs_msg_keep_days_own': '365', 'aprs_msg_keep_days': '7',     # C2
                                 'aprs_msg_max': '5000', 'aprs_bln_keep_days': '7',
                                 'be_tracer_runs_max': '200', 'be_tracer_keep_days': '30', 'be_tracer_ways_max': '500'})
        self.assertFalse(page.save_config())        # never a reinit
        self.assertEqual(self.root_win.cfg, {})
        self.assertEqual(self.warn.call_count, 0)
        self.aprs.set_tracer_limits.assert_not_called()

    def test_values_saved_and_read_by_the_aprs_code(self):
        page = self.page()
        for key, value in (('aprs_msg_retry_first', '60'), ('aprs_msg_retry_cap', '900'), ('aprs_msg_retry_max', '3'),
                           ('aprs_msg_keep_days', '0'), ('aprs_msg_max', '200'), ('aprs_bln_keep_days', '2')):
            page.vars[key].set(value)
        page.save_config()
        cfg = self.root_win.cfg
        self.assertEqual(retry_params(cfg), (60, 900, 3))
        self.assertEqual(store_limits(cfg), (0, 200, 2))
        self.assertEqual(len(cfg), 6)
        self.aprs.set_tracer_limits.assert_not_called()

    def test_tracer_limits_at_once(self):
        page = self.page()
        page.vars['be_tracer_runs_max'].set('50')
        page.vars['be_tracer_keep_days'].set('7')
        page.save_config()
        self.assertEqual(self.root_win.cfg, {'be_tracer_runs_max': 50, 'be_tracer_keep_days': 7})
        self.assertEqual(tracer_limits(self.root_win.cfg), (50, 7, 500))
        # Fern-GUI S2 order 5: applied at once by aprs.settings_save (tests/test_aprs_s2_settings.py), not the tab
        self.aprs.set_tracer_limits.assert_not_called()

    def test_invalid_number_warns_and_keeps(self):
        self.root_win.cfg = {'aprs_msg_retry_max': 4}
        page = self.page()
        for text in ('1x', '0', '21', ''):
            page.vars['aprs_msg_retry_max'].set(text)
            page.save_config()
            self.assertEqual(self.root_win.cfg['aprs_msg_retry_max'], 4)
            self.assertEqual(page.vars['aprs_msg_retry_max'].get(), '4')
        self.assertEqual(self.warn.call_count, 4)

    def test_cap_below_first_warns_and_keeps_both(self):
        page = self.page()
        page.vars['aprs_msg_retry_first'].set('300')
        page.vars['aprs_msg_retry_cap'].set('100')
        page.save_config()
        self.assertEqual(self.warn.call_count, 1)
        self.assertEqual(self.root_win.cfg, {})
        self.assertEqual((page.vars['aprs_msg_retry_first'].get(), page.vars['aprs_msg_retry_cap'].get()),
                         ('30', '480'))

    def test_fits_without_scrolling(self):
        """ the settings window is 690 px high (1280x720); page area next to the navigation ~ 560 px """
        for lang in range(11):
            with self.subTest(lang=lang):
                self.patch(f'{MOD}.POPT_CFG.get_guiCFG_language', return_value=lang)
                page = self.page()
                page.update_idletasks()
                self.assertLessEqual(page.winfo_reqheight(), 560)
                self.assertLessEqual(page.winfo_reqwidth(), 640)
                page.destroy()

    def test_strings_in_all_languages(self):
        from fnc.str_fnc import get_strTab
        for key in ('aprs_store_settings', 'aprs_st_retry', 'aprs_st_retry_tip', 'aprs_st_tr_ways', 'aprs_st_err_cap'):
            texts = {get_strTab(key, lang, warning=False) for lang in range(11)}
            self.assertGreater(len(texts), 5, key)


class TestTracerSetter(_TkCase):
    def test_set_tracer_limits(self):
        from aprs_fakes import aprs_cfg_patch, make_aprs_main
        with aprs_cfg_patch():
            aprs, _handler = make_aprs_main()
            aprs.set_tracer_limits(50, 7, 100)
            self.assertEqual(aprs._aprs_tracer.model.limits(), (50, 7, 100))


if __name__ == '__main__':
    import unittest
    unittest.main()
