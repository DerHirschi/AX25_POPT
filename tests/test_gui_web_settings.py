import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings tab "Web" (PRIO 21, B-0155): model gui/settings/web_model.py and tab guiWebSettings.py."""
import os
import unittest
from unittest.mock import patch

from cfg.popt_config import Main_CFG
from cfg.web_cfg import AREAS, getNew_web_cfg
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import web_model as wm

DE, EN = 0, 1


class TestFields(unittest.TestCase):
    def test_every_schema_field_of_both_areas(self):
        for area in AREAS:
            keys = [f['key'] for f in wm.fields(area)]
            self.assertIn('allow_plain', keys)
            self.assertEqual(len(keys), len(set(keys)))
            self.assertTrue(all(not f['remote'] for f in wm.fields(area)))
        self.assertEqual(wm.area_title('sys', DE), 'System-Web')
        self.assertEqual(wm.area_title('sys', 7), 'System web')

    def test_form_round_trip_is_unchanged(self):
        cfg = getNew_web_cfg()
        form = wm.form_from_cfg(cfg)
        self.assertEqual(form['bbs']['port'], '10081')
        self.assertEqual(form['sys']['head_timeout'], '10')
        self.assertIs(form['sys']['allow_plain'], False)
        new, errors = wm.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual(new, cfg)
        self.assertFalse(wm.has_changes(cfg, form))

    def test_unknown_keys_are_kept(self):
        cfg = getNew_web_cfg()
        cfg['future'] = {'x': 1}
        cfg['bbs']['newer_key'] = 5
        new, _errors = wm.collect(cfg, wm.form_from_cfg(cfg))
        self.assertEqual(new['future'], {'x': 1})
        self.assertEqual(new['bbs']['newer_key'], 5)


class TestCollect(unittest.TestCase):
    def setUp(self):
        self.cfg = getNew_web_cfg()
        self.form = wm.form_from_cfg(self.cfg)

    def keys(self, errors):
        return [(path, key) for path, key, _args in errors]

    def test_values_are_taken(self):
        f = self.form['bbs']
        f.update(enabled=True, host='0.0.0.0', port='10093', keepalive='2,5', allowed_hosts='Box.Example.test, a:8080',
                 allow_plain=True)
        new, errors = wm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertEqual((new['bbs']['port'], new['bbs']['keepalive']), (10093, 2.5))
        self.assertEqual(new['bbs']['allowed_hosts'], ['box.example.test', 'a:8080'])
        self.assertTrue(new['bbs']['allow_plain'])
        self.assertFalse(new['sys']['allow_plain'])
        self.assertTrue(wm.has_changes(self.cfg, self.form))

    def test_errors_keep_the_old_value(self):
        self.form['sys'].update(port='70000', max_conn='x', host='bad host', allowed_hosts='ok, b@d')
        new, errors = wm.collect(self.cfg, self.form, DE)
        self.assertEqual(sorted(self.keys(errors)), sorted([
            ('web.sys.port', 'web_err_range'), ('web.sys.max_conn', 'web_err_number'),
            ('web.sys.host', 'web_err_host'), ('web.sys.allowed_hosts', 'web_err_hosts')]))
        self.assertEqual(new['sys']['port'], 10082)
        rng = [args for path, _k, args in errors if path == 'web.sys.port'][0]
        self.assertEqual(rng, ('System-Web: Port', '1', '65535'))
        self.assertTrue(wm.has_changes(self.cfg, self.form))

    def test_tls_needs_both_files(self):
        self.form['bbs']['tls_cert'] = '/x/cert.pem'
        _new, errors = wm.collect(self.cfg, self.form)
        self.assertEqual(self.keys(errors), [('web.bbs.tls_key', 'web_err_tls_pair')])


class TestPlain(unittest.TestCase):
    def test_confirm_only_when_system_web_is_switched_on(self):
        self.assertTrue(wm.needs_confirm('sys', False, True))
        self.assertFalse(wm.needs_confirm('sys', True, True))
        self.assertFalse(wm.needs_confirm('sys', False, False))
        self.assertFalse(wm.needs_confirm('bbs', False, True))

    def test_lasting_warning_red_for_system_web(self):
        self.assertIsNone(wm.plain_warning('sys', {'allow_plain': False}, DE))
        tag, text = wm.plain_warning('sys', {'allow_plain': True}, DE)
        self.assertEqual(tag, 'down')
        self.assertTrue(text.startswith('WARNUNG'))
        self.assertEqual(wm.plain_warning('bbs', {'allow_plain': True}, EN)[0], 'wait')

    def test_start_hint(self):
        base = dict(enabled=True, host='127.0.0.1', tls_cert='', tls_key='', allow_plain=False)
        self.assertIsNone(wm.start_hint(dict(base, enabled=False)))
        self.assertEqual(wm.start_hint(base), ('up', 'web_hint_local'))
        self.assertEqual(wm.start_hint(dict(base, host='localhost')), ('up', 'web_hint_local'))
        self.assertEqual(wm.start_hint(dict(base, host='::1')), ('up', 'web_hint_local'))
        self.assertEqual(wm.start_hint(dict(base, host='0.0.0.0')), ('down', 'web_hint_needs_tls'))
        self.assertEqual(wm.start_hint(dict(base, host='0.0.0.0', allow_plain=True)), ('wait', 'web_hint_plain'))
        self.assertEqual(wm.start_hint(dict(base, host='0.0.0.0', tls_cert='c', tls_key='k')), ('up', 'web_hint_tls'))

    def test_hosts(self):
        self.assertEqual(wm.parse_hosts('a.test b.test:443,a.test'), (['a.test', 'b.test:443'], []))
        self.assertEqual(wm.parse_hosts('x:99999 -bad'), ([], ['x:99999', '-bad']))
        self.assertTrue(wm.valid_host('::'))
        self.assertFalse(wm.valid_host(''))


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestTab(TmpDataDirMixin, unittest.TestCase):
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
        self._patches = [patch('gui.settings.guiWebSettings.POPT_CFG', self.cfg),
                         patch('gui.settings.settings_base.POPT_CFG', self.cfg)]
        for p in self._patches:
            p.start()
        from gui.settings.guiWebSettings import WebSettings
        notebook = ttk.Notebook(self.root)
        self.tab = WebSettings(notebook, None)
        notebook.add(self.tab, text='Web')
        notebook.pack()
        self.root.update()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def test_no_changes_and_nothing_saved(self):
        self.assertFalse(self.tab.has_changes())
        self.assertFalse(self.tab.save_config())

    def test_system_web_plain_asks_and_no_reverts(self):
        var = self.tab._vars['sys']['allow_plain']
        var.set(True)
        with patch('gui.settings.guiWebSettings.messagebox.askyesno', return_value=False) as ask:
            self.tab._on_bool('sys', 'allow_plain')
        ask.assert_called_once()
        self.assertFalse(var.get())
        self.assertEqual(self.tab._plain_labels['sys'].cget('text'), '')
        self.assertFalse(self.tab._plain_labels['sys'].winfo_ismapped())

    def test_system_web_plain_yes_saves_and_warns(self):
        var = self.tab._vars['sys']['allow_plain']
        var.set(True)
        with patch('gui.settings.guiWebSettings.messagebox.askyesno', return_value=True):
            self.tab._on_bool('sys', 'allow_plain')
        self.assertIn('✕', self.tab._plain_labels['sys'].cget('text'))
        self.assertTrue(self.tab.has_changes())
        self.assertTrue(self.tab.save_config())
        self.assertTrue(self.cfg.get_web_cfg()['sys']['allow_plain'])
        self.assertFalse(self.cfg.get_web_cfg()['bbs']['allow_plain'])
        self.assertFalse(self.tab.has_changes())

    def test_bbs_plain_needs_no_confirmation(self):
        self.tab._vars['bbs']['allow_plain'].set(True)
        with patch('gui.settings.guiWebSettings.messagebox.askyesno') as ask:
            self.tab._on_bool('bbs', 'allow_plain')
        ask.assert_not_called()
        self.assertTrue(self.tab._vars['bbs']['allow_plain'].get())

    def test_bad_input_shows_errors_and_saves_nothing(self):
        self.tab._vars['bbs']['port'].set('abc')
        self.assertFalse(self.tab.save_config())
        self.assertTrue(self.tab.errors)
        self.assertTrue(self.tab._error_label.cget('text'))
        self.assertEqual(self.cfg.get_web_cfg()['bbs']['port'], 10081)

    def test_start_hint_follows_the_input(self):
        self.tab._vars['bbs']['enabled'].set(True)
        self.tab._on_bool('bbs', 'enabled')
        self.tab._vars['bbs']['host'].set('0.0.0.0')
        self.assertIn('TLS', self.tab._start_labels['bbs'].cget('text'))
        self.assertIn('✕', self.tab._start_labels['bbs'].cget('text'))


if __name__ == '__main__':
    unittest.main()
