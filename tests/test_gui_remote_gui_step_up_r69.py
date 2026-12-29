import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings page "Remote GUI", R69 (KOORDINATION, S4 secret_read): the switch web.gui.step_up - a remote admin enters
the password again before secrets are shown (10 minutes per login). Off by default, only at the core's computer
(the page writes with set_web_cfg, the section web is local only), with a short hint under it; the console
'--web gui on|off --web-step-up on|off' (core/console_web.py) with an audit line. The page fits at 1280x720 and
1536x810 in every language, also with 10 % wider fonts.
Counter check: without the field the model and page tests fail; without step_up in run_web the console tests.
Example values only (MD<n>xxx, port 10093+n, RFC 5737).
"""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock
from unittest.mock import patch

import core.console_web as cw
from cfg.popt_config import Main_CFG
from cfg.web_cfg import GUI_AREA, getNew_web_cfg
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import remote_gui_model as rm
from settings_fit_base import THEMES, PageFitTest, all_langs
from test_core_console_web_gui_r67 import FakeCfg
from test_popt_tool_options_z13 import _refused


class TestModel(unittest.TestCase):
    def setUp(self):
        self.cfg = getNew_web_cfg()
        self.form = rm.form_from_cfg(self.cfg)

    def test_field_off_by_default(self):
        self.assertIn('step_up', rm.KEYS)
        self.assertIs(self.form['step_up'], False)

    def test_switch_goes_into_the_gui_area(self):
        new, errors = rm.collect(self.cfg, dict(self.form, step_up=True))
        self.assertEqual(errors, [])
        self.assertIs(new[GUI_AREA]['step_up'], True)
        self.assertFalse(new[GUI_AREA]['enabled'])
        self.assertTrue(rm.has_changes(self.cfg, dict(self.form, step_up=True)))
        back, _ = rm.collect(new, dict(rm.form_from_cfg(new), step_up=False))
        self.assertIs(back[GUI_AREA]['step_up'], False)

    def test_untouched_adds_nothing(self):
        new, _errors = rm.collect(self.cfg, self.form)
        self.assertNotIn(GUI_AREA, new)

    def test_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for key in ('rgui_f_step_up', 'rgui_hint_step_up'):
            texts = [get_strTab(key, lang, warning=False) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertEqual(len(set(texts)), 11, key)          # translated, not the English text 9 times
        for lang in range(11):
            self.assertIn('10', get_strTab('rgui_hint_step_up', lang, warning=False))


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

    def test_checkbox_with_hint(self):
        from fnc.str_fnc import get_strTab
        box = self.tab._widgets['step_up']
        self.assertIsInstance(box, ttk.Checkbutton)
        self.assertFalse(self.tab._vars['step_up'].get())
        hint = get_strTab('rgui_short_step_up', self.tab._lang, warning=False)     # R70: a short line, the text
        full = get_strTab('rgui_hint_step_up', self.tab._lang, warning=False)      # in full as the tooltip
        self.assertIn(full, [t._text for t in self.tab._tooltips if t._widget is box])
        rows = (box.master, box.master.master)          # GUI-276: the box may sit in a row frame with a paired switch
        texts = [str(w.cget('text')) for m in rows for w in m.winfo_children() if isinstance(w, ttk.Label)]
        self.assertIn(hint, texts)

    def test_saved_with_set_web_cfg_only(self):
        self.tab._vars['step_up'].set(True)
        self.assertTrue(self.tab.has_changes())
        writes = []
        real = Main_CFG.set_web_cfg

        def spy(cfg_self, value):
            writes.append(value)
            return real(cfg_self, value)
        with patch.object(Main_CFG, 'set_web_cfg', spy), patch('web.service.apply_web'):
            self.assertTrue(self.tab.save_config())
        # the transaction may hand the same section on once more (cfg_mirror commit): only set_web_cfg, one value
        self.assertTrue(writes)
        self.assertTrue(all(w == writes[0] for w in writes))
        area = self.cfg.get_web_cfg()[GUI_AREA]
        self.assertIs(area['step_up'], True)
        self.assertFalse(area['enabled'])               # nothing switched on, no question asked
        self.assertFalse(self.tab.has_changes())


class TestFits(PageFitTest):
    def page(self):
        from gui.settings.guiRemoteGuiSettings import RemoteGuiSettings
        return RemoteGuiSettings

    def run_fit(self, wider):
        with patch('web.service.get_web_service', return_value=None):
            if wider:
                self.assertFitsWiderFonts(self.page(), langs=all_langs(), themes=THEMES)
            else:
                self.assertEqual(self.misfits(self.page(), langs=all_langs(), themes=THEMES), [])

    def test_fits_every_language(self):
        self.run_fit(False)

    def test_fits_wider_fonts(self):
        self.run_fit(True)


class TestConsole(unittest.TestCase):
    def setUp(self):
        watch = mock.Mock()
        watch.return_value.not_written.return_value = []
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        for p in (mock.patch.object(cw, 'FileWatch', watch), mock.patch.object(cw, 'check_writable', return_value=''),
                  mock.patch.object(cw, '_audit_fnc', return_value=spy)):
            p.start()
            self.addCleanup(p.stop)
        self.out = []

    def run_web(self, cfg, *args, **kw):
        return cw.run_web(cfg, *args, out=self.out.append, login_exists=lambda: True, in_use=lambda h, p: False,
                          **kw)

    def test_on_and_off(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', port=10093, step_up='on'), 0, self.out)
        self.assertIs(cfg.web[GUI_AREA]['step_up'], True)
        self.assertEqual(self.audit[-1][1].get('step_up'), 'on')
        self.assertIn(cw.STEP_UP_ON, self.out)
        self.assertEqual(self.run_web(cfg, 'gui', 'on', step_up='off'), 0, self.out)
        self.assertIs(cfg.web[GUI_AREA]['step_up'], False)
        self.assertEqual(self.audit[-1][1].get('step_up'), 'off')
        self.assertIn(cw.STEP_UP_OFF, self.out)

    def test_without_the_option_unchanged(self):
        cfg = FakeCfg()
        self.run_web(cfg, 'gui', 'on', port=10093, step_up='on')
        self.assertEqual(self.run_web(cfg, 'gui', 'on'), 0)
        self.assertIs(cfg.web[GUI_AREA]['step_up'], True)
        self.assertNotIn('step_up', self.audit[-1][1])

    def test_off_listener_not_set_up_still_stores_the_switch(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'off', step_up='on'), 0, self.out)
        self.assertIs(cfg.web[GUI_AREA]['step_up'], True)
        self.assertFalse(cfg.web[GUI_AREA]['enabled'])

    def test_only_for_gui(self):
        for area in ('sys', 'bbs'):
            cfg = FakeCfg()
            self.assertEqual(self.run_web(cfg, area, 'on', step_up='on'), 2)
            self.assertEqual(cfg.stored, [])
        self.assertIn('only with --web gui', self.out[-1])
        self.assertEqual(self.run_web(FakeCfg(), 'gui', 'on', step_up='maybe'), 2)

    def test_option_alone_refused(self):
        code, err = _refused(['--web-step-up', 'on'])
        self.assertEqual(code, 2)
        self.assertIn('--web-step-up only goes with --web', err)
        import PoPT
        self.assertEqual(PoPT.parse_args(['--web', 'gui', 'on', '--web-step-up', 'on']).web_step_up, 'on')


if __name__ == '__main__':
    unittest.main()
