"""
N199 (SECURITY>KOORDINATION-594 SOLL A, C): the page 'Remote GUI' with another address and no TLS.
- no error any more (the save is not refused): a red warning instead of the start hint (rgui_hint_plain, '▲');
- the short lines under step-up and remote_system turn red: 'without TLS: password and contents in clear text'
  (in their place, no new row) and back when TLS is given or the address is loopback;
- the page fits in every language and theme in this state, also with fonts 10 % wider (no scroll bar).
"""
import unittest
from unittest.mock import patch

from cfg.web_cfg import getNew_web_cfg
from gui.settings import remote_gui_model as rm
from settings_fit_base import THEMES, PageFitTest, all_langs


def form(**kw):
    out = rm.form_from_cfg(getNew_web_cfg())
    out.update(enabled=True, host='0.0.0.0', tls_cert='', tls_key='')
    out.update(kw)
    return out


class Model(unittest.TestCase):
    def test_plain_is_no_error(self):
        f = form()
        self.assertTrue(rm.plain(f))
        self.assertFalse(rm.needs_tls(f))
        _new, errors = rm.collect(getNew_web_cfg(), f)
        self.assertNotIn('rgui_err_needs_tls', [e[1] for e in errors])
        self.assertEqual(rm.start_hint(f), ('alert', 'rgui_hint_plain'))

    def test_tls_or_loopback_is_not_plain(self):
        self.assertFalse(rm.plain(form(tls_cert='/c.pem', tls_key='/k.pem')))
        self.assertFalse(rm.plain(form(host='127.0.0.1')))
        self.assertFalse(rm.plain(form(enabled=False)))
        self.assertEqual(rm.start_hint(form(host='127.0.0.1')), ('up', 'rgui_hint_local'))

    def test_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for key in ('rgui_hint_plain', 'rgui_tip_plain', 'rgui_short_plain'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            with self.subTest(key=key):
                self.assertTrue(all(t and t != key for t in texts))
                self.assertEqual(len(set(texts)), 11)


def make_plain(page):
    page._vars['enabled'].set(True)
    page._vars['host'].set('0.0.0.0')
    page._vars['step_up'].set(True)
    page._vars['remote_system'].set(True)
    page._update_hints()


class Page(PageFitTest):
    def page(self):
        from gui.settings.guiRemoteGuiSettings import RemoteGuiSettings
        return RemoteGuiSettings

    def test_red_lines_and_back(self):
        from gui.settings import guiRemoteGuiSettings as G
        with patch('web.service.get_web_service', return_value=None):
            _top, page = self.build(self.page(), 1064, 610)
        make_plain(page)
        self.assertTrue(page._start.cget('text').startswith('▲ '))
        tips = [t for t in page._tooltips if getattr(t, '_widget', None) is page._start]
        self.assertEqual([t.text for t in tips], [page._get('rgui_tip_plain')])     # SOLL A in full
        self.assertEqual(set(page._hints), {'step_up', 'remote_system'})
        for label in page._hints.values():
            self.assertEqual(label.cget('text'), page._get(G.PLAIN_HINT_KEY))
            self.assertTrue(str(label.cget('foreground')))
        page._vars['host'].set('127.0.0.1')
        page._update_hints()
        self.assertEqual(page._hints['step_up'].cget('text'), page._get('rgui_short_step_up'))
        self.assertEqual(str(page._hints['step_up'].cget('foreground')), '')

    def test_fits_every_language(self):
        with patch('web.service.get_web_service', return_value=None):
            self.assertEqual(self.misfits(self.page(), prepare=make_plain, langs=all_langs(), themes=THEMES), [])

    def test_fits_wider_fonts(self):
        with patch('web.service.get_web_service', return_value=None):
            self.assertFitsWiderFonts(self.page(), prepare=make_plain, langs=all_langs(), themes=THEMES)


if __name__ == '__main__':
    unittest.main()
