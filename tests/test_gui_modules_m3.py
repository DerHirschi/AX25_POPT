"""
N131 M3 (DEV-Plan-Wizard/berichte/SKIZZE_GUI_MODULE.md 2, 4, 5): the window 'Modules …' (profiles and ticks, a note
that hiding keeps everything running) and the view step of the first start wizard. Only the GUI config changes.
"""
import types
import unittest
from unittest import mock

from core.wizard import first_start
from core.wizard.model import WizardRun
from gui import gui_modules as gm


def _destroy(root):
    try:
        root.destroy()
    except Exception:
        pass


class TestModel(unittest.TestCase):
    def test_profile_and_custom(self):
        from gui.wizard.modules_app import ModulesModel
        model = ModulesModel(gm.make_cfg(gm.PROFILES['term']))
        self.assertEqual(model.profile, 'term')
        model.select_profile('term_mail')
        self.assertEqual(model.on, set(gm.PROFILES['term_mail']))
        model.tick('aprs', True)                    # a tick away from the profile
        self.assertEqual(model.profile, gm.CUSTOM)
        self.assertEqual(model.value(), {'profile': gm.CUSTOM, 'on': ['term', 'bbs', 'aprs', 'ft']})
        model.tick('aprs', False)
        self.assertEqual(model.value(), {'profile': 'term_mail', 'on': []})

    def test_term_cannot_go(self):
        from gui.wizard.modules_app import ModulesModel
        model = ModulesModel(None)                  # missing value: everything
        self.assertEqual(model.profile, 'all')
        model.tick('term', False)
        self.assertIn('term', model.on)

    def test_every_module_has_a_drawn_icon(self):
        from gui.wizard import icons
        from gui.wizard.modules_app import PROFILE_ICON
        for mid, _key, icon, _mand in gm.MODULES:
            self.assertIn(icon, icons.NAMES, mid)
        for pid in gm.PROFILE_ORDER:
            self.assertIn(PROFILE_ICON[pid], icons.NAMES, pid)

    def test_store_modules(self):
        from gui.guiMain import module_hint
        stored = {}
        with mock.patch.object(module_hint.POPT_CFG, 'load_guiPARM_main', return_value={'x': 1}), \
                mock.patch('gui.guiMain.ui_access.gui_cfg_set', side_effect=lambda o, a, v: stored.update({a: v})):
            out = module_hint.store_modules(object(), {'profile': 'custom', 'on': ['aprs', 'bogus']})
        self.assertEqual(out, {'profile': 'custom', 'on': ['term', 'aprs']})
        self.assertEqual(stored, {'gui_main_parm': {'x': 1, 'gui_cfg_modules': out}})


class TestFirstStartStep(unittest.TestCase):
    def test_profiles_match_the_gui(self):
        self.assertEqual(tuple(p for p, _i in first_start.MODULE_PROFILES), gm.PROFILE_ORDER)
        for pid in gm.PROFILE_ORDER:
            self.assertEqual(first_start.modules_value(pid), gm.make_cfg(gm.PROFILES[pid]))
        self.assertEqual(first_start.MODULES_DEFAULT, gm.DEFAULT_PROFILE)

    def test_step_after_station_not_with_ports(self):
        ids = [s.id for s in WizardRun(first_start.build(), state={'way': 'later'}).visible_steps()]
        self.assertEqual(ids[ids.index('station') + 1], 'modules')
        ids = [s.id for s in WizardRun(first_start.build(has_ports=True), state={'way': 'later'}).visible_steps()]
        self.assertNotIn('modules', ids)

    def test_plan_line(self):
        run = WizardRun(first_start.build(), state={'call': 'MD1ABC', 'way': 'later', 'modules': 'term'})
        self.assertIn('wz_ch_mod_term', [c.text_key for c in run.plan()])
        self.assertNotIn('wz_ch_mod_term', [c.text_key for c in first_start.plan({'call': 'MD1ABC'})])

    def cfg(self):
        cfg = mock.Mock(spec=['load_guiPARM_main', 'save_guiPARM_main', 'get_port_CFGs'])
        cfg.load_guiPARM_main.return_value = {'gui_parm_style_name': 'clam'}
        return cfg

    def test_apply_stores_the_view(self):
        cfg = self.cfg()
        first_start.apply({'call': 'MD1ABC', 'way': 'later', 'modules': 'term_mail'},
                          dict(cfg=cfg, save_setup=lambda *a, **k: True, backup=None))
        cfg.save_guiPARM_main.assert_called_once_with({'gui_parm_style_name': 'clam',
                                                       'gui_cfg_modules': {'profile': 'term_mail', 'on': []}})

    def test_apply_takes_it_back_when_the_station_fails(self):
        cfg = self.cfg()
        first_start.apply({'call': 'MD1ABC', 'way': 'later', 'modules': 'term'},
                          dict(cfg=cfg, save_setup=lambda *a, **k: False, backup=None))
        self.assertEqual(cfg.save_guiPARM_main.call_args_list[-1], mock.call({'gui_parm_style_name': 'clam'}))

    def test_no_step_no_write(self):
        cfg = self.cfg()
        first_start.apply({'call': 'MD1ABC', 'way': 'later'}, dict(cfg=cfg, save_setup=lambda *a, **k: True,
                                                                     backup=None))
        cfg.save_guiPARM_main.assert_not_called()

    def test_texts_in_11_languages(self):
        from cfg.string_tab_modules import STR_TABLE_MODULES
        keys = ['wz_fs_modules_title', 'wz_fs_modules_help', 'wz_fs_modules', 'mod_win_title', 'mod_win_help',
                'mod_win_profile', 'mod_win_single', 'mod_win_run', 'mod_win_sett_open', 'mod_win_save',
                'mod_win_cancel'] + ['wz_ch_mod_' + p for p in gm.PROFILE_ORDER]
        for key in keys:
            self.assertEqual(len(STR_TABLE_MODULES[key]), 11, key)
            self.assertTrue(all(STR_TABLE_MODULES[key]), key)


class TestWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        self.applied = []

    def make(self, cfg=None, lang=0, settings_open=False):
        from gui.wizard.modules_app import ModulesWindow
        win = ModulesWindow(self.root, lang, cfg, self.applied.append, settings_open=settings_open)
        self.addCleanup(win.close)
        self.root.update_idletasks()
        return win

    def test_profile_sets_ticks_and_apply(self):
        win = self.make(gm.make_cfg(gm.PROFILES['all']))
        win.select_profile('term')
        self.assertEqual({m for m, v in win.tick_vars.items() if v.get()}, {'term'})
        self.assertEqual(win.custom_label.cget('text'), '')
        win.tick('bbs', True)
        self.assertEqual(win.profile_var.get(), gm.CUSTOM)
        self.assertTrue(win.custom_label.cget('text'))
        win.apply()
        self.assertEqual(self.applied, [{'profile': gm.CUSTOM, 'on': ['term', 'bbs']}])
        self.assertTrue(win._closed)

    def test_cancel_stores_nothing(self):
        win = self.make()
        win.select_profile('term')
        win.close()
        self.assertEqual(self.applied, [])

    def test_notes(self):
        win = self.make(settings_open=True)
        self.assertTrue(win.note_run.winfo_manager())
        self.assertTrue(win.note_sett.winfo_manager())
        self.assertFalse(self.make().note_sett.winfo_manager())

    def test_window_does_not_scroll(self):
        """ user rule: no scrolling at 1280x720 and 1536x810, also with 10 % larger fonts, every language """
        from gui.gui_classes.guiCL_fit import overflow, scale_fonts, scroll_report
        from gui.wizard.modules_app import WIN_H, WIN_W
        for factor in (1.0, 1.1):
            if factor != 1.0:
                scale_fonts(self.root, factor)
            for lang in range(11):
                win = self.make(lang=lang, settings_open=True)
                self.assertEqual(scroll_report(win.win), [])
                for _w, height in ((1280, 720), (1536, 810)):
                    win.win.geometry(f'{WIN_W}x{min(WIN_H, height - 60)}')
                    win.win.update()
                    self.assertEqual(overflow(win.win), [], (factor, lang, height))
                    self.assertLessEqual(win.win.winfo_reqheight(), min(WIN_H, height - 60) + 4,
                                         (factor, lang, height))
                win.close()


class TestOpeners(unittest.TestCase):
    def test_setup_center_and_menu(self):
        from gui.wizard import center_app
        with mock.patch('gui.wizard.modules_app.open_modules_window', return_value='w') as opener:
            self.assertEqual(center_app._open_assistant('gui', 'modules'), 'w')
        opener.assert_called_once_with('gui')
        from gui.guiMain import menubar_model
        self.assertIn('modules', {it[1] for _m, items in menubar_model.MENUBAR for it in items
                                  if isinstance(it, tuple)})

    def test_apply_stores_and_rebuilds(self):
        from gui.wizard import modules_app
        gui = types.SimpleNamespace(main_win=None, apply_modules=mock.Mock(),
                                    toplevel_manager=types.SimpleNamespace(settings_win=None))
        with mock.patch.object(modules_app, 'ModulesWindow') as window, \
                mock.patch('gui.guiMain.module_hint.store_modules') as store, \
                mock.patch('gui.guiMain.module_hint.modules_cfg', return_value=None):
            window.return_value._closed = False
            modules_app._OPEN.clear()
            modules_app.open_modules_window(gui)
            on_apply = window.call_args[0][3]
            on_apply({'profile': 'term', 'on': []})
            modules_app._OPEN.clear()
        store.assert_called_once_with(gui, {'profile': 'term', 'on': []})
        gui.apply_modules.assert_called_once_with()
        self.assertFalse(window.call_args[1]['settings_open'])


if __name__ == '__main__':
    unittest.main()
