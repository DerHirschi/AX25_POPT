import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config K7 round 1: settings tab "General" (Tk-free model + tab) and OK/Cancel of the
settings window (OK = save and close, Cancel asks on changes).

Tab tests need a display: run headless with xvfb-run -a (skipped without DISPLAY).
"""
import os
import unittest
from unittest.mock import patch

from cfg.default_config import getNew_maniGUI_parm
from cfg.logger_config import LOG_LIMITS, getNew_logging_cfg
from cfg.popt_config import Main_CFG
from cfg.units import getNew_unit_cfg
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import general_model as model
from tests.display_ok import display_ok


def start():
    gui = getNew_maniGUI_parm()
    gui.update(gui_lang=1, gui_cfg_qth='Testhausen', gui_cfg_locator='JO31NF', param_autosave=30)
    return gui, getNew_unit_cfg(), getNew_logging_cfg()


class ModelTest(unittest.TestCase):
    def test_round_trip_without_changes(self):
        gui, unit, log = start()
        form = model.form_from_cfg(gui, unit, log)
        self.assertEqual(form['language'], 'EN')
        self.assertEqual(form['autosave'], '30')
        self.assertEqual(form['text_win'], 'TX → QSO → Monitor')
        result, errors = model.collect(form, gui, unit, log)
        self.assertEqual(errors, [])
        self.assertEqual(model.changed_parts(result, gui, unit, log), set())

    def test_changes_per_part(self):
        gui, unit, log = start()
        form = model.form_from_cfg(gui, unit, log)
        form.update(language='DE', locator=' jo31 ', text_win='Monitor → QSO → TX', unit_system='imperial',
                    wind_unit='kn', log_files='7')
        result, errors = model.collect(form, gui, unit, log)
        self.assertEqual(errors, [])
        self.assertEqual(result['gui']['gui_lang'], 0)
        self.assertEqual(result['gui']['gui_cfg_locator'], 'JO31')
        self.assertEqual(result['gui']['gui_cfg_txtWin_pos'], (2, 1, 0))
        # PRIO 184 (rest d): the date format of the GUI is part of the units (German from the factory)
        self.assertEqual(result['unit'], {'unit_system': 'imperial', 'wind_unit': 'kn', 'date_fmt': 'de'})
        self.assertEqual(result['log']['files'], 7)
        self.assertEqual(model.changed_parts(result, gui, unit, log), {'gui', 'unit', 'log'})

    def test_old_list_value_of_text_win_is_no_change(self):
        gui, unit, log = start()
        gui['gui_cfg_txtWin_pos'] = [1, 0, 2]       # loaded from an old config as list
        form = model.form_from_cfg(gui, unit, log)
        self.assertEqual(form['text_win'], 'QSO → TX → Monitor')
        result, _errors = model.collect(form, gui, unit, log)
        self.assertEqual(model.changed_parts(result, gui, unit, log), set())

    def test_errors(self):
        gui, unit, log = start()
        form = model.form_from_cfg(gui, unit, log)
        form.update(locator='XX99', autosave='abc', log_max_mb='0', gui_cfg_vor_bg_col='#12')
        _result, errors = model.collect(form, gui, unit, log)
        fields = [field for field, _key, _args in errors]
        self.assertEqual(fields, ['locator', 'autosave', 'gui_cfg_vor_bg_col', 'log_max_mb'])
        self.assertEqual(errors[1], ('autosave', 'cfg_err_number', ('cfg_gen_autosave_min', 0, 1440)))
        low, high = LOG_LIMITS['max_mb'][1:]
        self.assertEqual(errors[3], ('log_max_mb', 'cfg_err_number', ('cfg_gen_log_max_mb', low, high)))

    def test_locator_formats(self):
        gui, unit, log = start()
        for locator, ok in (('', True), ('JO31', True), ('jo31nf', True), ('JO31NF42', True), ('JO3', False),
                            ('JO31N', False), ('SA31', False), ('JO31NZ', False)):
            form = model.form_from_cfg(gui, unit, log)
            form['locator'] = locator
            _result, errors = model.collect(form, gui, unit, log)
            self.assertEqual(not errors, ok, locator)

    def test_unknown_values_fall_back(self):
        gui, unit, log = start()
        gui['gui_lang'] = 99
        form = model.form_from_cfg(gui, {'unit_system': 'x', 'wind_unit': 'y'}, {'files': 'many'})
        self.assertIn(form['language'], model.language_names())
        self.assertEqual((form['unit_system'], form['wind_unit']), ('metric', ''))
        self.assertEqual(form['log_files'], str(LOG_LIMITS['files'][0]))

    def test_style_names_do_not_grow_the_constants(self):
        from cfg.constant import STYLES_BULD_IN_LINUX
        before = list(STYLES_BULD_IN_LINUX)
        for _i in range(3):
            names = model.style_names(True, True)
        self.assertEqual(STYLES_BULD_IN_LINUX, before)
        self.assertEqual(len(names), len(set(names)))
        self.assertIn('awdark', names)

    def test_model_is_tk_free(self):
        import ast
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'gui', 'settings', 'general_model.py')
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        modules = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        modules |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertFalse([m for m in modules if m and m.startswith('tk')])


class FakeTab:
    def __init__(self, errors=(), changes=False, saved=True):
        self.errors = list(errors)
        self._changes = changes
        self._saved = saved
        self.saved_calls = 0

    def save_config(self):
        self.saved_calls += 1
        return self._saved and not self.errors

    def has_changes(self):
        return self._changes


class FakeSettingsWin:
    """ Just enough of SettingsMain for its OK/Save/Cancel methods. """
    def __init__(self, tabs):
        from gui.settings.guiSettingsMain import SettingsMain
        self._cls = SettingsMain
        self._tab_list = tabs
        self._lang = 0
        self.messages = []
        self.closed = False
        self.selected = None
        test = self

        class Root:
            def sysMsg_to_monitor(self, text):
                test.messages.append(text)

            def set_text_tags(self):
                pass

        class Notebook:
            def select(self, tab):
                test.selected = tab

        self._root_win = Root()
        self._tabControl = Notebook()

    def __getattr__(self, name):
        method = getattr(self._cls, name)
        return method.__get__(self)

    def destroy_win(self):
        self.closed = True


class SettingsWindowTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self._patch = patch('gui.settings.guiSettingsMain.POPT_CFG', self.cfg)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self.cfg.close_saves(timeout=30)
        super().tearDown()

    def test_ok_saves_and_closes(self):
        tab = FakeTab()
        win = FakeSettingsWin({'general_settings': tab})
        win._ok_btn()
        self.assertEqual(tab.saved_calls, 1)
        self.assertTrue(win.closed)
        self.assertTrue(self.cfg.flush_saves(30))
        # Fern-GUI S2: the window saves nothing itself; nothing changed, nothing written
        self.assertFalse(os.path.isfile(os.path.join('data', 'popt_cfg.popt')))

    def test_ok_writes_what_a_tab_changed(self):
        """ a tab writes into the window's transaction; without a core connection it is applied and saved here
        (in PoPT: cfg.set, saved by the core) """
        from gui.settings import guiSettingsMain as gsm
        from gui.settings.cfg_write import cfg_tx
        cfg = self.cfg

        class Tab(FakeTab):
            def save_config(tab):
                with cfg_tx(win) as tx:
                    tx.set_prp_cfg(dict(cfg.prp_cfg, handshake_timeout=120))
                return super().save_config()
        win = FakeSettingsWin({'prp_settings': Tab()})
        with patch('gui.settings.cfg_write._module_cfg', return_value=cfg):
            self.assertEqual(gsm.SettingsMain._save_cfg(win), '')
        self.assertEqual(cfg.prp_cfg['handshake_timeout'], 120)
        self.assertTrue(cfg.flush_saves(30))
        self.assertTrue(os.path.isfile(os.path.join('data', 'popt_cfg.popt')))

    def test_ok_with_errors_stays_open(self):
        bad = FakeTab(errors=[('x', 'cfg_err_locator', ())])
        win = FakeSettingsWin({'F-Text': FakeTab(), 'general_settings': bad})
        win._ok_btn()
        self.assertFalse(win.closed)
        self.assertIs(win.selected, bad)
        self.assertTrue(any('general' in m.lower() or 'allgemein' in m.lower() or '„' in m for m in win.messages))

    def test_cancel_asks_only_on_changes(self):
        win = FakeSettingsWin({'general_settings': FakeTab(changes=False), 'old': object()})
        with patch('gui.settings.guiSettingsMain.messagebox.askyesno') as ask:
            win._abort_btn()
        ask.assert_not_called()
        self.assertTrue(win.closed)

        win = FakeSettingsWin({'general_settings': FakeTab(changes=True)})
        with patch('gui.settings.guiSettingsMain.messagebox.askyesno', return_value=False) as ask:
            win._abort_btn()
        ask.assert_called_once()
        self.assertFalse(win.closed)
        with patch('gui.settings.guiSettingsMain.messagebox.askyesno', return_value=True):
            win._abort_btn()
        self.assertTrue(win.closed)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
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
        self.autosave_calls = []
        test = self

        class Core:
            class api:
                @staticmethod
                def set_autosave_param():
                    test.autosave_calls.append(1)

        # R56: the autosave interval goes to the core as core.autosave_reinit (its handler runs on this api)
        from gui_fake_client import CoreRowsClient
        from types import SimpleNamespace
        win = SimpleNamespace(ui_client=CoreRowsClient(dict, run_commands=True, api=Core.api))

        from gui.settings.guiGeneralSettings import GeneralSettings
        notebook = ttk.Notebook(self.root)
        self.tab = GeneralSettings(notebook, win)
        notebook.add(self.tab, text='x')
        notebook.pack()
        self.root.update()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def test_no_changes(self):
        self.assertFalse(self.tab.has_changes())
        self.assertFalse(self.tab.save_config())
        self.assertEqual(self.autosave_calls, [])

    def test_save_units_logs_colors(self):
        self.tab._vars['unit_system'].set('imperial')
        self.tab._vars['wind_text'].set('m/s')
        self.tab._vars['log_retention_days'].set('12')
        self.tab._vars['autosave'].set('15')
        self.tab.set_color('gui_cfg_vor_bg_col', '#102030')
        self.assertTrue(self.tab.has_changes())
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.tab.errors, [])
        self.assertEqual(self.cfg.get_unit_cfg(), {'unit_system': 'imperial', 'wind_unit': 'm/s', 'date_fmt': 'de'})
        self.assertEqual(self.cfg.get_logging_cfg()['retention_days'], 12)
        gui = self.cfg.load_guiPARM_main()
        self.assertEqual((gui['param_autosave'], gui['gui_cfg_vor_bg_col']), (15, '#102030'))
        self.assertEqual(self.autosave_calls, [1])
        self.assertFalse(self.tab.has_changes())        # saved = new start state

    def test_errors_write_nothing(self):
        self.tab._vars['locator'].set('nonsense')
        self.tab._vars['unit_system'].set('imperial')
        self.assertFalse(self.tab.save_config())
        self.assertEqual([e[0] for e in self.tab.errors], ['locator'])
        self.assertIn('JO31', self.tab._error_label.cget('text'))
        self.assertEqual(self.cfg.get_unit_cfg()['unit_system'], 'metric')
        self.tab._vars['autosave'].set('99999')
        self.tab.save_config()
        self.assertIn('1440', self.tab._error_label.cget('text'))


if __name__ == '__main__':
    unittest.main()
