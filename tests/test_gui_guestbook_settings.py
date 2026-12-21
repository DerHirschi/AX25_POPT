import cli  # noqa: F401  (import order: avoids circular imports)
"""CLI>GUI-3 / R36: guestbook of the node CLI in the settings tab "General" (gui/settings/general_model.py,
guiGeneralSettings.py): switch and three limits, config key 'guestbook' (DEV-Config cfg/guestbook_cfg.py),
off by default."""
import unittest
from unittest.mock import patch

from cfg.default_config import getNew_maniGUI_parm
from cfg.guestbook_cfg import LIMITS, getNew_guestbook_cfg
from cfg.logger_config import getNew_logging_cfg
from cfg.popt_config import Main_CFG
from cfg.units import getNew_unit_cfg
from cfg_tmpdir import TmpDataDirMixin
from fnc.str_fnc import get_strTab
from gui.settings import general_model as model

KEYS = ('cfg_gen_guestbook', 'cfg_gen_gb_on', 'cfg_gen_gb_interval', 'cfg_gen_gb_per_day', 'cfg_gen_gb_keep',
        'cfg_gen_gb_hint')


def start():
    gui = getNew_maniGUI_parm()
    gui.update(gui_lang=1, gui_cfg_qth='Testhausen', gui_cfg_locator='JO31NF', param_autosave=30)
    return gui, getNew_unit_cfg(), getNew_logging_cfg(), {'disconnect_timeout': 10}


class ModelTest(unittest.TestCase):
    def test_default_off_and_round_trip(self):
        cfgs = start()
        form = model.form_from_cfg(*cfgs)                               # no guestbook config: defaults
        self.assertIs(form['gb_on'], False)
        self.assertEqual((form['gb_interval'], form['gb_per_day'], form['gb_keep']), ('10', '5', '50'))
        result, errors = model.collect(form, *cfgs, getNew_guestbook_cfg())
        self.assertEqual(errors, [])
        self.assertEqual(result['guestbook'], getNew_guestbook_cfg())
        self.assertNotIn('guestbook', model.changed_parts(result, *cfgs, getNew_guestbook_cfg()))

    def test_change(self):
        cfgs = start()
        stored = dict(getNew_guestbook_cfg(), future=1)                 # key of a newer PoPT stays
        form = model.form_from_cfg(*cfgs, stored)
        form.update(gb_on=True, gb_interval='0', gb_per_day='0', gb_keep='1000')
        result, errors = model.collect(form, *cfgs, stored)
        self.assertEqual(errors, [])
        self.assertEqual(result['guestbook'], {'on': True, 'flood_interval_min': 0, 'flood_per_day': 0,
                                               'keep': 1000, 'future': 1})
        self.assertEqual(model.changed_parts(result, *cfgs, stored), {'guestbook'})

    def test_errors_name_the_field(self):
        cfgs = start()
        form = model.form_from_cfg(*cfgs)
        for field, key, bad in (('gb_interval', 'flood_interval_min', '1441'), ('gb_per_day', 'flood_per_day', 'x'),
                                ('gb_keep', 'keep', '0')):
            with self.subTest(field=field):
                form2 = dict(form, **{field: bad})
                _result, errors = model.collect(form2, *cfgs)
                self.assertEqual(errors, [(field, 'cfg_err_number', (model.FIELD_LABELS[field], *LIMITS[key]))])

    def test_form_without_the_fields_keeps_the_values(self):
        cfgs = start()
        form = model.form_from_cfg(*cfgs)
        for field in ('gb_on', 'gb_interval', 'gb_per_day', 'gb_keep'):
            del form[field]
        stored = {'on': True, 'flood_interval_min': 3, 'flood_per_day': 2, 'keep': 9}
        result, errors = model.collect(form, *cfgs, stored)
        self.assertEqual((errors, result['guestbook']), ([], stored))

    def test_texts_in_every_language(self):
        for key in KEYS:
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertGreater(len(set(texts)), 5, key)


class TabTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import tkinter as tk
        from tkinter import ttk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.cfg = Main_CFG()
        self.cfg.set_guiPARM_main(start()[0])
        self._patches = [patch('gui.settings.guiGeneralSettings.POPT_CFG', self.cfg),
                         patch('gui.settings.settings_base.POPT_CFG', self.cfg)]
        for p in self._patches:
            p.start()
        from gui.settings.guiGeneralSettings import GeneralSettings
        notebook = ttk.Notebook(self.root)
        self.tab = GeneralSettings(notebook, None)
        notebook.add(self.tab, text='x')
        notebook.pack()
        self.root.update()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def test_switch_and_limits_are_saved(self):
        self.assertFalse(self.tab.has_changes())
        self.assertIs(self.tab._vars['gb_on'].get(), False)             # off by default
        self.tab._vars['gb_on'].set(True)
        self.tab._vars['gb_keep'].set('200')
        self.assertTrue(self.tab.has_changes())
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg.get_guestbook_cfg(), {'on': True, 'flood_interval_min': 10, 'flood_per_day': 5,
                                                        'keep': 200})
        self.assertFalse(self.tab.has_changes())

    def test_bad_value_writes_nothing(self):
        before = self.cfg.get_guestbook_cfg()
        self.tab._vars['gb_on'].set(True)
        self.tab._vars['gb_per_day'].set('5000')
        self.assertFalse(self.tab.save_config())
        self.assertIn('1000', self.tab._error_label.cget('text'))
        self.assertEqual(self.cfg.get_guestbook_cfg(), before)


if __name__ == '__main__':
    unittest.main()
