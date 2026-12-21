import cli  # noqa: F401  (import order: avoids circular imports)
"""CORE>GUI-3 / PRIO 34: field 'disconnect links at shutdown, max. s' in the settings tab "General"
(gui/settings/general_model.py, guiGeneralSettings.py); key shutdown_cfg.disconnect_timeout, 0..120 s."""
import unittest
from unittest.mock import patch

from cfg.default_config import getNew_maniGUI_parm, getNew_shutdown_cfg
from cfg.logger_config import getNew_logging_cfg
from cfg.popt_config import Main_CFG
from cfg.schema.general import DISCONNECT_TIMEOUT_MAX
from cfg.units import getNew_unit_cfg
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import general_model as model


def start():
    gui = getNew_maniGUI_parm()
    gui.update(gui_lang=1, gui_cfg_qth='Testhausen', gui_cfg_locator='JO31NF', param_autosave=30)
    return gui, getNew_unit_cfg(), getNew_logging_cfg()


class ModelTest(unittest.TestCase):
    def test_limits_follow_the_schema(self):
        self.assertEqual(model.SHUTDOWN_LIMITS, (0, DISCONNECT_TIMEOUT_MAX))

    def test_round_trip_and_default(self):
        gui, unit, log = start()
        form = model.form_from_cfg(gui, unit, log, {'disconnect_timeout': 25})
        self.assertEqual(form['shutdown_timeout'], '25')
        result, errors = model.collect(form, gui, unit, log, {'disconnect_timeout': 25})
        self.assertEqual(errors, [])
        self.assertEqual(result['shutdown'], {'disconnect_timeout': 25})
        self.assertNotIn('shutdown', model.changed_parts(result, gui, unit, log, {'disconnect_timeout': 25}))
        default = getNew_shutdown_cfg()['disconnect_timeout']
        self.assertEqual(model.form_from_cfg(gui, unit, log)['shutdown_timeout'], str(default))
        self.assertEqual(model.shutdown_timeout({'disconnect_timeout': 'x'}), default)
        self.assertEqual(model.shutdown_timeout({'disconnect_timeout': 999}), DISCONNECT_TIMEOUT_MAX)

    def test_change_and_errors(self):
        gui, unit, log = start()
        form = model.form_from_cfg(gui, unit, log, {'disconnect_timeout': 10})
        form['shutdown_timeout'] = '0'                       # 0 = hard at once, allowed
        result, errors = model.collect(form, gui, unit, log, {'disconnect_timeout': 10})
        self.assertEqual((errors, result['shutdown']['disconnect_timeout']), ([], 0))
        self.assertIn('shutdown', model.changed_parts(result, gui, unit, log, {'disconnect_timeout': 10}))
        for bad in ('121', '-1', 'zehn'):
            form['shutdown_timeout'] = bad
            _result, errors = model.collect(form, gui, unit, log, {'disconnect_timeout': 10})
            self.assertEqual(errors, [('shutdown_timeout', 'cfg_err_number',
                                       ('cfg_gen_shutdown_timeout', 0, DISCONNECT_TIMEOUT_MAX))], bad)

    def test_form_without_the_field_keeps_the_value(self):
        gui, unit, log = start()
        form = model.form_from_cfg(gui, unit, log)
        del form['shutdown_timeout']
        result, errors = model.collect(form, gui, unit, log, {'disconnect_timeout': 42, 'other': 1})
        self.assertEqual(errors, [])
        self.assertEqual(result['shutdown'], {'disconnect_timeout': 42, 'other': 1})   # unknown keys stay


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
        gui, _unit, _log = start()
        self.cfg.set_guiPARM_main(gui)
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

    def test_field_saves_shutdown_cfg(self):
        self.assertFalse(self.tab.has_changes())
        self.tab._vars['shutdown_timeout'].set('30')
        self.assertTrue(self.tab.has_changes())
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg.get_CFG_by_key('shutdown_cfg')['disconnect_timeout'], 30)
        self.assertFalse(self.tab.has_changes())

    def test_bad_value_writes_nothing(self):
        before = dict(self.cfg.get_CFG_by_key('shutdown_cfg'))
        self.tab._vars['shutdown_timeout'].set('500')
        self.assertFalse(self.tab.save_config())
        self.assertIn(str(DISCONNECT_TIMEOUT_MAX), self.tab._error_label.cget('text'))
        self.assertEqual(self.cfg.get_CFG_by_key('shutdown_cfg'), before)


if __name__ == '__main__':
    unittest.main()
