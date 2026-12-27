import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings page "Remote GUI", R70 (KOORDINATION, S4 core_only, SKIZZE_FERN_ADMIN_TRANSPORT 2.2): the switch
web.gui.remote_system - programs, files and paths of this computer for a remote admin. Off by default, only at the
core's computer; a warning line under it, and a save that switches it on asks first with the warning (No: nothing
saved). Each change of a 2.2 switch on the page is audited as gui_switch (SKIZZE §3). The console
'--web gui on|off --web-remote-system on|off' prints the warning and audits remote_system=on|off. The help topic
fern_gui exists in all 11 languages. The page fits at 1280x720 and 1536x810 in every language, also +10 %.
Counter check: without the field, the question, the audit or the console option the tests of that part fail.
Example values only (MD<n>xxx, port 10093+n, RFC 5737).
"""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock
from unittest.mock import patch

import core.console_web as cw
from cfg.popt_config import Main_CFG
from cfg.web_cfg import GUI_AREA, getNew_web_cfg, normalize_web_area_cfg
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import remote_gui_model as rm
from settings_fit_base import THEMES, PageFitTest, all_langs
from test_core_console_web_gui_r67 import FakeCfg
from test_popt_tool_options_z13 import _refused

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
KEYS = ('rgui_f_remote_system', 'rgui_hint_remote_system', 'rgui_short_remote_system', 'rgui_short_step_up',
        'rgui_confirm_rs_title', 'rgui_confirm_remote_system')


class TestModel(unittest.TestCase):
    def setUp(self):
        self.cfg = getNew_web_cfg()
        self.form = rm.form_from_cfg(self.cfg)

    def test_default_off_and_only_a_bool(self):
        self.assertIn('remote_system', rm.KEYS)
        self.assertIs(self.form['remote_system'], False)
        self.assertIs(normalize_web_area_cfg(GUI_AREA, {})['remote_system'], False)
        self.assertIs(normalize_web_area_cfg(GUI_AREA, {'remote_system': 'yes'})['remote_system'], False)

    def test_switch_on_and_changes(self):
        new, errors = rm.collect(self.cfg, dict(self.form, remote_system=True))
        self.assertEqual(errors, [])
        self.assertIs(new[GUI_AREA]['remote_system'], True)
        self.assertTrue(rm.remote_system_on(self.cfg, new))
        self.assertFalse(rm.remote_system_on(new, new))
        self.assertEqual(rm.switch_changes(self.cfg, new), [('remote_system', 'off', 'on')])
        back, _ = rm.collect(new, dict(rm.form_from_cfg(new), remote_system=False, step_up=True))
        self.assertFalse(rm.remote_system_on(new, back))
        self.assertEqual(rm.switch_changes(new, back), [('step_up', 'off', 'on'), ('remote_system', 'on', 'off')])

    def test_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for key in KEYS:
            texts = [get_strTab(key, lang, warning=False) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertEqual(len(set(texts)), 11, key)
        self.assertIn('Passwort-Hashes', get_strTab('rgui_confirm_remote_system', 0, warning=False))
        self.assertIn('password hashes', get_strTab('rgui_confirm_remote_system', 1, warning=False))


class TestHelpTopic(unittest.TestCase):
    def test_every_language(self):
        from cli.cli_help.help_store import lint_help
        for lang in LANGS:
            with self.subTest(lang=lang):
                with open(os.path.join(ROOT, 'data', 'help', lang, 'topics', 'fern_gui.txt'), encoding='utf-8') as f:
                    text = f.read()
                self.assertEqual(lint_help(text), [])
                self.assertIn('@short ', text)
                for word in ('--web-remote-system', '--web-step-up', '--remote ', '10083', '30', '***'):
                    self.assertIn(word, text)


class Page(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.cfg = Main_CFG()
        self.sec = mock.Mock()
        self._patches = [patch('gui.settings.guiRemoteGuiSettings.POPT_CFG', self.cfg),
                         patch('gui.settings.settings_base.POPT_CFG', self.cfg),
                         patch('web.service.get_web_service', return_value=None),
                         patch('web.service.apply_web'),
                         patch('core.security.get_security', return_value=self.sec)]
        for p in self._patches:
            p.start()
        from gui.settings.guiRemoteGuiSettings import RemoteGuiSettings
        self.tab = RemoteGuiSettings(ttk.Notebook(self.root))

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self.root.destroy()
        super().tearDown()

    def area(self):
        return self.cfg.get_web_cfg().get(GUI_AREA, {})

    def switches(self):
        return [c.kwargs for c in self.sec.audit.call_args_list if c.args[:2] == ('gui', 'gui_switch')]


class TestPage(Page):
    def test_checkbox_with_warning_line(self):
        from fnc.str_fnc import get_strTab
        box = self.tab._widgets['remote_system']
        self.assertIsInstance(box, ttk.Checkbutton)
        self.assertFalse(self.tab._vars['remote_system'].get())
        hint = get_strTab('rgui_short_remote_system', self.tab._lang, warning=False)     # R70: a short line, the text
        full = get_strTab('rgui_hint_remote_system', self.tab._lang, warning=False)      # in full as the tooltip
        self.assertIn(full, [t._text for t in self.tab._tooltips if t._widget is box])
        rows = box.master.master     # N201: the box sits in a row frame (with 'secrets without TLS'), the hint under it
        texts = [str(w.cget('text')) for w in rows.winfo_children() if isinstance(w, ttk.Label)]
        self.assertIn(hint, texts)

    def test_switch_on_asks_no_saves_nothing(self):
        self.tab._vars['remote_system'].set(True)
        with patch('gui.settings.guiRemoteGuiSettings.messagebox.askyesno', return_value=False) as ask:
            self.assertFalse(self.tab.save_config())
        self.assertEqual(ask.call_count, 1)
        self.assertIn('PoPT', ask.call_args.args[1])
        self.assertIsNot(self.area().get('remote_system'), True)
        self.assertEqual(self.switches(), [])

    def test_switch_on_yes_saves_and_audits(self):
        self.tab._vars['remote_system'].set(True)
        with patch('gui.settings.guiRemoteGuiSettings.messagebox.askyesno', return_value=True) as ask:
            self.assertTrue(self.tab.save_config())
        self.assertEqual(ask.call_count, 1)             # the listener stays off: no second question
        self.assertIs(self.area()['remote_system'], True)
        self.assertEqual(self.switches(), [{'switch': 'remote_system', 'old': 'off', 'new': 'on', 'by': 'local'}])
        self.tab._vars['remote_system'].set(False)      # off: no question
        with patch('gui.settings.guiRemoteGuiSettings.messagebox.askyesno') as ask:
            self.assertTrue(self.tab.save_config())
        ask.assert_not_called()
        self.assertIs(self.area()['remote_system'], False)
        self.assertEqual(self.switches()[-1]['new'], 'off')

    def test_step_up_audited_too(self):
        self.tab._vars['step_up'].set(True)
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.switches(), [{'switch': 'step_up', 'old': 'off', 'new': 'on', 'by': 'local'}])

    def test_remote_window_audits_nothing_here(self):
        """ SECURITY>WEB-48 KANN: in a --remote window (no core of its own) no local Security line by='local' """
        self.tab._vars['step_up'].set(True)
        with patch('gui.settings.remote_fields.remote', return_value=True):
            self.assertTrue(self.tab.save_config())
        self.assertEqual(self.switches(), [])

    def test_audit_failure_keeps_the_save(self):
        self.sec.audit.side_effect = RuntimeError('audit broken')
        self.tab._vars['step_up'].set(True)
        self.assertTrue(self.tab.save_config())
        self.assertIs(self.area()['step_up'], True)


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

    def test_on_warns_and_audits(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', port=10093, remote_system='on'), 0, self.out)
        self.assertIs(cfg.web[GUI_AREA]['remote_system'], True)
        self.assertEqual(self.audit[-1][1].get('remote_system'), 'on')
        self.assertIn(cw.REMOTE_SYSTEM_ON, self.out)
        self.assertIn('password hashes', cw.REMOTE_SYSTEM_ON)
        self.assertEqual(self.run_web(cfg, 'gui', 'on', remote_system='off'), 0, self.out)
        self.assertIs(cfg.web[GUI_AREA]['remote_system'], False)
        self.assertEqual(self.audit[-1][1].get('remote_system'), 'off')
        self.assertIn(cw.REMOTE_SYSTEM_OFF, self.out)

    def test_with_step_up_both(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'off', step_up='on', remote_system='off'), 0, self.out)
        self.assertEqual((cfg.web[GUI_AREA]['step_up'], cfg.web[GUI_AREA]['remote_system']), (True, False))
        self.assertEqual((self.audit[-1][1]['step_up'], self.audit[-1][1]['remote_system']), ('on', 'off'))

    def test_without_the_option_unchanged(self):
        cfg = FakeCfg()
        self.run_web(cfg, 'gui', 'on', port=10093, remote_system='on')
        self.assertEqual(self.run_web(cfg, 'gui', 'on'), 0)
        self.assertIs(cfg.web[GUI_AREA]['remote_system'], True)
        self.assertNotIn('remote_system', self.audit[-1][1])

    def test_only_for_gui(self):
        for area in ('sys', 'bbs'):
            cfg = FakeCfg()
            self.assertEqual(self.run_web(cfg, area, 'on', remote_system='on'), 2)
            self.assertEqual(cfg.stored, [])
        self.assertIn('--web-remote-system: only with --web gui', self.out[-1])
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', remote_system='maybe'), 2)
        self.assertEqual(cfg.stored, [])

    def test_option_alone_refused(self):
        code, err = _refused(['--web-remote-system', 'on'])
        self.assertEqual(code, 2)
        self.assertIn('--web-remote-system only goes with --web', err)
        import PoPT
        self.assertEqual(PoPT.parse_args(['--web', 'gui', 'on', '--web-remote-system', 'on']).web_remote_system, 'on')


if __name__ == '__main__':
    unittest.main()
