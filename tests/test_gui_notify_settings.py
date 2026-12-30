import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings tab "Notifications" (E5, B-0304): schema cfg/schema/notify.py, model gui/settings/notify_model.py
and tab guiNotifySettings.py. Made-up token, chat ids from the test range only."""
import os
import unittest
from unittest.mock import patch

from cfg import cfg_schema as S
from cfg import notify_cfg as NC
from cfg.notify_cfg import CATEGORIES, getNew_notify_cfg, normalize_notify_cfg
from cfg.popt_config import Main_CFG
from cfg.schema import notify as SN
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import notify_model as nm
from tests.display_ok import display_ok

DE, EN = 0, 1
TOKEN = '123456:' + 'B' * 35        # test value, format only


def _tg_cfg(**tg):
    cfg = getNew_notify_cfg()
    cfg['targets']['telegram'] = dict({'enabled': True, 'token': TOKEN, 'chat_ids': [1001]}, **tg)
    return normalize_notify_cfg(cfg)


class TestSchema(unittest.TestCase):
    def test_limits_from_the_module(self):
        self.assertEqual(S.find('notify.window_s')['range'], NC.WINDOW_RANGE)
        chats = S.find('notify.targets.telegram.chat_ids')
        self.assertEqual((chats['range'], chats['max_len']), (NC.CHAT_ID_RANGE, NC.TELEGRAM_MAX_CHATS))
        self.assertEqual(set(SN.CATEGORY_TEXTS), set(CATEGORIES))
        for cat in CATEGORIES:
            self.assertIsNotNone(S.find(f'notify.categories.{cat}'))
            self.assertIsNotNone(S.find(f'notify.targets.log.categories.{cat}'))

    def test_local_only_and_secrets(self):
        for entry in SN.ENTRIES:
            self.assertFalse(entry['remote'])
            self.assertFalse(S.remote_writable(entry['path'].replace('*', 'telegram')))
        self.assertTrue(S.is_secret('notify.targets.telegram.token'))
        self.assertTrue(S.is_secret('notify.targets.telegram.chat_ids'))

    def test_validate(self):
        self.assertEqual(S.validate('notify.window_s', '120')[:2], (True, 120))
        self.assertFalse(S.validate('notify.window_s', 4)[0])
        self.assertEqual(S.validate('notify.targets.telegram.chat_ids', [5, '-100123'])[:2], (True, [5, -100123]))
        self.assertFalse(S.validate('notify.targets.telegram.chat_ids', list(range(1, 22)))[0])


class TestForm(unittest.TestCase):
    def test_round_trip_is_unchanged(self):
        for cfg in (getNew_notify_cfg(), _tg_cfg(), _tg_cfg(details=True, commands=False)):
            with self.subTest(cfg=sorted(cfg['targets'])):
                form = nm.form_from_cfg(cfg)
                new, errors = nm.collect(cfg, form)
                self.assertEqual(errors, [])
                self.assertEqual(new, normalize_notify_cfg(cfg))
                self.assertFalse(nm.has_changes(cfg, form))

    def test_old_config_without_target_details_stays_unchanged(self):
        cfg = getNew_notify_cfg()
        cfg['targets'] = {'log': {'enabled': True}}         # older config: no per target keys
        cfg = normalize_notify_cfg(cfg)
        form = nm.form_from_cfg(cfg)
        self.assertFalse(form['targets']['log']['details'])
        self.assertEqual(nm.collect(cfg, form)[0], cfg)
        self.assertFalse(nm.has_changes(cfg, form))

    def test_fresh_defaults(self):
        form = nm.form_from_cfg(getNew_notify_cfg())
        self.assertEqual(list(form['targets']), ['log', 'telegram', 'pr_mail', 'popup'])
        self.assertFalse(form['targets']['pr_mail']['enabled'])          # both new targets off
        self.assertFalse(form['targets']['popup']['enabled'])
        self.assertFalse(form['targets']['pr_mail']['details'])
        self.assertEqual(form['pr_mail'], {'call': ''})
        self.assertTrue(form['targets']['log']['details'])           # §10: log on, Telegram off
        self.assertFalse(form['targets']['telegram']['details'])
        self.assertFalse(form['targets']['telegram']['enabled'])
        self.assertTrue(form['telegram']['commands'])
        self.assertEqual(form['window_s'], '60')
        self.assertFalse(form['report']['enabled'])                  # monthly report off (PRIO 54)

    def test_token_is_never_in_the_form(self):
        cfg = _tg_cfg()
        self.assertNotIn(TOKEN, repr(nm.form_from_cfg(cfg)))
        self.assertTrue(nm.token_set(cfg))
        self.assertFalse(nm.token_set(getNew_notify_cfg()))
        states = nm.target_states({'problems': {'telegram': 'no chat id'}}, cfg)
        self.assertNotIn(TOKEN, repr(states))

    def test_unknown_keys_and_api_url_are_kept(self):
        cfg = _tg_cfg(api_url='http://127.0.0.1:10093')
        cfg['future'] = {'x': 1}
        new, errors = nm.collect(cfg, nm.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertEqual(new['targets']['telegram']['api_url'], 'http://127.0.0.1:10093')
        self.assertEqual(new['future'], {'x': 1})


class TestCollect(unittest.TestCase):
    def setUp(self):
        self.cfg = normalize_notify_cfg(getNew_notify_cfg())
        self.form = nm.form_from_cfg(self.cfg)

    @staticmethod
    def keys(errors):
        return [(path, key) for path, key, _args in errors]

    def test_untouched_telegram_adds_nothing(self):
        self.form['enabled'] = True
        new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertNotIn('telegram', new['targets'])
        self.assertTrue(new['enabled'])

    def test_set_up_telegram(self):
        self.form['targets']['telegram']['enabled'] = True
        self.form['telegram']['chat_ids'] = '1001; -1002003, 1001'
        new, errors = nm.collect(self.cfg, self.form, token=TOKEN)
        self.assertEqual(errors, [])
        tg = new['targets']['telegram']
        self.assertEqual((tg['token'], tg['chat_ids'], tg.get('commands', True)), (TOKEN, [1001, -1002003], True))
        self.assertFalse(tg.get('details', False))

    def test_categories_per_target(self):
        self.form['targets']['log']['categories']['station'] = False
        new, _errors = nm.collect(self.cfg, self.form)
        self.assertFalse(NC.target_wants(new, 'log', 'station'))
        self.assertTrue(NC.target_wants(new, 'log', 'sysop_bell'))
        self.assertTrue(new['categories']['station'])                 # global default unchanged

    def test_errors_keep_the_old_value(self):
        self.form['window_s'] = '4'
        self.form['targets']['telegram']['enabled'] = True
        self.form['telegram']['chat_ids'] = '1001, abc, 0'
        new, errors = nm.collect(self.cfg, self.form, DE, token='not-a-token')
        self.assertEqual(sorted(self.keys(errors)), sorted([
            ('notify.window_s', 'notify_err_range'),
            ('notify.targets.telegram.chat_ids', 'notify_err_chats'),
            ('notify.targets.telegram.token', 'notify_err_token')]))
        self.assertEqual(new['window_s'], 60)
        args = [a for p, _k, a in errors if p == 'notify.window_s'][0]
        self.assertEqual(args, ('Gleiche Meldungen zusammenfassen', 5, 3600))
        bad = [a for p, _k, a in errors if p.endswith('chat_ids')][0]
        self.assertEqual(bad[1], 'abc, 0')
        self.assertNotIn('not-a-token', repr(errors))

    def test_too_many_chats(self):
        self.form['telegram']['chat_ids'] = ', '.join(str(n) for n in range(1, NC.TELEGRAM_MAX_CHATS + 2))
        _new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual(self.keys(errors), [('notify.targets.telegram.chat_ids', 'notify_err_chats_many')])

    def test_enabled_telegram_needs_token_and_chat(self):
        self.form['targets']['telegram']['enabled'] = True
        _new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual(sorted(self.keys(errors)), sorted([
            ('notify.targets.telegram.token', 'notify_err_token_missing'),
            ('notify.targets.telegram.chat_ids', 'notify_err_chats_missing')]))

    def test_token_keep_delete_replace(self):
        cfg = _tg_cfg()
        form = nm.form_from_cfg(cfg)
        self.assertEqual(nm.collect(cfg, form, token=nm.KEEP)[0]['targets']['telegram']['token'], TOKEN)
        form['targets']['telegram']['enabled'] = False
        gone = nm.collect(cfg, form, token=nm.DELETE)[0]
        self.assertNotIn('token', gone['targets']['telegram'])
        other = '654321:' + 'C' * 40
        self.assertEqual(nm.collect(cfg, form, token=other)[0]['targets']['telegram']['token'], other)

    def test_details_confirmation_only_for_external(self):
        self.assertTrue(nm.needs_confirm('telegram', False, True))
        self.assertFalse(nm.needs_confirm('telegram', True, True))
        self.assertFalse(nm.needs_confirm('telegram', False, False))
        self.assertFalse(nm.needs_confirm('log', False, True))


class TestPrMailForm(unittest.TestCase):
    def setUp(self):
        self.cfg = normalize_notify_cfg(getNew_notify_cfg())
        self.form = nm.form_from_cfg(self.cfg)
        self._p = patch('gui.settings.notify_model.sysop_call', lambda: 'MD1ABC')
        self._p.start()

    def tearDown(self):
        self._p.stop()

    def test_untouched_adds_nothing(self):
        new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertNotIn('pr_mail', new['targets'])
        self.assertNotIn('popup', new['targets'])

    def test_enable_with_sysop_default(self):
        self.form['targets']['pr_mail']['enabled'] = True
        self.form['targets']['popup']['enabled'] = True
        new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertTrue(new['targets']['pr_mail']['enabled'])
        self.assertNotIn('call', new['targets']['pr_mail'])
        self.assertTrue(new['targets']['popup']['enabled'])
        self.assertFalse(nm.has_changes(new, nm.form_from_cfg(new)))

    def test_own_call(self):
        self.form['pr_mail']['call'] = ' md2xyz-3 '
        new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertEqual(new['targets']['pr_mail']['call'], 'MD2XYZ-3')
        self.assertFalse(new['targets']['pr_mail']['enabled'])

    def test_several_calls(self):
        self.form['pr_mail']['call'] = 'md2xyz-3  MD3ABC,md2xyz-3'
        new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertEqual(new['targets']['pr_mail']['call'], 'MD2XYZ-3, MD3ABC')
        self.assertFalse(nm.has_changes(new, nm.form_from_cfg(new)))
        form = nm.form_from_cfg(self.cfg)
        form['pr_mail']['call'] = ', '.join(f'MD{i}ABC' for i in range(1, 7))
        _new, errors = nm.collect(self.cfg, form, EN)
        self.assertEqual([k for _p, k, _a in errors], ['notify_err_calls_many'])
        form['pr_mail']['call'] = 'MD2XYZ, MD2 XYZ!'
        _new, errors = nm.collect(self.cfg, form, EN)
        self.assertEqual([k for _p, k, _a in errors], ['notify_err_call'])

    def test_bad_call(self):
        for bad in ('MD2XYZ-16', 'X', 'MD2XYZ!', 'MD2XYZ12345'):
            with self.subTest(call=bad):
                form = nm.form_from_cfg(self.cfg)
                form['pr_mail']['call'] = bad
                _new, errors = nm.collect(self.cfg, form, EN)
                self.assertEqual([(p, k) for p, k, _a in errors],
                                 [('notify.targets.pr_mail.call', 'notify_err_call')])

    def test_enabled_needs_a_receiver(self):
        self.form['targets']['pr_mail']['enabled'] = True
        with patch('gui.settings.notify_model.sysop_call', lambda: ''):
            _new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual([k for _p, k, _a in errors], ['notify_err_call_missing'])

    def test_details_confirmation(self):
        self.assertTrue(nm.needs_confirm('pr_mail', False, True))
        self.assertFalse(nm.needs_confirm('popup', False, True))

    def test_schema(self):
        entry = S.find('notify.targets.pr_mail.call')
        self.assertEqual(entry['max_len'], NC.CALLS_FIELD_MAX)
        self.assertFalse(S.is_secret('notify.targets.pr_mail.call'))
        self.assertFalse(S.remote_writable('notify.targets.pr_mail.call'))

    def test_problem_texts(self):
        from core.notify.bbs_mail import PrMailTarget
        with patch('core.notify.bbs_mail.sysop_call', lambda: ''):
            self.assertIn(PrMailTarget('pr_mail', {}).problem(), nm.PROBLEM_KEYS)
        for problem in ('receiver call not valid', 'BBS not running', 'BBS cannot take system mail'):
            self.assertIn(problem, nm.PROBLEM_KEYS)


class TestReportForm(unittest.TestCase):
    """ Monthly report (PRIO 54) in the form """
    def setUp(self):
        self.cfg = normalize_notify_cfg(getNew_notify_cfg())
        self.form = nm.form_from_cfg(self.cfg)

    def test_defaults_and_round_trip(self):
        self.assertEqual(self.form['report'], {'enabled': False, 'topic': 'POPTST', 'note': '', 'dist': '', 'interval': 'monthly'})
        new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual((new, errors), (self.cfg, []))
        self.assertFalse(nm.has_changes(self.cfg, self.form))

    def test_switch_topic_note(self):
        self.form['report'] = {'enabled': True, 'topic': 'stat', 'note': '  Antenne neu  ', 'dist': ''}
        self.assertTrue(nm.has_changes(self.cfg, self.form))
        new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual(errors, [])
        self.assertEqual(new['status_report'], {'enabled': True, 'topic': 'STAT', 'note': 'Antenne neu', 'dist': '', 'interval': 'monthly'})
        self.assertFalse(new['enabled'])                        # independent of the master switch
        self.assertFalse(nm.has_changes(new, nm.form_from_cfg(new)))

    def test_errors_keep_the_old_value(self):
        self.form['report'] = {'enabled': False, 'topic': 'TOOLONG', 'note': 'x' * (NC.REPORT_NOTE_MAX + 1),
                               'dist': 'D L'}
        new, errors = nm.collect(self.cfg, self.form, EN)
        self.assertEqual([k for _p, k, _a in errors], ['notify_err_topic', 'notify_err_dist', 'notify_err_note'])
        self.assertEqual(new['status_report'], self.cfg['status_report'])

    def test_schema(self):
        self.assertEqual(S.find('notify.status_report.topic')['max_len'], NC.REPORT_TOPIC_MAX)
        self.assertEqual(S.find('notify.status_report.note')['max_len'], NC.REPORT_NOTE_MAX)
        for key in ('enabled', 'topic', 'note'):
            self.assertFalse(S.remote_writable(f'notify.status_report.{key}'))

    def test_distributor(self):
        self.form['report']['dist'] = 'dl'
        self.assertTrue(nm.dist_needs_confirm(self.cfg, self.form))
        new, errors = nm.collect(self.cfg, self.form)
        self.assertEqual((errors, new['status_report']['dist']), ([], 'DL'))
        self.assertFalse(nm.dist_needs_confirm(new, nm.form_from_cfg(new)))       # unchanged: no question
        form = nm.form_from_cfg(new)
        form['report']['dist'] = ''
        self.assertFalse(nm.dist_needs_confirm(new, form))                         # back to local: no question
        self.assertEqual(S.find('notify.status_report.dist')['max_len'], NC.REPORT_DIST_MAX)

    def test_preview_without_running_popt(self):
        from core.notify import notify_ui_port, status_report
        with patch.object(status_report, '_current', None):
            self.assertEqual(notify_ui_port._report_preview(None, 'x', '')['error'], 'no_job')


class TestState(unittest.TestCase):
    def test_test_button(self):
        self.assertEqual(nm.test_button(None, False), (False, 'notify_test_no_hub'))
        self.assertEqual(nm.test_button(object(), True), (False, 'notify_test_save_first'))
        self.assertEqual(nm.test_button(object(), False), (True, ''))

    def test_target_states(self):
        cfg = _tg_cfg()
        cfg['enabled'] = True
        states = {n: (s, k, a) for n, s, k, a in nm.target_states(
            {'problems': {'telegram': 'no valid bot token'}, 'sent': 3, 'failed': 1, 'queued': 0}, cfg)}
        self.assertEqual(states['log'], ('up', 'notify_state_ready', ()))
        self.assertEqual(states['telegram'], ('down', 'notify_prob_token', ()))
        other = nm.target_states({'problems': {'telegram': 'odd\x1b[2J thing'}}, cfg)
        self.assertEqual(other[1][2], 'notify_prob_other')
        self.assertNotIn('\x1b', other[1][3][0])
        self.assertEqual(nm.target_states(None, cfg)[0][1:3], ('wait', 'notify_state_unknown'))
        self.assertEqual(nm.counts({'sent': 3, 'failed': 1, 'queued': 2}), ('notify_state_counts', (3, 1, 2)))
        self.assertIsNone(nm.counts(None))

    def test_master_off(self):
        states = nm.target_states({'problems': {}}, getNew_notify_cfg())
        self.assertEqual(states[0][1:3], ('off', 'notify_state_master_off'))
        self.assertEqual(states[1][1:3], ('off', 'notify_state_off'))


class TestTexts(unittest.TestCase):
    def test_every_key_in_every_language(self):
        from cfg.string_tab import STR_TABLE
        from cfg.string_tab_notify import STR_TABLE_NOTIFY
        keys = set(STR_TABLE_NOTIFY)
        for key in ('notify_settings', 'notify_test_no_hub', 'notify_test_save_first', 'notify_state_counts'):
            self.assertIn(key, keys)
        used = set(nm.PROBLEM_KEYS.values()) | {'notify_prob_other', 'notify_err_range', 'notify_err_chats',
                                                'notify_err_chats_many', 'notify_err_token',
                                                'notify_err_token_missing', 'notify_err_chats_missing'}
        self.assertEqual(used - keys, set())
        for key, row in STR_TABLE_NOTIFY.items():
            self.assertEqual(len(row), 11, key)
            self.assertIs(STR_TABLE[key], row)
            holes = row[1].count('{}')
            for text in row:
                self.assertEqual(text.count('{}'), holes, key)


class TestCategoryTranslations(unittest.TestCase):
    """ Every category has label and help in the 9 languages besides DE/EN (cfg/notify_category_tr.py) """
    def test_complete(self):
        from cfg.notify_category_tr import CATEGORY_TR
        self.assertEqual(sorted(CATEGORY_TR), sorted(SN.CATEGORY_TEXTS))
        for cat, (labels, helps) in CATEGORY_TR.items():
            self.assertEqual((len(labels), len(helps)), (9, 9), cat)
            self.assertTrue(all(isinstance(t, str) and t.strip() for t in labels + helps), cat)

    def test_label_per_language(self):
        from cfg.notify_category_tr import CATEGORY_TR
        self.assertEqual(nm.category_label('dx_mode', 0), SN.CATEGORY_TEXTS['dx_mode'][0][0])
        self.assertEqual(nm.category_label('dx_mode', 1), SN.CATEGORY_TEXTS['dx_mode'][0][1])
        self.assertEqual(nm.category_label('dx_mode', 3), CATEGORY_TR['dx_mode'][0][1])          # FR
        self.assertEqual(nm.category_help('security', 10), CATEGORY_TR['security'][1][8])      # ESP
        self.assertEqual(nm.category_label('dx_mode', 11), SN.CATEGORY_TEXTS['dx_mode'][0][1])  # unknown: EN
        self.assertEqual(nm.category_label('dx_mode', None), SN.CATEGORY_TEXTS['dx_mode'][0][1])


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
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
        self._patches = [patch('gui.settings.guiNotifySettings.POPT_CFG', self.cfg),
                         patch('gui.settings.settings_base.POPT_CFG', self.cfg),
                         patch('gui.settings.guiNotifySettings._ask_status', lambda win: None)]
        for p in self._patches:
            p.start()
        self.notebook = ttk.Notebook(self.root)
        self.tab = self.make()

    def make(self):
        from gui.settings.guiNotifySettings import NotifySettings
        tab = NotifySettings(self.notebook, None)
        self.notebook.add(tab, text='Notify')
        self.notebook.pack()
        self.root.update()
        return tab

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def test_traces_go_with_the_tab(self):
        """ B-0369: the tab's variable traces are removed when it is destroyed (else it stays in memory) """
        names = ('window_s', 'chat_ids', 'pr_call', 'report_topic', 'report_dist')
        variables = [self.tab._vars[n] for n in names]
        self.assertTrue(all(v.trace_info() for v in variables))
        self.tab.destroy()
        self.root.update()
        self.assertEqual([v.trace_info() for v in variables], [[]] * len(names))

    def test_no_changes_and_nothing_saved(self):
        self.assertFalse(self.tab.has_changes())
        self.assertFalse(self.tab.save_config())

    def test_test_button_locked_without_hub(self):
        self.assertIn('disabled', self.tab._test_btn.state())
        self.assertEqual(self.tab._test_hint.cget('text'), self.tab._get('notify_test_no_hub'))

    def test_test_button_locked_until_saved(self):
        sent = []

        status = {'hub': True, 'problems': {}, 'sent': 0, 'failed': 0, 'queued': 0}

        def ask_test(win, done):                            # the core's notify.test (fake, no hub, no sending)
            sent.append(1)
            done(True, '', {'ok': True, 'error': '', 'wait_s': 0})
            return 7, ''
        with patch('gui.settings.guiNotifySettings._ask_status', lambda win: status), \
                patch('gui.settings.guiNotifySettings._ask_test', ask_test):
            self.tab._vars['enabled'].set(True)
            self.tab._changed()
            self.assertIn('disabled', self.tab._test_btn.state())
            self.tab._send_test()
            self.assertEqual(sent, [])
            self.assertTrue(self.tab.save_config())
            self.assertNotIn('disabled', self.tab._test_btn.state())
            self.tab._send_test()
            self.assertEqual(sent, [1])
        self.assertTrue(self.cfg.get_notify_cfg()['enabled'])

    def test_test_answer_hints(self):
        """ R61: the answer of notify.test - queued, wait (the core's gap), failed; counter-check: no chain """
        status = {'hub': True, 'problems': {}, 'sent': 0, 'failed': 0, 'queued': 0}
        answers = [{'ok': False, 'error': 'wait', 'wait_s': 12}, {'ok': False, 'error': 'failed', 'wait_s': 0}]

        def ask_test(win, done):
            done(True, '', answers.pop(0))
            return 7, ''
        with patch('gui.settings.guiNotifySettings._ask_status', lambda win: status), \
                patch('gui.settings.guiNotifySettings._ask_test', ask_test):
            self.tab._refresh_test()
            self.tab._send_test()
            self.assertEqual(self.tab._test_hint.cget('text'), self.tab._get('notify_test_wait').format(12))
            self.assertIsNone(self.tab._poll_id)                # no state chain for a test that did not go out
            self.tab._send_test()
            self.assertEqual(self.tab._test_hint.cget('text'), self.tab._get('notify_test_failed'))
        self.assertEqual(nm.test_answer(False, None), ('notify_test_failed', ()))
        self.assertEqual(nm.test_answer(False, {'error': 'no_hub'}), ('notify_test_no_hub', ()))
        self.assertEqual(nm.test_answer(True, {'ok': True}), ('notify_test_sent', ()))

    def test_telegram_details_ask(self):
        var = self.tab._vars[('telegram', 'details')]
        var.set(True)
        with patch('gui.settings.guiNotifySettings.messagebox.askyesno', return_value=False) as ask:
            self.tab._on_target('telegram', 'details')
        ask.assert_called_once()
        self.assertFalse(var.get())
        self.tab._vars[('log', 'details')].set(False)
        with patch('gui.settings.guiNotifySettings.messagebox.askyesno') as ask:
            self.tab._on_target('log', 'details')
        ask.assert_not_called()

    def test_token_is_never_shown(self):
        with patch('gui.settings.guiNotifySettings.ask_string', return_value=TOKEN) as ask:
            self.tab._change_token()
        self.assertEqual(ask.call_args.kwargs.get('show'), '*')
        self.assertTrue(self.tab.has_changes())
        self.tab._vars[('telegram', 'enabled')].set(True)
        self.tab._vars['chat_ids'].set('1001')
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg.get_notify_cfg()['targets']['telegram']['token'], TOKEN)
        self.assertFalse(self.tab.has_changes())
        texts = []

        def walk(widget):
            for child in widget.winfo_children():
                try:
                    texts.append(str(child.cget('text')))
                except Exception:
                    pass
                walk(child)
        walk(self.tab)
        self.assertNotIn(TOKEN, '\n'.join(texts))
        self.assertIn(self.tab._get('notify_token_set'), texts)

    def test_pr_mail_and_popup_columns(self):
        for name in ('pr_mail', 'popup'):
            self.assertIn((name, 'enabled'), self.tab._vars)
        with patch('gui.settings.guiNotifySettings.messagebox.askyesno', return_value=True) as ask:
            self.tab._vars[('pr_mail', 'details')].set(True)
            self.tab._on_target('pr_mail', 'details')
        ask.assert_called_once()                                # a mail may leave the station
        self.tab._vars[('pr_mail', 'details')].set(False)
        self.tab._vars['pr_call'].set('nonsense call')
        self.assertFalse(self.tab.save_config())
        self.assertEqual([k for _p, k, _a in self.tab.errors], ['notify_err_call'])
        self.tab._vars['pr_call'].set('md2xyz')
        self.tab._vars[('pr_mail', 'enabled')].set(True)
        self.tab._vars[('popup', 'enabled')].set(True)
        self.assertTrue(self.tab.save_config())
        targets = self.cfg.get_notify_cfg()['targets']
        self.assertEqual((targets['pr_mail']['call'], targets['pr_mail']['enabled']), ('MD2XYZ', True))
        self.assertTrue(targets['popup']['enabled'])
        self.assertFalse(self.tab.has_changes())

    def test_same_token_again_is_no_change(self):
        cfg = self.cfg.get_notify_cfg()
        cfg['targets']['telegram'] = {'enabled': True, 'token': TOKEN, 'chat_ids': [1001]}
        self.cfg.set_notify_cfg(cfg)
        self.notebook.forget(self.tab)
        self.tab.destroy()
        self.tab = self.make()
        with patch('gui.settings.guiNotifySettings.ask_string', return_value=TOKEN):
            self.tab._change_token()
        self.assertTrue(self.tab.has_changes())
        self.assertFalse(self.tab.save_config())
        self.assertEqual(self.tab.errors, [])
        self.assertFalse(self.tab.has_changes())                # review SOLL 2
        self.assertEqual(self.tab._token_label.cget('text'), self.tab._get('notify_token_set'))

    def test_status_query_is_cancelled(self):
        polls = []

        def ask_status(win):
            polls.append(1)
            return {'hub': True, 'problems': {}, 'sent': 0, 'failed': 0, 'queued': 0}

        def ask_test(win, done):
            done(True, '', {'ok': True, 'error': '', 'wait_s': 0})
            return 7, ''
        with patch('gui.settings.guiNotifySettings._ask_status', ask_status), \
                patch('gui.settings.guiNotifySettings._ask_test', ask_test), \
                patch('gui.settings.guiNotifySettings.STATUS_POLL_MS', 1):
            self.tab._send_test()
            first = self.tab._poll_id
            self.tab._send_test()                               # second click: the first chain is cancelled
            self.assertNotEqual(self.tab._poll_id, first)
            self.assertNotIn(first, self.root.tk.call('after', 'info'))
            polls.clear()
            self.tab.destroy()                                  # review SOLL 1: no call on a dead widget
            self.root.after(20)
            self.root.update()
        self.assertEqual(polls, [])
        self.assertIsNone(self.tab._poll_id)

    def test_report_frame(self):
        self.assertFalse(self.tab._vars['report_on'].get())
        self.tab._vars['report_on'].set(True)
        self.tab._vars['report_topic'].set('stat')
        self.tab._note.insert('1.0', 'Port 1 im Dezember aus')
        self.root.update()
        self.assertTrue(self.tab.has_changes())
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg.get_notify_cfg()['status_report'],
                         {'enabled': True, 'topic': 'STAT', 'note': 'Port 1 im Dezember aus', 'dist': '', 'interval': 'monthly'})
        self.assertEqual(self.tab._vars['report_topic'].get(), 'STAT')
        self.assertFalse(self.tab.has_changes())
        self.tab._vars['report_topic'].set('A B')
        self.assertFalse(self.tab.save_config())
        self.assertEqual([k for _p, k, _a in self.tab.errors], ['notify_err_topic'])

    def test_report_distributor_asks(self):
        self.tab._vars['report_dist'].set('dl')
        with patch('gui.settings.guiNotifySettings.messagebox.askyesno', return_value=False) as ask:
            self.assertFalse(self.tab.save_config())
        ask.assert_called_once()
        self.assertIn('DL', ask.call_args[0][1])
        self.assertEqual(self.tab._vars['report_dist'].get(), '')          # declined: back to local
        self.assertEqual(self.cfg.get_notify_cfg()['status_report']['dist'], '')
        self.tab._vars['report_dist'].set('dl')
        with patch('gui.settings.guiNotifySettings.messagebox.askyesno', return_value=True):
            self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg.get_notify_cfg()['status_report']['dist'], 'DL')
        self.assertEqual(self.tab._vars['report_dist'].get(), 'DL')
        self.assertFalse(self.tab.has_changes())

    def _query_then(self, answer, asked):
        """ core_link.query_then of the page: the core's answer comes later, done() is kept """
        def fake(win, name, done, **args):
            asked.append((name, args))
            self._done = lambda: done(True, '', answer)
            return 7
        return fake

    def test_report_preview(self):
        asked = []
        self.tab._note.insert('1.0', 'Hallo')
        self.tab._vars['report_dist'].set('dl')
        answer = {'ok': True, 'subject': 'PoPT status MD1ABC 2026-11', 'text': 'line 1\nline 2\n', 'cut': False,
                  'error': ''}
        with patch('gui.settings.guiNotifySettings.core_link.query_then', self._query_then(answer, asked)):
            self.tab._preview()
            self.assertIn('disabled', self.tab._preview_btn.state())
            self.tab._preview()                                 # one at a time
            self._done()
        win = self.tab._preview_win
        self.assertEqual(asked, [('notify.report_preview', {'note': 'Hallo', 'dist': 'dl', 'interval': 'monthly'})])
        self.assertEqual(win.text.get('1.0', 'end-1c'), 'line 1\nline 2\n')
        self.assertEqual(str(win.text.cget('state')), 'disabled')
        self.assertEqual(win.subject.cget('text'), 'PoPT status MD1ABC 2026-11')
        self.assertNotIn('disabled', self.tab._preview_btn.state())

    def test_report_preview_without_core(self):
        with patch('gui.settings.guiNotifySettings.core_link.query_then', return_value=0), \
                patch('gui.settings.guiNotifySettings.messagebox.showinfo') as info:
            self.tab._preview()
        self.assertIn(self.tab._get('notify_report_no_core'), info.call_args[0])
        self.assertIsNone(self.tab._preview_win)
        self.assertNotIn('disabled', self.tab._preview_btn.state())
        # the core answers but has no report job / the build failed
        for error, key in (('no_job', 'notify_report_no_core'), ('failed', 'notify_report_failed')):
            answer = {'ok': False, 'subject': '', 'text': '', 'cut': False, 'error': error}
            with patch('gui.settings.guiNotifySettings.core_link.query_then', self._query_then(answer, [])), \
                    patch('gui.settings.guiNotifySettings.messagebox.showinfo') as info:
                self.tab._preview()
                self._done()
            self.assertIn(self.tab._get(key), info.call_args[0])
        self.assertIsNone(self.tab._preview_win)

    def test_errors_are_shown_and_nothing_saved(self):
        self.tab._vars['window_s'].set('1')
        self.assertFalse(self.tab.save_config())
        self.assertIn('5', self.tab._error_label.cget('text'))
        self.assertEqual(self.cfg.get_notify_cfg()['window_s'], 60)


if __name__ == '__main__':
    unittest.main()


class TestPopupWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from core.notify import popup
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.popup = popup
        popup.reset()
        popup.set_gui_app(True)
        from gui import guiNotifyPopup
        self.gp = guiNotifyPopup
        guiNotifyPopup._win = None
        guiNotifyPopup._busy.update(job=0, ticks=0)

        def call_result(win, name, done, **args):           # R62b: the core's notify.popup_take, run here
            from core.notify import notify_ui_port
            done(True, '', getattr(notify_ui_port, '_popup_take')(None))
            return 7, ''
        p = patch.object(guiNotifyPopup.core_link, 'call_result', call_result)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.popup.reset()
        self.gp._win = None
        self.root.destroy()

    def test_collect_ok_all_ok(self):
        self.gp.tasker(self.root)                               # nothing waiting: no window
        self.assertIsNone(self.gp.current())
        for n in range(3):
            self.popup.put(f'Port {n} is not running', now=float(n))
        self.gp.tasker(self.root)
        win = self.gp.current()
        self.root.update()
        self.assertEqual(len(win.rows()), 3)
        self.assertNotEqual(win.grab_current(), win)            # not modal
        self.popup.put('PoPT MD1ABC stopped')
        self.gp.tasker(self.root)
        self.assertIs(self.gp.current(), win)                   # one window collects
        self.assertEqual(len(win.rows()), 4)
        win._lb.selection_clear(0, 'end')
        win._lb.selection_set(1)
        win.ack()
        self.assertEqual([r.split('  ', 1)[1] for r in win.rows()],
                         ['Port 0 is not running', 'Port 2 is not running', 'PoPT MD1ABC stopped'])
        win._minimise()                                         # window manager close: messages stay
        self.root.update()
        self.assertTrue(win.winfo_exists())
        win.ack_all()
        self.assertFalse(win.winfo_exists())
        self.popup.put('again')
        self.gp.tasker(self.root)
        self.assertIsNot(self.gp.current(), win)
        self.assertEqual(len(self.gp.current().rows()), 1)

    def test_selection_stays_on_new_message(self):
        for text in ('one', 'two', 'three'):
            self.popup.put(text)
        self.gp.tasker(self.root)
        win = self.gp.current()
        self.assertEqual(win.detail(), 'three')                 # a new window shows the newest
        win._lb.selection_clear(0, 'end')
        win._lb.selection_set(1)
        win._show_detail()
        self.popup.put('four')
        self.gp.tasker(self.root)
        self.assertEqual(win._lb.curselection(), (1,))          # review SOLL 1: OK hits what is read
        self.assertEqual(win.detail(), 'two')
        win.ack()
        self.assertEqual([r.split('  ', 1)[1] for r in win.rows()], ['one', 'three', 'four'])

    def test_detail_box_fixed_and_themed(self):
        self.popup.put('\n'.join(f'line {n}' for n in range(20)))
        self.gp.tasker(self.root)
        win = self.gp.current()
        self.assertEqual(int(win._detail.cget('height')), self.gp.DETAIL_LINES)   # SOLL 2
        self.assertTrue(win.detail().startswith('line 0\nline 1'))
        from gui.routing.common import theme_background
        self.assertEqual(str(win._lb.cget('background')), theme_background(win))   # SOLL 3
        self.assertEqual(str(win._detail.cget('state')), 'disabled')

    def test_last_ok_closes(self):
        self.popup.put('one')
        self.gp.tasker(self.root)
        win = self.gp.current()
        win.ack()
        self.assertFalse(win.winfo_exists())
