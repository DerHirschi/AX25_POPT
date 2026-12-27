"""
N201 (user decision): the switch gui.secrets_plain "show secrets without TLS", off by default.
- off: a listener outside loopback without TLS (N199) refuses every reveal (secret_read) with a clear text;
- on: as with TLS (the core's gate decides), every reveal is audited 'secret_plain' with tls=False;
- only the local sysop switches it: from the net neither on nor off (net_admin.gui_change), an import keeps the
  local value, in a --remote window the box is grey; switching it on on the page is asked first;
- on the remote GUI page in the row of remote_system (no new row), a red line when on; the page fits (11 languages).
Addresses RFC 1918 / loopback, port 10093.
"""
import copy
import unittest
from unittest import mock
from unittest.mock import patch

import test_gui_listener_lan_plain_n199 as N
from cfg.web_cfg import GUI_AREA, getNew_web_area_cfg, getNew_web_cfg, normalize_web_area_cfg
from gui.settings import remote_gui_model as rm
from settings_fit_base import THEMES, PageFitTest, all_langs


class Config(unittest.TestCase):
    def test_default_off_and_only_a_bool(self):
        self.assertIs(getNew_web_area_cfg(GUI_AREA)['secrets_plain'], False)
        for value, want in ((True, True), (False, False), (1, False), ('yes', False), (None, False)):
            with self.subTest(value=value):
                self.assertIs(normalize_web_area_cfg(GUI_AREA, {'secrets_plain': value})['secrets_plain'], want)

    def test_listener_reads_the_switch_live(self):
        from web import gui_listener as gl
        for gui, want in (({'secrets_plain': True}, True), ({'secrets_plain': 1}, False), ({}, False),
                          ('broken', False)):
            with self.subTest(gui=gui), patch('cfg.popt_config.POPT_CFG.get_web_cfg', return_value={'gui': gui}):
                self.assertIs(gl.secrets_plain_on(), want)
        with patch('cfg.popt_config.POPT_CFG.get_web_cfg', side_effect=RuntimeError('x')):
            self.assertIs(gl.secrets_plain_on(), False)

    def test_the_listener_gives_the_api_the_switch(self):
        from web import gui_listener as gl
        listener = gl.GuiListener(dict(getNew_web_area_cfg(GUI_AREA), host='0.0.0.0', port=10093), core=object())
        self.assertIs(listener.api.secrets_plain, gl.secrets_plain_on)

    def test_from_the_net_neither_on_nor_off(self):
        from core.ui_port import net_admin
        off = getNew_web_area_cfg(GUI_AREA)
        on = dict(off, secrets_plain=True)
        self.assertTrue(net_admin.gui_change(off, on))
        self.assertTrue(net_admin.gui_change(on, off))
        self.assertEqual(net_admin.gui_change(on, dict(on, enabled=False)), '')     # counter-check: off stays open

    def test_an_import_keeps_the_local_value(self):
        from cfg import cfg_transfer as T
        from cfg.popt_config import Main_CFG
        from cfg_tmpdir import TmpDataDirMixin

        class Imp(TmpDataDirMixin, unittest.TestCase):
            def runTest(inner):
                cfg = Main_CFG()
                web = cfg.get_web_cfg()
                web[GUI_AREA] = normalize_web_area_cfg(GUI_AREA, {})
                cfg.set_web_cfg(web)
                doc = T.build_export(cfg, sections=['web'], strip_addresses=False)
                doc['sections']['web']['web'][GUI_AREA]['secrets_plain'] = True
                self.assertIn('web.gui.secrets_plain', T.preview_import(cfg, doc)['web']['kept_local'])
                T.apply_import(cfg, doc, backup=False)
                self.assertIs(cfg.get_web_cfg()[GUI_AREA]['secrets_plain'], False)
        result = unittest.TestResult()
        Imp().run(result)
        self.assertEqual(result.errors + result.failures, [])


class Reveal(N.PlainLan):
    """ the listener on 0.0.0.0 without TLS (N199); the switch as the api reads it """
    def reveal(self):
        c = self.conn()
        a = self.ok_login(c)
        return self.send(c, 'POST', '/gui/v1/query', {'name': 'channels', 'reveal': True}, a['token'])

    def audits(self, action):
        return [x for x in self.sec.calls if x[0] == 'audit' and x[2] == action]

    def test_off_refuses(self):
        for switch in (lambda: False, lambda: 1, 'yes', mock.Mock(side_effect=RuntimeError('x'))):
            with self.subTest(switch=switch):
                self.listener.api.secrets_plain = switch
                status, answer, _ = self.reveal()
                self.assertEqual(status, 403, answer)
                self.assertIn('TLS', answer['msg'])
        self.assertFalse(self.audits('secret_plain'))

    def test_on_as_with_tls_and_audited(self):
        self.listener.api.secrets_plain = lambda: True
        for _ in range(2):
            status, answer, _ = self.reveal()
            self.assertNotIn('only over TLS', str(answer))
        lines = self.audits('secret_plain')
        self.assertEqual([(x[5]['tls'], x[5]['name'], x[5]['asked']) for x in lines], [(False, 'channels', True)] * 2)
        self.assertFalse(self.audits('secret_refused'))


class LoopbackUnchanged(N.LoopbackPlain):
    def test_switch_not_needed_and_no_audit(self):
        c = self.conn()
        a = self.ok_login(c)
        self.send(c, 'POST', '/gui/v1/query', {'name': 'channels', 'reveal': True}, a['token'])
        self.assertFalse([x for x in self.sec.calls if x[0] == 'audit' and x[2] in ('secret_plain', 'secret_refused')])


class Model(unittest.TestCase):
    def test_collect_and_switch_on(self):
        old = getNew_web_cfg()
        form = rm.form_from_cfg(old)
        self.assertIs(form['secrets_plain'], False)
        new, errors = rm.collect(old, dict(form, secrets_plain=True))
        self.assertEqual(errors, [])
        self.assertIs(rm.area_of(new)['secrets_plain'], True)
        self.assertTrue(rm.secrets_plain_on(old, new))
        self.assertFalse(rm.secrets_plain_on(new, new))
        self.assertIn(('secrets_plain', 'off', 'on'), rm.switch_changes(old, new))

    def test_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for key in ('rgui_f_secrets_plain', 'rgui_short_secrets_plain', 'rgui_hint_secrets_plain',
                    'rgui_confirm_sp_title', 'rgui_confirm_secrets_plain'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            with self.subTest(key=key):
                self.assertTrue(all(t and t != key for t in texts))
                self.assertEqual(len(set(texts)), 11)

    def test_old_keys_gone(self):
        from cfg import string_tab_mon as S
        tables = [v for v in vars(S).values() if isinstance(v, dict)]
        for key in ('rgui_hint_needs_tls', 'rgui_err_needs_tls'):
            self.assertFalse([t for t in tables if key in t], key)


def make_on(page):
    page._vars['enabled'].set(True)
    page._vars['host'].set('0.0.0.0')
    page._vars['step_up'].set(True)
    page._vars['remote_system'].set(True)
    page._vars['secrets_plain'].set(True)
    page._update_hints()


class Page(PageFitTest):
    def page(self):
        from gui.settings.guiRemoteGuiSettings import RemoteGuiSettings
        return RemoteGuiSettings

    def build_page(self, remote=False):
        with patch('web.service.get_web_service', return_value=None), \
                patch('gui.settings.remote_fields.remote', return_value=remote):
            _top, page = self.build(self.page(), 1064, 610)
        return page

    def test_in_the_row_of_remote_system_red_when_on(self):
        page = self.build_page()
        box = page._widgets['secrets_plain']
        self.assertIs(box.master, page._widgets['remote_system'].master)    # no row of its own
        self.assertNotIn('disabled', box.state())
        make_on(page)
        self.assertEqual(page._hints['remote_system'].cget('text'), page._get('rgui_short_secrets_plain'))
        self.assertTrue(str(page._hints['remote_system'].cget('foreground')))
        self.assertEqual(page._hints['step_up'].cget('text'), page._get('rgui_short_plain'))     # N199 stays
        page._vars['secrets_plain'].set(False)
        page._vars['host'].set('127.0.0.1')
        page._update_hints()
        self.assertEqual(page._hints['remote_system'].cget('text'), page._get('rgui_short_remote_system'))
        tips = [t.text for t in page._tooltips if getattr(t, '_widget', None) is box]
        self.assertEqual(tips, [page._get('rgui_hint_secrets_plain')])

    def test_grey_in_a_remote_window(self):
        page = self.build_page(remote=True)
        self.assertIn('disabled', page._widgets['secrets_plain'].state())
        self.assertNotIn('disabled', page._widgets['remote_system'].state())     # counter-check

    def test_switch_on_is_asked_first(self):
        page = self.build_page()
        old = getNew_web_cfg()
        new, _errors = rm.collect(old, dict(rm.form_from_cfg(old), secrets_plain=True))
        with patch('gui.settings.guiRemoteGuiSettings.messagebox.askyesno', return_value=False) as ask:
            self.assertFalse(page._confirmed(old, new))
        self.assertEqual(ask.call_args[0][1], page._get('rgui_confirm_secrets_plain'))
        with patch('gui.settings.guiRemoteGuiSettings.messagebox.askyesno', return_value=True):
            self.assertTrue(page._confirmed(old, new))
        with patch('gui.settings.guiRemoteGuiSettings.messagebox.askyesno') as ask:     # switching off: no question
            self.assertTrue(page._confirmed(new, copy.deepcopy(old)))
        ask.assert_not_called()

    def test_fits_every_language(self):
        with patch('web.service.get_web_service', return_value=None):
            self.assertEqual(self.misfits(self.page(), prepare=make_on, langs=all_langs(), themes=THEMES), [])

    def test_fits_wider_fonts(self):
        with patch('web.service.get_web_service', return_value=None):
            self.assertFitsWiderFonts(self.page(), prepare=make_on, langs=all_langs(), themes=THEMES)


if __name__ == '__main__':
    unittest.main()
