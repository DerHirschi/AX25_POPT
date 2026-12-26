import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings page "Remote GUI", R68 (KOORDINATION, gap list before R68): fields for web.gui.max_conn and
max_conn_ip in the box Limits. Ranges from cfg/web_cfg.GUI_RANGES (1..32, 1..16, narrower than a browser area), 'per address' not above 'connections', written only
with set_web_cfg (the web way, never POPT_CFG directly); the page fits at 1280x720 and 1536x810 in every language,
also with 10 % wider fonts."""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import patch

from cfg.popt_config import Main_CFG
from cfg.web_cfg import GUI_AREA, GUI_RANGES, getNew_web_cfg
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import remote_gui_model as rm
from settings_fit_base import THEMES, PageFitTest, all_langs


class TestModel(unittest.TestCase):
    def setUp(self):
        self.cfg = getNew_web_cfg()
        self.form = rm.form_from_cfg(self.cfg)

    def test_defaults_shown(self):
        self.assertEqual((self.form['max_conn'], self.form['max_conn_ip']), ('8', '8'))
        self.assertEqual(rm.field_range('max_conn'), GUI_RANGES['max_conn'])
        self.assertEqual(rm.field_range('max_conn_ip'), GUI_RANGES['max_conn_ip'])
        self.assertEqual((GUI_RANGES['max_conn'], GUI_RANGES['max_conn_ip']), ((1, 32), (1, 16)))

    def test_new_values_go_into_the_gui_area_only(self):
        form = dict(self.form, max_conn='20', max_conn_ip='4')
        new, errors = rm.collect(self.cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual((new[GUI_AREA]['max_conn'], new[GUI_AREA]['max_conn_ip']), (20, 4))
        self.assertEqual({k: v for k, v in new.items() if k != GUI_AREA},
                         {k: v for k, v in self.cfg.items() if k != GUI_AREA})

    def test_out_of_range_and_not_a_number(self):
        lo, hi = GUI_RANGES['max_conn']
        _new, errors = rm.collect(self.cfg, dict(self.form, max_conn=str(hi + 1), max_conn_ip='x'))
        self.assertIn(('max_conn', 'rgui_err_range', (lo, hi)), errors)
        self.assertIn(('max_conn_ip', 'rgui_err_number', ()), errors)

    def test_zero_locks_nobody_out(self):
        """ GUI>PLAN-WIZARD-12 NIT: 0 would refuse every connection (web/server.py len(conns) >= max_conn) """
        lo, hi = GUI_RANGES['max_conn']
        self.assertEqual(lo, 1)
        _new, errors = rm.collect(self.cfg, dict(self.form, max_conn='0', max_conn_ip='0'))
        self.assertIn(('max_conn', 'rgui_err_range', (1, hi)), errors)
        self.assertIn(('max_conn_ip', 'rgui_err_range', GUI_RANGES['max_conn_ip']), errors)

    def test_per_address_not_above_connections(self):
        _new, errors = rm.collect(self.cfg, dict(self.form, max_conn='4', max_conn_ip='5'))
        self.assertEqual([e[:2] for e in errors], [('max_conn_ip', 'rgui_err_conn_ip')])
        _new, errors = rm.collect(self.cfg, dict(self.form, max_conn='5', max_conn_ip='5'))
        self.assertEqual(errors, [])                    # counter-check: equal is fine

    def test_untouched_adds_nothing(self):
        new, errors = rm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertNotIn(GUI_AREA, new)

    def test_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for key in ('rgui_f_max_conn', 'rgui_f_max_conn_ip', 'rgui_tip_max_conn', 'rgui_tip_max_conn_ip',
                    'rgui_err_conn_ip'):
            texts = [get_strTab(key, lang, warning=False) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)


class TestLoadClamp(unittest.TestCase):
    """ Security KANN (R68): a stored value above the narrower limit becomes the limit, with one INFO line """

    def setUp(self):
        from cfg import web_cfg
        self.web_cfg = web_cfg
        web_cfg._clamp_said.clear()
        self.addCleanup(web_cfg._clamp_said.clear)

    def test_higher_value_set_to_the_limit_once_said(self):
        raw = {'enabled': False, 'max_conn': 100, 'max_conn_ip': 40}
        with self.assertLogs('PoPT', 'INFO') as logs:
            area = self.web_cfg.normalize_web_area_cfg(GUI_AREA, raw)
            again = self.web_cfg.normalize_web_area_cfg(GUI_AREA, raw)     # read again: not said again
        self.assertEqual((area['max_conn'], area['max_conn_ip']), (32, 16))
        self.assertEqual(again, area)
        self.assertEqual(len(logs.records), 2)
        self.assertTrue(all(r.levelname == 'INFO' for r in logs.records))
        self.assertIn('max_conn 100', logs.output[0])

    def test_in_range_and_invalid_as_before(self):                 # counter-checks
        from unittest import mock
        with mock.patch.object(self.web_cfg.logger, 'info') as info:
            area = self.web_cfg.normalize_web_area_cfg(GUI_AREA, {'max_conn': 20, 'max_conn_ip': 0})
            self.assertEqual((area['max_conn'], area['max_conn_ip']), (20, 8))     # 0: the default, no clamp
            area = self.web_cfg.normalize_web_area_cfg(GUI_AREA, {'max_conn': True, 'max_conn_ip': 'x'})
            self.assertEqual((area['max_conn'], area['max_conn_ip']), (8, 8))
        info.assert_not_called()

    def test_browser_areas_keep_their_wide_range(self):
        from cfg.web_cfg import RANGES
        area = self.web_cfg.normalize_web_area_cfg('bbs', {'max_conn': 100, 'max_conn_ip': 40})
        self.assertEqual((area['max_conn'], area['max_conn_ip']), (100, 40))
        self.assertEqual(RANGES['max_conn'], (1, 256))


class TestPage(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.cfg = Main_CFG()
        self._patches = [patch('gui.settings.guiRemoteGuiSettings.POPT_CFG', self.cfg),
                         patch('gui.settings.settings_base.POPT_CFG', self.cfg),
                         patch('web.service.get_web_service', return_value=None)]
        for p in self._patches:
            p.start()
        from gui.settings.guiRemoteGuiSettings import RemoteGuiSettings
        self.tab = RemoteGuiSettings(ttk.Notebook(self.root))

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self.root.destroy()
        super().tearDown()

    def test_fields_in_the_limits_box(self):
        for key in ('max_conn', 'max_conn_ip'):
            box = self.tab._widgets[key].master.master
            self.assertEqual(str(box.cget('text')), str(self.tab._widgets['max_gui'].master.master.cget('text')))

    def test_saved_with_set_web_cfg_only(self):
        self.tab._vars['max_conn'].set('20')
        self.tab._vars['max_conn_ip'].set('3')
        self.assertTrue(self.tab.has_changes())
        writes = []
        real = Main_CFG.set_web_cfg

        def spy(cfg_self, value):
            writes.append(value)
            return real(cfg_self, value)
        with patch.object(Main_CFG, 'set_web_cfg', spy), patch('web.service.apply_web'):
            self.assertTrue(self.tab.save_config())
        self.assertEqual(len(writes), 1)
        area = self.cfg.get_web_cfg()[GUI_AREA]
        self.assertEqual((area['max_conn'], area['max_conn_ip']), (20, 3))
        self.assertFalse(area['enabled'])               # nothing switched on
        self.assertFalse(self.tab.has_changes())

    def test_error_keeps_the_stored_values(self):
        self.tab._vars['max_conn'].set('2')
        self.tab._vars['max_conn_ip'].set('5')
        self.assertFalse(self.tab.save_config())
        self.assertNotIn(GUI_AREA, self.cfg.get_web_cfg())
        self.assertIn('rgui_err_conn_ip', [e[1] for e in self.tab.errors])


class TestFits(PageFitTest):
    def page(self):
        from gui.settings.guiRemoteGuiSettings import RemoteGuiSettings
        return RemoteGuiSettings

    def run_fit(self, wider):
        with patch('web.service.get_web_service', return_value=None):
            if wider:                   # every theme the user can choose (KOORDINATION>GUI-2-2), +10 %
                self.assertFitsWiderFonts(self.page(), langs=all_langs(), themes=THEMES)
            else:
                self.assertEqual(self.misfits(self.page(), langs=all_langs(), themes=THEMES), [])

    def test_fits_every_language(self):
        self.run_fit(False)

    def test_fits_wider_fonts(self):
        self.run_fit(True)


if __name__ == '__main__':
    unittest.main()
