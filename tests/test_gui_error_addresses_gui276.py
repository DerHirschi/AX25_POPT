"""
KOORDINATION>GUI-276 / CORE-216 (user decision 29.12.): the switch gui.error_addresses_plain "addresses in error
texts" on the page Settings > Remote GUI - on by default (IP addresses and host names in the remote GUI's error texts
plain, also without TLS), off: '***' there; only exactly False is off (as the core reads it, a missing key is on);
audited as gui_switch when changed locally; changeable in a --remote window too (the core asks REMOTE_SYSTEM); in
the row of step_up (no row of its own: one made the page 10 px too high in Dutch), the page fits (11 languages,
wider fonts).
Addresses RFC 1918 / loopback.
"""
import unittest
from unittest.mock import patch

from cfg.web_cfg import GUI_AREA, getNew_web_cfg
from gui.settings import remote_gui_model as rm
from settings_fit_base import THEMES, PageFitTest, all_langs

KEY = 'error_addresses_plain'


class Model(unittest.TestCase):
    def test_on_by_default_and_when_missing(self):
        self.assertIs(rm.form_from_cfg(getNew_web_cfg())[KEY], True)
        self.assertIs(rm.form_from_cfg({})[KEY], True)                       # no area at all
        with patch.object(rm, 'area_of', return_value={}):                  # an older core's defaults
            self.assertIs(rm.form_from_cfg({})[KEY], True)
        with patch.object(rm, 'area_of', return_value={KEY: False}):
            self.assertIs(rm.form_from_cfg({})[KEY], False)

    def test_switch_off_is_saved_and_audited(self):
        old = getNew_web_cfg()
        new, errors = rm.collect(old, dict(rm.form_from_cfg(old), **{KEY: False}))
        self.assertEqual(errors, [])
        self.assertIs(new[GUI_AREA][KEY], False)
        self.assertIn(KEY, rm.SWITCHES)
        self.assertIn((KEY, 'on', 'off'), rm.switch_changes(old, new))

    def test_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for key in ('rgui_f_err_addr', 'rgui_tip_err_addr'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            with self.subTest(key=key):
                self.assertTrue(all(t and t != key for t in texts))
                self.assertEqual(len(set(texts)), 11)
        for lang in range(11):              # the tooltip names the switch it needs by its label
            self.assertIn(get_strTab('rgui_f_remote_system', lang), get_strTab('rgui_tip_err_addr', lang))


def make_on(page):
    page._vars['enabled'].set(True)
    page._vars['host'].set('0.0.0.0')
    page._vars['step_up'].set(True)
    page._vars['remote_system'].set(True)
    page._vars['secrets_plain'].set(True)
    page._vars[KEY].set(True)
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

    def test_in_the_row_of_enabled_with_its_tooltip(self):
        page = self.build_page()
        box = page._widgets[KEY]
        self.assertIs(box.master, page._widgets['enabled'].master)          # no row of its own (GUI-280)
        self.assertIs(page._vars[KEY].get(), True)
        tips = [t.text for t in page._tooltips if getattr(t, '_widget', None) is box]
        self.assertEqual(tips, [page._get('rgui_tip_err_addr')])

    def test_changeable_in_a_remote_window(self):
        page = self.build_page(remote=True)
        self.assertNotIn('disabled', page._widgets[KEY].state())
        self.assertIn('disabled', page._widgets['secrets_plain'].state())     # counter-check: that one stays local

    def test_fits_every_language(self):
        with patch('web.service.get_web_service', return_value=None):
            self.assertEqual(self.misfits(self.page(), prepare=make_on, langs=all_langs(), themes=THEMES), [])

    def test_fits_wider_fonts(self):
        with patch('web.service.get_web_service', return_value=None):
            self.assertFitsWiderFonts(self.page(), prepare=make_on, langs=all_langs(), themes=THEMES)


if __name__ == '__main__':
    unittest.main()
