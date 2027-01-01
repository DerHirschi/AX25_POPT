import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings tab "Web" (PRIO 21, B-0155): model gui/settings/web_model.py and tab guiWebSettings.py."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import patch

from cfg.popt_config import Main_CFG
from cfg.web_cfg import AREAS, getNew_web_cfg
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import web_model as wm
from tests.display_ok import display_ok

DE, EN = 0, 1


def read_source(rel: str) -> str:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', rel), encoding='utf-8') as file:
        return file.read()


class TestFields(unittest.TestCase):
    def test_every_schema_field_of_both_areas(self):
        for area in AREAS:
            keys = [f['key'] for f in wm.fields(area)]
            self.assertIn('allow_plain', keys)
            self.assertEqual(len(keys), len(set(keys)))
            self.assertTrue(all(not f['remote'] for f in wm.fields(area)))
        self.assertEqual(wm.area_title('sys', DE), 'System-Web')
        self.assertEqual(wm.area_title('sys', 1), 'System web')
        self.assertEqual(wm.area_title('sys', 7), 'Web di sistema')    # R79 B7: cfg/string_tab_web_schema_tr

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


class TestChoice(unittest.TestCase):
    def test_parse_and_confirm(self):
        field = [f for f in wm.fields('bbs') if f['key'] == 'map_tiles'][0]
        self.assertEqual([v for v, _n in wm.choice_names(field, DE)],
                         ['off', 'cache', 'fetch', 'folder', 'mbtiles'])
        cfg = getNew_web_cfg()
        form = wm.form_from_cfg(cfg)
        for given, want in (('cache', 'cache'), ('fetch', 'fetch'), ('bogus', 'off'), ('', 'off')):
            form['bbs']['map_tiles'] = given
            new, errors = wm.collect(cfg, form)
            self.assertEqual((new['bbs']['map_tiles'], errors), (want, []), given)
        self.assertTrue(wm.needs_choice_confirm('map_tiles', 'off', 'fetch'))
        self.assertTrue(wm.needs_choice_confirm('map_tiles', 'cache', 'fetch'))
        self.assertFalse(wm.needs_choice_confirm('map_tiles', 'fetch', 'fetch'))
        self.assertFalse(wm.needs_choice_confirm('map_tiles', 'off', 'cache'))


class TestMapSourceHint(unittest.TestCase):
    """ PRIO 66 O2: text under web.bbs.map_tiles, Tk-free; the state comes from core.map.tile_source. """
    def hint(self, mode, info, lang=DE):
        return wm.map_source_hint(mode, lang, info_fn=lambda _m: info)

    def test_online_modes_no_hint(self):
        for mode in ('off', 'cache', 'fetch', 'bogus'):
            self.assertIsNone(self.hint(mode, {'exists': True, 'usable': True}), mode)

    def test_states(self):
        self.assertEqual(self.hint('mbtiles', {'exists': True, 'usable': True, 'zoom': (2, 14)}),
                         ('up', 'Datei data/map_tiles_web.mbtiles gefunden, Zoom 2-14.'))
        self.assertEqual(self.hint('mbtiles', {'exists': True, 'usable': True, 'zoom': None}, EN),
                         ('up', 'file data/map_tiles_web.mbtiles found.'))
        self.assertEqual(self.hint('mbtiles', {'exists': True, 'usable': False})[0], 'down')
        self.assertEqual(self.hint('folder', {'exists': True, 'usable': False})[0], 'down')
        self.assertEqual(self.hint('folder', {'exists': False})[0], 'wait')
        self.assertEqual(self.hint('folder', None)[0], 'wait')

    def test_info_throws_is_a_hint_only(self):
        def broken(_mode):
            raise OSError('x')
        self.assertEqual(wm.map_source_hint('mbtiles', EN, info_fn=broken)[0], 'wait')


class TestPlain(unittest.TestCase):
    def test_confirm_only_when_system_web_is_switched_on(self):
        self.assertTrue(wm.needs_confirm('sys', False, True))
        self.assertFalse(wm.needs_confirm('sys', True, True))
        self.assertFalse(wm.needs_confirm('sys', False, False))
        self.assertFalse(wm.needs_confirm('bbs', False, True))

    def test_lasting_warning_red_for_system_web(self):
        self.assertIsNone(wm.plain_warning('sys', {'allow_plain': False}, DE))
        self.assertIsNone(wm.plain_warning('sys', {'allow_plain': True}, DE))      # W3-2: no effect for sys
        tag, text = wm.plain_warning('sys', {'net': 'home', 'host': '0.0.0.0'}, DE)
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


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestRunState(unittest.TestCase):
    """ KOORDINATION>WEB-7: what the server really does, sys greyed out, plain warning on save. """
    def test_run_state(self):
        self.assertEqual(wm.run_state({'running': True, 'address': ['127.0.0.1', 10081]}, True),
                         ('up', 'web_run_on', '127.0.0.1:10081'))
        self.assertEqual(wm.run_state({'running': True, 'address': ['::1', 10081]}, True)[2], '[::1]:10081')
        self.assertEqual(wm.run_state({'running': False, 'problem': 'bind: in use'}, True),
                         ('down', 'web_run_problem', 'bind: in use'))
        self.assertIsNone(wm.run_state({'running': False, 'problem': 'off'}, False))
        self.assertEqual(wm.run_state(None, True), ('wait', 'web_run_noservice', ''))
        self.assertIsNone(wm.run_state(None, False))

    def test_sys_available_stage_a(self):
        self.assertTrue(wm.sys_available())         # SYS-Web stage A (read only) is built

    def test_plain_on_net(self):
        cfg = getNew_web_cfg()
        self.assertEqual(wm.plain_on_net(cfg), [])
        cfg['bbs'].update(enabled=True, host='0.0.0.0', allow_plain=True)
        self.assertEqual(wm.plain_on_net(cfg), ['bbs'])
        cfg['bbs'].update(tls_cert='/x/c.pem', tls_key='/x/k.pem')
        self.assertEqual(wm.plain_on_net(cfg), [])                    # TLS: not plain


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
                         patch('gui.settings.settings_base.POPT_CFG', self.cfg),
                         # the accounts tab lists at once: never the user DB of the test machine
                         patch('web.sysop_accounts.overview',
                               return_value={'accounts': [], 'open': [], 'running': False})]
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
        # TESTWACHE (R59): the CFG-Writer writes data/popt_cfg.popt relative to the cwd when it runs - a save still
        # in it after the chdir of the next test would land in that test's data/ (its Main_CFG would load this
        # config: save_config() False). Nothing of this test is written any more.
        self.cfg.discard_saves(timeout=5)
        super().tearDown()

    # ------------------------------------------------------------------ accounts (gap audit A3/A4)
    def wait_worker(self, worker):
        self.assertIsNotNone(worker)
        worker.join(5)
        for _ in range(20):
            self.root.update()
            self.root.after(20)

    def accounts_view(self):
        return {'running': False,
                'accounts': [{'call': 'MD2XYZ', 'state': 'limited', 'pw_set': '2026-12-01', 'blocked': False},
                             {'call': 'MD3BAD', 'state': 'full', 'pw_set': '', 'blocked': True}],
                'open': [{'call': 'MD1ABC', 'minutes': 12, 'ip': '192.0.2.10'}]}

    def select(self, call, kind='account'):
        tab = self.tab
        item = next(i for i, row in tab._acc_rows.items() if row == (kind, call))
        tab._acc_tree.selection_set(item)
        self.root.update()

    def test_accounts_listed_and_changed(self):
        from web import sysop_accounts as mod
        tab = self.tab
        with patch.object(mod, 'overview', return_value=self.accounts_view()), \
                patch.object(mod, 'set_state', return_value=True) as set_state, \
                patch.object(mod, 'reset', return_value=True) as reset, \
                patch.object(mod, 'cancel_open', return_value=True) as cancel:
            self.wait_worker(tab._acc_refresh())
            rows = [tab._acc_tree.item(i, 'values') for i in tab._acc_tree.get_children()]
            self.assertEqual([r[0] for r in rows], ['MD2XYZ', 'MD3BAD', 'MD1ABC'])
            self.assertIn(tab._get('web_acc_blocked'), rows[1][1])
            self.assertIn('192.0.2.10', rows[2][1])
            self.assertEqual(tab._acc_info.cget('text'), tab._get('web_acc_stopped'))
            self.assertIn('disabled', tab._acc_buttons['full'].state())            # nothing chosen yet
            self.select('MD2XYZ')
            self.assertNotIn('disabled', tab._acc_buttons['full'].state())
            self.assertIn('disabled', tab._acc_buttons['cancel'].state())
            self.wait_worker(tab._acc_set_state('full'))
            set_state.assert_called_once_with('MD2XYZ', 'full')
            self.assertIn('MD2XYZ', tab._acc_status.cget('text'))
            self.select('MD2XYZ')
            self.wait_worker(tab._acc_reset(ask=False))
            reset.assert_called_once_with('MD2XYZ')
            self.select('MD1ABC', 'open')
            self.assertIsNone(tab._acc_set_state('off'))                             # open code: no account
            self.wait_worker(tab._acc_cancel_open())
            cancel.assert_called_once_with('MD1ABC')

    def test_account_created_only_with_matching_passwords(self):
        from web import sysop_accounts as mod
        tab = self.tab
        with patch.object(mod, 'overview', return_value=self.accounts_view()), \
                patch.object(mod, 'create', return_value='') as create:
            self.assertIsNone(tab._acc_create('md5new', 'korrekt-pferd-42', 'korrekt-pferd-43', 'full'))
            create.assert_not_called()
            self.assertEqual(tab._acc_status.cget('text').split(' ', 1)[1], tab._get('web_acc_mismatch'))
            self.wait_worker(tab._acc_create(' md5new ', 'korrekt-pferd-42', 'korrekt-pferd-42', 'limited'))
            create.assert_called_once_with('MD5NEW', 'korrekt-pferd-42', 'limited')
        with patch.object(mod, 'overview', return_value=self.accounts_view()), \
                patch.object(mod, 'create', return_value='web_pw_call'):
            self.wait_worker(tab._acc_create('MD5NEW', 'xx-md5new-xx', 'xx-md5new-xx', 'full'))
            self.assertIn(tab._get('web_acc_e_pw'), tab._acc_status.cget('text'))
            self.assertNotIn('xx-md5new-xx', tab._acc_status.cget('text'))             # never the password

    def test_account_dialog_once_stays_open_on_mismatch(self):
        """ GUI>WEB-8 NITs: one dialog at a time (the open one comes to the front); different passwords keep it
        open with a note and empty both fields; a failing worker leaves a WARNING without its arguments """
        from web import sysop_accounts as mod
        tab = self.tab
        tab._acc_dialog()
        win = tab._acc_win
        tab._acc_dialog()
        self.assertIs(tab._acc_win, win)
        self.assertEqual(len([w for w in tab.winfo_children() if isinstance(w, tk.Toplevel)]), 1)

        def walk(w):
            for c in w.winfo_children():
                yield c
                yield from walk(c)
        entries = [w for w in walk(win) if isinstance(w, ttk.Entry) and not isinstance(w, ttk.Combobox)]
        ok = [w for w in walk(win) if isinstance(w, ttk.Button)][0]
        entries[0].insert(0, 'MD5NEW')
        entries[1].insert(0, 'korrekt-pferd-42')
        entries[2].insert(0, 'korrekt-pferd-43')
        with patch.object(mod, 'create', return_value='') as create:
            ok.invoke()
            create.assert_not_called()
        self.assertTrue(win.winfo_exists())
        self.assertEqual((entries[1].get(), entries[2].get()), ('', ''))
        self.assertTrue(any(tab._get('web_acc_mismatch') in str(w.cget('text'))
                            for w in walk(win) if isinstance(w, ttk.Label)))
        win.destroy()
        with patch.object(mod, 'create', side_effect=OSError('korrekt-pferd-42')), \
                self.assertLogs('PoPT', level='WARNING') as logs:
            self.wait_worker(tab._acc_create('MD5NEW', 'korrekt-pferd-42', 'korrekt-pferd-42', 'full'))
        self.assertIn('OSError', logs.output[0])
        self.assertNotIn('korrekt-pferd-42', '\n'.join(logs.output))

    def test_no_changes_and_nothing_saved(self):
        self.assertFalse(self.tab.has_changes())
        self.assertFalse(self.tab.save_config())

    def net_field(self):
        return next(f for f in wm.fields('sys') if f['key'] == 'net')

    def choose_net(self, value, answer):
        field = self.net_field()
        names = dict(wm.choice_names(field, self.tab._lang))
        shown = tk.StringVar(self.tab, value=names[value])
        with patch('gui.settings.guiWebSettings.messagebox.askyesno', return_value=answer) as ask:
            self.tab._on_choice('sys', field, self.tab._vars['sys']['net'], shown)
        return ask

    def test_system_web_net_asks_and_no_reverts(self):
        # PRIO 100 W3-2: System-Web has no allow_plain row any more - web.sys.net decides, widening asks
        self.assertNotIn('allow_plain', self.tab._widgets['sys'])      # the value is kept, no row
        self.tab._vars['sys']['host'].set('0.0.0.0')
        ask = self.choose_net('home', False)
        ask.assert_called_once()
        self.assertEqual(self.tab._vars['sys']['net'].get(), 'off')
        self.assertEqual(self.tab._plain_labels['sys'].cget('text'), '')
        self.assertFalse(self.tab._widgets['sys']['allowed_hosts'].instate(['!disabled']))

    def test_system_web_net_yes_saves_and_warns(self):
        self.tab._vars['sys']['host'].set('0.0.0.0')
        self.choose_net('public', True)
        self.assertEqual(self.tab._vars['sys']['net'].get(), 'public')
        self.assertIn('✕', self.tab._plain_labels['sys'].cget('text'))
        from fnc.str_fnc import get_strTab
        if wm.sys_available():                                  # else the start line names the missing W4
            self.tab._vars['sys']['enabled'].set(True)
            self.tab._update_hints('sys')
            self.assertIn(get_strTab('web_sys_net_public', self.tab._lang),
                          self.tab._start_labels['sys'].cget('text'))
        self.assertTrue(self.tab._widgets['sys']['allowed_hosts'].instate(['!disabled']))
        ask = self.choose_net('home', True)                     # narrower: no question
        self.assertFalse(ask.called)
        self.assertTrue(self.tab.has_changes())
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg.get_web_cfg()['sys']['net'], 'home')
        self.assertFalse(self.cfg.get_web_cfg()['sys']['allow_plain'])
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

    def _pick(self, name_part):
        box = self.tab._widgets['bbs']['map_tiles']
        name = [n for n in box.cget('values') if name_part in n][0]
        box.set(name)
        box.event_generate('<<ComboboxSelected>>')
        self.root.update()
        return box

    def test_map_tiles_choice_default_off(self):
        box = self.tab._widgets['bbs']['map_tiles']
        self.assertEqual(str(box.cget('state')), 'readonly')
        self.assertEqual(self.tab._vars['bbs']['map_tiles'].get(), 'off')
        with patch('gui.settings.guiWebSettings.messagebox.askyesno') as ask:
            self._pick('gespeichert' if self.tab._lang == 0 else 'Stored')
        ask.assert_not_called()                                    # no request to any other host: no question
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg.get_web_cfg()['bbs']['map_tiles'], 'cache')

    def test_map_tiles_fetch_asks_no_reverts(self):
        with patch('gui.settings.guiWebSettings.messagebox.askyesno', return_value=False) as ask:
            box = self._pick('nachladen' if self.tab._lang == 0 else 'Fetch')
        ask.assert_called_once()
        self.assertIn('OpenStreetMap', ask.call_args[0][1])
        self.assertEqual(self.tab._vars['bbs']['map_tiles'].get(), 'off')
        self.assertNotIn('achladen', box.get())
        self.assertNotIn('Fetch', box.get())
        self.assertFalse(self.tab.has_changes())

    def test_map_tiles_fetch_yes_saved(self):
        with patch('gui.settings.guiWebSettings.messagebox.askyesno', return_value=True):
            self._pick('nachladen' if self.tab._lang == 0 else 'Fetch')
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg.get_web_cfg()['bbs']['map_tiles'], 'fetch')

    def test_map_source_hint_for_offline_modes(self):
        """ PRIO 66 O2: under the choice, whether the offline source is there and its zoom levels. """
        from gui.settings.port_settings.common import state_text
        label = self.tab._map_label
        self.assertEqual(label.grid_info(), {})                    # 'off': no hint
        infos = {'mbtiles': {'exists': True, 'usable': True, 'zoom': [3, 11]}, 'folder': {'exists': False}}
        asked = []

        def query_then(win, name, done, **args):                  # the core's map.tile_source (CONFIG-95 F5)
            asked.append((name, args))
            done(True, '', infos[args['mode']])
            return -1
        with patch('gui.settings.guiWebSettings.core_link.query_then', query_then), \
                patch('gui.settings.guiWebSettings.messagebox.askyesno') as ask:
            self._pick('MBTiles')
            self.assertIn('3-11', label.cget('text'))
            self.assertEqual(label.cget('text'), state_text('up', wm.map_source_hint('mbtiles', self.tab._lang, info_fn=infos.get)[1]))
            self.assertNotEqual(label.grid_info(), {})
            self.tab._vars['bbs']['max_conn'].set('20')            # other input: not asked again
            self.assertEqual(asked, [('map.tile_source', {'mode': 'mbtiles'})])
            self._pick('Ordner' if self.tab._lang == 0 else 'folder')
            self.assertEqual(label.cget('text'), state_text('wait', wm.map_source_hint('folder', self.tab._lang, info_fn=infos.get)[1]))
            self._pick('gespeichert' if self.tab._lang == 0 else 'Stored')
        ask.assert_not_called()                                    # offline sources ask nothing
        self.assertEqual(label.grid_info(), {})
        self.assertEqual(label.cget('text'), '')
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg.get_web_cfg()['bbs']['map_tiles'], 'cache')


    def test_map_source_hint_without_core(self):
        """ CONFIG-95 F5: without the core the label says the source is not checked; a late answer for an old
        choice changes nothing """
        from gui.settings.port_settings.common import state_text
        label = self.tab._map_label
        with patch('gui.settings.guiWebSettings.core_link.query_then', return_value=0):
            self._pick('MBTiles')
        self.assertEqual(label.cget('text'), state_text('wait', wm.map_source_unchecked('mbtiles', self.tab._lang)[1]))
        self.assertNotIn('3-11', label.cget('text'))
        self.tab._map_answer('folder', True, {'exists': True, 'usable': True, 'zoom': [3, 11]})
        self.assertNotIn('3-11', label.cget('text'))              # not the shown choice: ignored
        self.tab._map_answer('mbtiles', True, {'exists': True, 'usable': True, 'zoom': [3, 11]})
        self.assertIn('3-11', label.cget('text'))                 # counter-check
    def test_sys_switch_usable_stage_a(self):
        widget = self.tab._widgets['sys']['enabled']
        self.assertFalse(widget.instate(['disabled']))                 # SYS-Web stage A is built
        self.assertNotIn('W4', self.tab._start_labels['sys'].cget('text'))

    def test_sys_stage_a_fields_greyed_out_and_login_hint(self):
        """ gap audit A29/A27: TLS, proxy, allowed hosts do nothing in stage A (loopback only); the page says
        where the login is set up and that every role sees the same. BBS web fields stay usable. """
        tab = self.tab
        for key in wm.SYS_STAGE_A_FIXED:
            self.assertTrue(tab._widgets['sys'][key].instate(['disabled']), key)
            self.assertFalse(tab._widgets['bbs'][key].instate(['disabled']), key)
        # PRIO 100 W3-1: TLS is free for System-Web (this computer only), proxy and allowed hosts stay greyed out
        self.assertEqual(wm.SYS_STAGE_A_FIXED, ('behind_proxy', 'allowed_hosts'))
        for key in ('tls_cert', 'tls_key'):
            self.assertFalse(tab._widgets['sys'][key].instate(['disabled']), key)
        self.assertFalse(tab._browse_buttons[('sys', 'tls_cert')].instate(['disabled']))
        self.assertFalse(tab._browse_buttons[('bbs', 'tls_cert')].instate(['disabled']))
        self.assertFalse(tab._widgets['sys']['enabled'].instate(['disabled']))
        note = tab._sys_note.cget('text')
        self.assertIn(tab._get('remote_rights'), note)                  # the tab the user DB window shows
        self.assertNotIn('{}', note)
        self.assertIn(tab._sys_login_hint(), note)
        self.assertEqual(tab._sys_stage_info.info_text, tab._get('web_sys_stage_a'))   # behind an ⓘ (GUI-2>WEB-2)

    def test_sys_takes_the_remote_gui_files(self):
        """ PRIO 100 W3-1 (sketch §12.4): one button copies the remote GUI's certificate and key; none set: a note,
        the fields stay """
        from unittest import mock
        tab = self.tab
        self.assertEqual(str(tab._tls_from_gui_button.cget('text')), tab._get('web_sys_tls_gui_short'))
        self.assertIs(tab._tls_from_gui_button.master, tab._widgets['sys']['tls_cert'].master)     # its row
        with mock.patch.object(wm, 'gui_tls_files', return_value=('/x/gui.pem', '/x/gui.key')):
            tab._tls_from_gui_button.invoke()
        self.assertEqual((tab._vars['sys']['tls_cert'].get(), tab._vars['sys']['tls_key'].get()),
                         ('/x/gui.pem', '/x/gui.key'))
        with mock.patch.object(wm, 'gui_tls_files', return_value=('', '')), \
                mock.patch('gui.settings.guiWebSettings.messagebox.showinfo') as info:
            tab._vars['sys']['tls_cert'].set('/x/own.pem')
            tab._tls_from_gui_button.invoke()
        info.assert_called_once()
        self.assertEqual(tab._vars['sys']['tls_cert'].get(), '/x/own.pem')

    def test_sys_stage_a_is_a_real_flag(self):
        """ KOORDINATION>WEB-17: sys_stage_a() followed a message text (always true); now service.SYS_STAGE_A -
        counter-check stage B """
        from web import service
        from unittest import mock
        self.assertTrue(wm.sys_stage_a())
        with mock.patch.object(service, 'SYS_STAGE_A', False):
            self.assertFalse(wm.sys_stage_a())
        self.assertEqual(wm.SYS_STAGE_A_FIXED, service.SYS_STAGE_A_IGNORED)

    def test_sys_switch_greyed_out_with_note_if_not_available(self):
        from unittest import mock
        with mock.patch.object(wm, 'sys_available', return_value=False):
            self.tab._sys_unavailable()
            widget = self.tab._widgets['sys']['enabled']
            self.assertTrue(widget.instate(['disabled']))
            self.assertIn('W4', self.tab._start_labels['sys'].cget('text'))
            self.tab._vars['sys']['host'].set('0.0.0.0')              # typing keeps the note
            self.assertIn('W4', self.tab._start_labels['sys'].cget('text'))

    def test_save_sends_web_apply_to_the_core(self):
        """ SECURITY>GUI-32: the apply is the core command web.apply with the save (no web.service import, no
        worker here); without a core in the tests the transaction says it was not taken over """
        self.tab._vars['bbs']['enabled'].set(True)
        with patch('web.service.apply_web') as apply, self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertTrue(self.tab.save_config())
        apply.assert_not_called()
        self.assertIn('web.apply', '\n'.join(logs.output))   # the command went to the transaction
        self.assertNotIn('apply_web', read_source('gui/settings/guiWebSettings.py'))

    def test_state_after_the_answer(self):
        status = {'bbs': {'running': True, 'address': ['127.0.0.1', 10093]}, 'sys': {'running': False,
                                                                                    'problem': 'off'}}
        self.tab._vars['bbs']['enabled'].set(True)
        came = patch('gui.settings.web_apply.read_status', side_effect=lambda _win, shown: shown(status))
        with came, self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(self.tab.save_config())
        self.assertIn('127.0.0.1:10093', self.tab._run_labels['bbs'].cget('text'))
        self.assertEqual(self.tab._run_labels['sys'].cget('text'), '')

    def test_save_without_running_web_says_so(self):
        self.tab._vars['bbs']['enabled'].set(True)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(self.tab.save_config())                 # no web service in the tests
        self.assertTrue(self.tab._run_labels['bbs'].cget('text'))

    def test_plain_in_network_warns_on_save_once(self):
        for key, value in (('enabled', True), ('host', '0.0.0.0'), ('allow_plain', True)):
            self.tab._vars['bbs'][key].set(value)
        with patch('gui.settings.guiWebSettings.messagebox.showwarning') as warn:
            self.assertTrue(self.tab.save_config())
            warn.assert_called_once()
            self.tab._vars['bbs']['max_conn'].set('20')            # other change: no second warning
            self.tab.save_config()
            warn.assert_called_once()


if __name__ == '__main__':
    unittest.main()
