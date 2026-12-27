import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings page "Remote GUI" (Lücken-Audit vor RC): the listener 'gui' of S3.1 - model remote_gui_model and page
guiRemoteGuiSettings. SECURITY>GUI-29: (a) written only with set_web_cfg, (b) no allow_plain on the page, (c) an
address outside this computer without TLS files is an error before saving; a missing area is off with the
defaults; certificate and key are paths, never their content."""
import ast
import contextlib
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import patch

from cfg.popt_config import Main_CFG
from cfg.web_cfg import GUI_AREA, getNew_web_cfg
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import remote_gui_model as rm

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, '..', 'gui', 'settings', 'guiRemoteGuiSettings.py')
MODEL = os.path.join(HERE, '..', 'gui', 'settings', 'remote_gui_model.py')


@contextlib.contextmanager
def sent_commands():
    """ the commands the settings transactions send to the core (names) """
    from cfg.cfg_mirror import CfgTransaction
    real, sent = CfgTransaction.call, []

    def call(tx, name, /, **args):
        sent.append(name)
        return real(tx, name, **args)
    with patch.object(CfgTransaction, 'call', call):
        yield sent


def read(path) -> str:
    with open(path, encoding='utf-8') as file:
        return file.read()


class TestModel(unittest.TestCase):
    def setUp(self):
        self.cfg = getNew_web_cfg()                     # as stored before anyone set the gui area: no key 'gui'
        self.assertNotIn(GUI_AREA, self.cfg)
        self.form = rm.form_from_cfg(self.cfg)

    def keys(self, errors):
        return sorted((key, msg) for key, msg, _args in errors)

    def test_missing_area_is_off_with_the_defaults(self):
        self.assertIs(self.form['enabled'], False)
        self.assertEqual((self.form['host'], self.form['port']), ('127.0.0.1', '10083'))
        self.assertEqual(self.form['tls_key'], '')

    def test_untouched_save_adds_nothing(self):
        new, errors = rm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertEqual(new, self.cfg)
        self.assertNotIn(GUI_AREA, new)
        self.assertFalse(rm.has_changes(self.cfg, self.form))

    def test_switch_on_locally(self):
        self.form.update(enabled=True, port='10093')
        new, errors = rm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertEqual((new[GUI_AREA]['enabled'], new[GUI_AREA]['host'], new[GUI_AREA]['port']),
                         (True, '127.0.0.1', 10093))
        self.assertEqual(new['bbs'], self.cfg['bbs'])   # only the gui area changes
        self.assertTrue(rm.has_changes(self.cfg, self.form))
        self.assertTrue(rm.switched_on(self.cfg, new))
        self.assertEqual(rm.start_hint(self.form), ('up', 'rgui_hint_local'))

    def test_network_address_without_tls_is_the_home_network(self):
        """ N199 (was SECURITY>GUI-29 (c)): another address without certificate and key is stored, with the red clear
        text warning (home network); with TLS the hint of today """
        self.form.update(enabled=True, host='192.0.2.10')
        new, errors = rm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertEqual(new[GUI_AREA]['host'], '192.0.2.10')
        self.assertEqual(rm.start_hint(self.form), ('alert', 'rgui_hint_plain'))
        self.form.update(tls_cert='/x/cert.pem', tls_key='/x/key.pem')
        new, errors = rm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertEqual(new[GUI_AREA]['host'], '192.0.2.10')
        self.assertEqual(rm.start_hint(self.form), ('up', 'rgui_hint_tls'))

    def test_network_hint_says_anyone_can_connect(self):
        """ SECURITY>GUI-31 KANN: allowed_hosts only lists host names - on the network anyone can connect, login and
        throttle protect it; the tooltip of allowed_hosts says it does not decide who connects """
        from fnc.str_fnc import get_strTab
        self.form.update(enabled=True, host='192.0.2.10', tls_cert='/x/cert.pem', tls_key='/x/key.pem')
        _tag, key = rm.start_hint(self.form)
        self.assertIn('Bremse', get_strTab(key, 0))
        self.assertIn('throttle', get_strTab(key, 1))
        self.assertIn('who may connect', get_strTab('rgui_tip_hosts', 1))

    def test_off_with_a_network_address_is_no_error(self):
        self.form.update(enabled=False, host='192.0.2.10')
        _new, errors = rm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])

    def test_tls_files_only_together(self):
        self.form.update(tls_cert='/x/cert.pem')
        _new, errors = rm.collect(self.cfg, self.form)
        self.assertEqual(self.keys(errors), [('tls_key', 'rgui_err_tls_pair')])

    def test_bad_values_keep_the_old_ones(self):
        self.form.update(port='70000', max_gui='x', host='bad host', allowed_hosts='ok.example.test, b@d',
                         idle_s='5')
        new, errors = rm.collect(self.cfg, self.form)
        self.assertEqual(self.keys(errors), [('allowed_hosts', 'rgui_err_hosts'), ('host', 'rgui_err_host'),
                                             ('idle_s', 'rgui_err_range'), ('max_gui', 'rgui_err_number'),
                                             ('port', 'rgui_err_range')])
        self.assertNotIn(GUI_AREA, new)                 # nothing taken: still the defaults, nothing added

    def test_allowed_hosts_one_line_with_commas(self):
        self.form.update(allowed_hosts='Gui.Example.test, other.example.test:10094')
        new, errors = rm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertEqual(new[GUI_AREA]['allowed_hosts'], ['gui.example.test', 'other.example.test:10094'])
        self.assertEqual(rm.form_from_cfg(new)['allowed_hosts'], 'gui.example.test, other.example.test:10094')

    def test_no_allow_plain_on_the_page(self):
        """ SECURITY>GUI-29 (b): the forced keys are no field, a form that carries them changes nothing """
        self.assertFalse(set(rm.KEYS) & set(rm.NEVER))
        self.form.update(enabled=True, allow_plain=True, behind_proxy=True)
        new, _errors = rm.collect(self.cfg, self.form)
        self.assertIs(new[GUI_AREA]['allow_plain'], False)
        self.assertIs(new[GUI_AREA]['behind_proxy'], False)
        # the page has no such field; the model names it only in NEVER
        for path, allowed in ((PAGE, 0), (MODEL, 1)):
            found = [n for n in ast.walk(ast.parse(read(path)))
                     if isinstance(n, ast.Constant) and n.value == 'allow_plain']
            self.assertEqual(len(found), allowed, path)

    def test_stored_area_is_kept_and_unknown_keys_too(self):
        self.cfg[GUI_AREA] = {'enabled': True, 'port': 10095, 'newer_key': 7}
        self.cfg['future'] = {'x': 1}
        form = rm.form_from_cfg(self.cfg)
        self.assertEqual(form['port'], '10095')
        new, errors = rm.collect(self.cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual(new['future'], {'x': 1})
        self.assertEqual(new[GUI_AREA]['newer_key'], 7)
        self.assertFalse(rm.has_changes(self.cfg, form))

    def test_frozen_section_keeps_the_other_areas(self):
        """ GUI-2>GUI-46: a read-only view (core/ui_port/plain.freeze, as a snapshot gives it) is read like a dict -
        bbs and sys stay, the stored gui area is seen, the result is a plain copy """
        from core.ui_port.plain import freeze, plain
        self.cfg[GUI_AREA] = dict(rm.area_of({}), port=10095)
        frozen = freeze(plain(self.cfg))
        form = rm.form_from_cfg(frozen)
        self.assertEqual(form['port'], '10095')
        form.update(enabled=True)
        new, errors = rm.collect(frozen, form)
        self.assertEqual(errors, [])
        self.assertEqual(new['bbs'], self.cfg['bbs'])
        self.assertEqual(new['sys'], self.cfg['sys'])
        self.assertTrue(new[GUI_AREA]['enabled'])
        self.assertIsInstance(new['bbs'], dict)
        self.assertTrue(rm.switched_on(frozen, new))
        self.assertEqual(rm.run_state(freeze({'gui': {'running': True, 'address': ['127.0.0.1', 10093]}}), True),
                         ('up', 'rgui_run_on', '127.0.0.1:10093'))

    def test_switched_on_asks_also_for_a_move(self):
        on = dict(self.cfg, gui=dict(rm.area_of({}), enabled=True))
        moved = dict(self.cfg, gui=dict(rm.area_of({}), enabled=True, port=10096))
        off = dict(self.cfg, gui=dict(rm.area_of({}), enabled=False))
        self.assertTrue(rm.switched_on(self.cfg, on))
        self.assertFalse(rm.switched_on(on, on))
        self.assertTrue(rm.switched_on(on, moved))
        self.assertFalse(rm.switched_on(on, off))

    def test_run_state(self):
        self.assertEqual(rm.run_state(None, True), ('wait', 'rgui_run_unknown', ''))
        self.assertIsNone(rm.run_state(None, False))
        self.assertEqual(rm.run_state({'bbs': {}}, True), ('wait', 'rgui_run_unknown', ''))   # not reported yet
        self.assertEqual(rm.run_state({'gui': {'running': True, 'address': ['127.0.0.1', 10093]}}, True),
                         ('up', 'rgui_run_on', '127.0.0.1:10093'))
        self.assertEqual(rm.run_state({'gui': {'running': False, 'problem': 'needs TLS'}}, True),
                         ('down', 'rgui_run_problem', 'needs TLS'))
        self.assertIsNone(rm.run_state({'gui': {'running': False, 'problem': 'off'}}, False))

    def test_every_text_in_every_language(self):
        from fnc.str_fnc import get_strTab
        keys = {label for _k, _t, label in rm.FIELDS}
        src = read(PAGE) + read(MODEL)
        keys |= {n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant)
                 and isinstance(n.value, str) and n.value.startswith('rgui_')}
        keys.add('remote_gui_settings')
        self.assertGreater(len(keys), 20)
        for key in keys:
            texts = [get_strTab(key, lang, warning=False) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)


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
        notebook = ttk.Notebook(self.root)
        self.tab = RemoteGuiSettings(notebook)

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self.root.destroy()
        super().tearDown()

    def test_shows_the_defaults_and_saves_nothing_untouched(self):
        self.assertEqual(self.tab._vars['host'].get(), '127.0.0.1')
        self.assertFalse(self.tab._vars['enabled'].get())
        self.assertFalse(self.tab.has_changes())
        self.assertFalse(self.tab.save_config())
        self.assertNotIn(GUI_AREA, self.cfg.get_web_cfg())

    def test_switch_on_asks_and_no_saves_nothing(self):
        self.tab._vars['enabled'].set(True)
        with patch('gui.settings.guiRemoteGuiSettings.messagebox.askyesno', return_value=False) as ask:
            self.assertFalse(self.tab.save_config())
        ask.assert_called_once()
        self.assertIn('127.0.0.1:10083', ask.call_args[0][1])
        self.assertNotIn(GUI_AREA, self.cfg.get_web_cfg())

    def test_switch_on_yes_writes_only_with_set_web_cfg(self):
        """ SECURITY>GUI-29 (a) """
        self.tab._vars['enabled'].set(True)
        writes = []
        real = Main_CFG.set_web_cfg

        def spy(cfg_self, value):
            writes.append(value)
            return real(cfg_self, value)
        with patch('gui.settings.guiRemoteGuiSettings.messagebox.askyesno', return_value=True), \
                patch.object(Main_CFG, 'set_web_cfg', spy), sent_commands() as sent, \
                patch('web.service.apply_web') as apply, self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(self.tab.save_config())
        self.assertEqual(len(writes), 1)
        self.assertEqual(sent, ['web.apply'])           # SECURITY>GUI-32: the core command, not web.service here
        apply.assert_not_called()
        self.assertTrue(self.cfg.get_web_cfg()[GUI_AREA]['enabled'])
        self.assertFalse(self.tab.has_changes())

    def test_network_without_tls_warns_on_the_page(self):
        """ N199: no error, the red warning (▲, not ✕) - the page stores it """
        self.tab._vars['enabled'].set(True)
        self.tab._vars['host'].set('192.0.2.10')
        self.tab._update_hints()
        self.assertIn('▲', self.tab._start.cget('text'))
        self.assertNotIn('✕', self.tab._start.cget('text'))
        self.assertNotIn(self.tab._get('rgui_f_host'), self.tab._err.cget('text'))

    def test_tls_fields_are_paths_never_content(self):
        key = os.path.join(HERE, 'no-such-dir', 'test-key.pem')
        with patch('gui.settings.guiRemoteGuiSettings.filedialog.askopenfilename', return_value=key):
            self.tab._browse('tls_key')
        self.assertEqual(self.tab._vars['tls_key'].get(), key)
        self.assertNotIn('open(', read(PAGE))           # the page never reads a file
        self.assertNotIn('apply_web', read(PAGE))       # SECURITY>GUI-32

    def test_user_db_button_opens_the_user_db(self):
        from types import SimpleNamespace
        opened = []
        # R73: the opener is on the main window's toplevel_manager (the main window has none - the old fake hid it)
        manager = SimpleNamespace(open_user_db_win=lambda **kw: opened.append(kw))
        self.tab._settings_win = SimpleNamespace(_root_win=SimpleNamespace(toplevel_manager=manager))
        self.tab._userdb_btn.invoke()
        self.assertEqual(opened, [{'tab': 'access'}])

    def test_n202_unauth_label_and_tooltip(self):
        """ N202 (user): 'Ohne Anmeldung' was read as "remote GUIs without login" - renamed, with a tooltip """
        from fnc.str_fnc import get_strTab
        self.assertEqual(get_strTab('rgui_f_max_unauth', 0), 'Gleichzeitig beim Anmelden')
        tips = [t.text for t in self.tab._tooltips if t._widget is self.tab._widgets['max_unauth']]
        self.assertEqual(tips, [self.tab._get('rgui_tip_max_unauth')])
        self.assertIn('1–8', tips[0])

    def test_n202_whitelist_hint_and_button(self):
        from types import SimpleNamespace
        from fnc.str_fnc import get_strTab
        hint = self.tab._wl_hint()
        for key in ('sec_tab_rules', 'sec_rules_sub_protect', 'sec_whitelist'):
            self.assertIn(get_strTab(key, self.tab._lang), hint)        # the names the security window shows
        self.assertEqual(self.tab._wl_tip.text, hint)                   # the button's tooltip: no line of its own
        calls = []
        win = SimpleNamespace(show=lambda *a, **kw: calls.append(('show', a, kw)))
        manager = SimpleNamespace(open_security_win=lambda tab='': calls.append(('open', tab)), security_win=win)
        self.tab._settings_win = SimpleNamespace(_root_win=SimpleNamespace(toplevel_manager=manager))
        self.tab._wl_btn.invoke()
        self.assertEqual(calls, [('open', 'rules'), ('show', ('rules',), {'section': 'protect', 'service': 'gui'})])
        self.tab._settings_win = SimpleNamespace(_root_win=None)
        with patch('gui.settings.open_from_page.messagebox.showwarning') as warn:
            self.tab._wl_btn.invoke()                                   # no main window: the reason, no error (R73)
        self.assertEqual(warn.call_count, 1)

    def test_n202_rules_tab_chooses_the_service(self):
        from types import SimpleNamespace
        from gui.security.tab_rules import RulesTab
        shown, subs = [], []
        var = tk.StringVar(self.root, value='telnet')
        fake = SimpleNamespace(show_sub=subs.append, _wl_service=var, _edit={'whitelist': {}},
                               _wl_show=lambda: shown.append(var.get()))
        RulesTab.prefill(fake, section='protect', service='gui')
        self.assertEqual((subs, var.get(), shown), (['protect'], 'gui', ['gui']))
        RulesTab.prefill(fake, service='nonsense')
        self.assertEqual(var.get(), 'gui')
        fake._edit = None                                               # not loaded yet: _load shows it later
        RulesTab.prefill(fake, service='telnet')
        self.assertEqual((var.get(), shown), ('telnet', ['gui']))

    def test_state_line_follows_the_core(self):
        self.tab._vars['enabled'].set(True)
        self.tab._show_run_state({'gui': {'running': True, 'address': ['127.0.0.1', 10093]}})
        self.assertIn('127.0.0.1:10093', self.tab._run.cget('text'))
        self.tab._show_run_state(None)
        self.assertIn(self.tab._get('rgui_run_unknown'), self.tab._run.cget('text'))


class TestModule(unittest.TestCase):
    """ N131 M2: the page belongs to the module web (the web service runs the listener) and hides with it """
    def test_page_of_module_web(self):
        from gui import gui_modules as gm
        self.assertEqual(gm.OWNER['page']['remote_gui_settings'], 'web')
        self.assertIn('remote_gui_settings', gm.off_keys('page', gm.make_cfg(gm.PROFILES['term'])))
        self.assertNotIn('remote_gui_settings', gm.off_keys('page', gm.make_cfg(gm.PROFILES['sysop'])))


class _Tx:
    """ a save transaction: keeps on_done callbacks and commands """
    def __init__(self):
        self.done, self.sent = [], []

    def on_done(self, fn):
        self.done.append(fn)

    def call(self, name, /, **args):
        self.sent.append(name)


class TestApplyAfterSave(unittest.TestCase):
    """ KOORDINATION (Security KANN): web.apply only after the core took the section web over; once per save """
    def setUp(self):
        from gui.settings import web_apply
        self.wa = web_apply
        self.save, self.after, self.shown = _Tx(), _Tx(), []

        @contextlib.contextmanager
        def tx_of(_owner):
            yield self.after
        patcher = patch('gui.settings.cfg_write.cfg_tx', tx_of)
        patcher.start()
        self.addCleanup(patcher.stop)

    def answer(self, tx, failed=()):
        for fn in list(tx.done):
            fn(list(failed))

    def test_refused_section_restarts_nothing(self):
        self.wa.apply_after_save(self.save, None, self.shown.append)
        self.answer(self.save, [('web', 'version conflict')])
        self.assertEqual(self.after.sent, [])
        self.assertEqual(self.shown, [False])

    def test_refused_set_many_with_web_restarts_nothing(self):
        """ SECURITY KANN: several areas in one save go as one cfg.set_many, its failure names them all """
        for what in ('stat_cfgs+web', 'web+stat_cfgs+digi', 'web'):
            save, shown = _Tx(), []
            self.wa.apply_after_save(save, None, shown.append)
            self.answer(save, [(what, 'timeout')])
            self.assertEqual(shown, [False], what)
        self.assertEqual(self.after.sent, [])

    def test_stored_section_applies_once_for_both_pages(self):
        self.wa.apply_after_save(self.save, None, self.shown.append)
        self.wa.apply_after_save(self.save, None, self.shown.append)
        self.assertEqual(len(self.save.done), 1)
        self.answer(self.save, [('stat_cfgs', 'refused')])          # another area: the web section was stored
        self.assertEqual(self.after.sent, ['web.apply'])
        self.assertEqual(self.shown, [])                            # until web.apply answered
        self.answer(self.after)
        self.assertEqual(self.shown, [True, True])

    def test_failed_apply_is_reported(self):
        self.wa.apply_after_save(self.save, None, self.shown.append)
        self.answer(self.save)
        self.answer(self.after, [('web.apply', 'the web service is not running')])
        self.assertEqual(self.shown, [False])


def started_service(test):
    """ a real WebService with the area gui configured and switched off (CORE>GUI-41): start() takes the config,
    an area that is off starts no listener - status() names gui with running False, problem 'off' """
    from web.service import WebService
    svc = WebService(get_cfg=lambda: {GUI_AREA: {'enabled': False}})
    svc.start()
    test.addCleanup(svc.stop)
    return svc


class TestRealCoreState(unittest.TestCase):
    """ R67 (9f14dd737, c8646b58e): the core reports the listener - the page reads its real entry, no "state
    unknown" any more; and the query web.status gives the same """
    def test_off_listener_is_no_unknown_state(self):
        status = started_service(self).status()
        self.assertFalse(status[GUI_AREA]['running'])
        self.assertNotEqual(rm.run_state(status, True), ('wait', 'rgui_run_unknown', ''))
        self.assertIsNone(rm.run_state(status, False))

    def test_query_web_status_names_the_area(self):
        from core.ui_port import settings_port
        svc = started_service(self)
        with patch('web.service.get_web_service', return_value=svc):
            status = settings_port._web_status(None)
        self.assertIn(GUI_AREA, status)
        self.assertNotEqual(rm.run_state(status, True), ('wait', 'rgui_run_unknown', ''))


class _Owner:
    ui_client = object()


class TestReadStatus(unittest.TestCase):
    """ KOORDINATION (R67, SKIZZE_WEB_APPLY_KERN): the state lines ask the core's web.status over query_async - no
    web.service import with a client, no wait in the Tk thread (PRIO 98) """
    def setUp(self):
        from gui.guiMain import ui_access
        from gui.settings import web_apply
        self.wa, self.asked, self.shown = web_apply, [], []

        def ask(owner, name, done, /, **args):
            self.asked.append((name, done))
            return 7
        for target, kw in (('client_of', {'side_effect': lambda owner: getattr(owner, 'ui_client', None)}),
                           ('core_query_async', {'side_effect': ask}),
                           ('core_query', {'side_effect': AssertionError('waits in the Tk thread')})):
            patcher = patch.object(ui_access, target, **kw)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_asks_the_core_without_waiting(self):
        with patch('web.service.get_web_service', side_effect=AssertionError('read in this process')):
            self.wa.read_status(_Owner(), self.shown.append)
            self.assertEqual(self.shown, [])
            self.assertEqual([n for n, _d in self.asked], ['web.status'])
            from core.ui_port.plain import freeze
            self.asked[0][1](True, '', freeze({GUI_AREA: {'running': True, 'address': ['192.0.2.1', 10094]}}))
        self.assertEqual(self.shown, [{GUI_AREA: {'running': True, 'address': ['192.0.2.1', 10094]}}])
        self.assertEqual(rm.run_state(self.shown[0], True), ('up', 'rgui_run_on', '192.0.2.1:10094'))

    def test_no_answer_is_unknown(self):
        self.wa.read_status(_Owner(), self.shown.append)
        self.asked[0][1](False, 'timeout', None)
        self.assertEqual(self.shown, [None])

    def test_without_client_this_process(self):
        svc = started_service(self)
        with patch('web.service.get_web_service', return_value=svc):
            self.wa.read_status(object(), self.shown.append)
        self.assertEqual(self.asked, [])
        self.assertIn(GUI_AREA, self.shown[0])


class TestBothPagesInOneSave(TmpDataDirMixin, unittest.TestCase):
    """ the settings window saves all pages in one transaction: the web page and this page write the same section
    web - both changes stay (each reads the section from the transaction) """
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.cfg = Main_CFG()
        self._patches = [patch('gui.settings.guiRemoteGuiSettings.POPT_CFG', self.cfg),
                         patch('gui.settings.guiWebSettings.POPT_CFG', self.cfg),
                         patch('gui.settings.settings_base.POPT_CFG', self.cfg),
                         patch('web.service.get_web_service', return_value=None),
                         patch('web.sysop_accounts.overview', return_value={'accounts': [], 'open': [],
                                                                           'running': False})]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self.root.destroy()
        super().tearDown()

    def test_both_changes_stay(self):
        from gui.settings.cfg_write import cfg_tx
        from gui.settings.guiRemoteGuiSettings import RemoteGuiSettings
        from gui.settings.guiWebSettings import WebSettings
        notebook = ttk.Notebook(self.root)
        remote, web = RemoteGuiSettings(notebook), WebSettings(notebook)
        remote._vars['port'].set('10097')
        web._vars['bbs']['port'].set('10098')
        with sent_commands() as sent, self.assertLogs('PoPT', 'WARNING'):
            with cfg_tx(remote):
                self.assertTrue(remote.save_config())
                self.assertTrue(web.save_config())
        self.assertEqual(sent, ['web.apply'])           # once for both pages
        stored = self.cfg.get_web_cfg()
        self.assertEqual((stored[GUI_AREA]['port'], stored['bbs']['port']), (10097, 10098))


if __name__ == '__main__':
    unittest.main()
