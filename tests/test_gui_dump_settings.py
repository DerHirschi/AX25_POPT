import cli  # noqa: F401  (import order: avoids circular imports)
"""Audit R42 B10: the periodic station dump (log_cfg dump_on/dump_min, PRIO 65 D2c) can be switched on in the
settings tab "General" › Logs (gui/settings/general_model.py, guiGeneralSettings.py). Off by default, local form
only (the remote form and an import never switch it on), old configs without the keys load with the defaults.
A shorter interval counts from now (core/diag/station_dump.PeriodicDump)."""
import unittest
from unittest.mock import patch

from cfg.default_config import getNew_maniGUI_parm
from cfg.logger_config import DUMP_LIMITS, getNew_logging_cfg
from cfg.popt_config import Main_CFG
from cfg.units import getNew_unit_cfg
from cfg_tmpdir import TmpDataDirMixin
from fnc.str_fnc import get_strTab
from gui.settings import general_model as model

KEYS = ('cfg_gen_dump', 'cfg_gen_dump_on', 'cfg_gen_dump_min', 'cfg_gen_dump_hint')


def start(log_cfg=None):
    gui = getNew_maniGUI_parm()
    gui.update(gui_lang=1, gui_cfg_qth='Testhausen', gui_cfg_locator='JO31NF', param_autosave=30)
    return gui, getNew_unit_cfg(), getNew_logging_cfg() if log_cfg is None else log_cfg, {'disconnect_timeout': 10}


class ModelTest(unittest.TestCase):
    def test_default_off_and_round_trip(self):
        cfgs = start()
        form = model.form_from_cfg(*cfgs)
        self.assertIs(form['dump_on'], False)
        self.assertEqual(form['dump_min'], str(DUMP_LIMITS['dump_min'][0]))
        result, errors = model.collect(form, *cfgs)
        self.assertEqual(errors, [])
        self.assertEqual((result['log']['dump_on'], result['log']['dump_min']), (False, 60))
        self.assertNotIn('log', model.changed_parts(result, *cfgs))

    def test_switch_on_with_interval(self):
        cfgs = start()
        form = dict(model.form_from_cfg(*cfgs), dump_on=True, dump_min='15')
        result, errors = model.collect(form, *cfgs)
        self.assertEqual(errors, [])
        self.assertEqual((result['log']['dump_on'], result['log']['dump_min']), (True, 15))
        self.assertEqual(model.changed_parts(result, *cfgs), {'log'})

    def test_interval_out_of_range_names_the_field(self):
        cfgs = start()
        low, high = DUMP_LIMITS['dump_min'][1:]
        for bad in (str(low - 1), str(high + 1), 'x'):
            with self.subTest(bad=bad):
                form = dict(model.form_from_cfg(*cfgs), dump_on=True, dump_min=bad)
                _result, errors = model.collect(form, *cfgs)
                self.assertEqual(errors, [('dump_min', 'cfg_err_number', ('cfg_gen_dump_min', low, high))])

    def test_old_config_without_the_keys(self):
        old = {'retention_days': 30, 'max_mb': 10, 'files': 3}             # log_cfg of a PoPT before D2c
        form = model.form_from_cfg(*start(old))
        self.assertEqual((form['dump_on'], form['dump_min']), (False, '60'))

    def test_form_without_the_fields_keeps_the_values(self):
        """ the remote form has no dump fields: the stored switch is neither set nor cleared """
        stored = dict(getNew_logging_cfg(), dump_on=True, dump_min=30)
        cfgs = start(stored)
        form = model.form_from_cfg(*cfgs)
        del form['dump_on'], form['dump_min']
        result, errors = model.collect(form, *cfgs)
        self.assertEqual(errors, [])
        self.assertEqual((result['log']['dump_on'], result['log']['dump_min']), (True, 30))

    def test_texts_in_every_language(self):
        for key in KEYS:
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertGreater(len(set(texts)), 3, key)


class IntervalTest(unittest.TestCase):
    def test_shorter_interval_counts_from_now(self):
        from core.diag.station_dump import PeriodicDump
        now = [1000.0]
        cfg = [(True, 60)]
        dump = PeriodicDump(None, clock=lambda: now[0], cfg_fn=lambda: cfg[0])
        dump.run_once = lambda: None
        self.assertTrue(dump.tick())                                     # switched on: first dump at once
        dump._thread.join(1)
        now[0] += 5 * 60
        self.assertFalse(dump.tick())                                    # 60 min: not yet
        cfg[0] = (True, 5)                                               # the user sets 5 min
        self.assertFalse(dump.tick())                                    # due 5 min from now, not in 55 min
        now[0] += 5 * 60
        self.assertTrue(dump.tick())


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
        self.ttk = ttk

    def tab(self, **kw):
        from gui.settings.guiGeneralSettings import GeneralSettings
        notebook = self.ttk.Notebook(self.root)
        tab = GeneralSettings(notebook, None, **kw)
        notebook.add(tab, text='x')
        notebook.pack()
        self.root.update()
        return tab

    def tearDown(self):
        for p in getattr(self, '_patches', ()):
            p.stop()
        if getattr(self, 'root', None) is not None:
            self.root.destroy()
        super().tearDown()

    def test_switch_on_is_saved(self):
        tab = self.tab()
        self.assertFalse(tab.has_changes())
        self.assertIs(tab._vars['dump_on'].get(), False)                 # off by default
        tab._vars['dump_on'].set(True)
        tab._vars['dump_min'].set('10')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        log = self.cfg.get_logging_cfg()
        self.assertEqual((log['dump_on'], log['dump_min']), (True, 10))
        self.assertFalse(tab.has_changes())

    def test_bad_interval_writes_nothing(self):
        tab = self.tab()
        before = dict(self.cfg.get_logging_cfg())
        tab._vars['dump_on'].set(True)
        tab._vars['dump_min'].set('2')
        self.assertFalse(tab.save_config())
        self.assertIn(str(DUMP_LIMITS['dump_min'][1]), tab._error_label.cget('text'))
        self.assertEqual(self.cfg.get_logging_cfg(), before)

    def test_group_is_on_the_logs_page(self):
        tab = self.tab()
        page = tab._inner_pages['cfg_gen_logs']
        titles = [w.cget('text') for w in page.winfo_children() if w.winfo_class() == 'TLabelframe']
        self.assertIn(get_strTab('cfg_gen_dump', 1), titles)


if __name__ == '__main__':
    unittest.main()
