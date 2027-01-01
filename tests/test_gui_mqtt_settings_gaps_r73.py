"""
GUI-2>KOORDINATION-246 (GUI gap audit R72), DEV-Web's part for MQTT:
- R5: in the remote GUI the page says that broker, TLS and access need step-up and the CA file system access; the
  tooltip of the CA file says it too. At the PoPT computer neither.
- H3: user, password and discovery prefix have a tooltip.
- H2: the help mqtt explains the per-pin fields of Remote GPIO (MQTT read / switch / at most / name).
The page fits without a scroll bar in every language and theme, also with wider fonts, local and remote.
"""
import os
import unittest

from fnc.str_fnc import get_strTab
from settings_fit_base import THEMES, PageFitTest, all_langs
from fit_rest import Tracker

TRACK = Tracker('Settings > MQTT with the paho notice (R83)')

LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
HERE = os.path.dirname(os.path.abspath(__file__))
NEW_KEYS = ('mqtt_s_remote_net', 'mqtt_s_tls_ca_remote', 'mqtt_s_user_help', 'mqtt_s_mqtt_pass_help',
            'mqtt_s_discovery_prefix_help')


class Texts(unittest.TestCase):
    def test_eleven_languages(self):
        for key in NEW_KEYS:
            texts = [get_strTab(key, lang) for lang in range(len(LANGS))]
            with self.subTest(key=key):
                self.assertNotIn(key, texts)
                self.assertEqual(len(set(texts[1:])), len(LANGS) - 1)       # en and the 9 others all own

    def test_help_explains_the_pin_fields(self):
        for i, lang in enumerate(LANGS):
            with open(os.path.join(HERE, '..', 'data', 'help', lang, 'topics', 'mqtt.txt'), encoding='utf-8') as fh:
                text = ' '.join(fh.read().split())
            for key in ('rg_s_mqtt_read', 'rg_s_mqtt_switch', 'rg_s_mqtt_max', 'rg_s_mqtt_name'):
                with self.subTest(lang=lang, key=key):
                    self.assertIn(get_strTab(key, i), text)


LONG_PIP = "/opt/popt-station-name/app/venv/bin/python -m pip install 'paho-mqtt>=2.1,<2.2'"


def _page(remote, paho='no_paho'):
    """ R83: the paho notice shown (the longest case: missing, a long service path) - the page fits with it """
    from gui.settings.guiMqttSettings import MqttSettings

    class Page(MqttSettings):
        def _is_remote(self):
            return remote

        def _ask_paho(self):
            self._paho_answer(True, '', {'paho': paho, 'pip': LONG_PIP})
    return Page


def _tips(page):
    return {str(t._widget): t.text for t in page._tooltips}


class Page(PageFitTest):
    @classmethod
    def tearDownClass(cls):
        TRACK.report()
        super().tearDownClass()

    def build_one(self, remote):
        _top, page = self.build(_page(remote), 1200, 660)
        return page

    def test_remote_says_step_up_and_ca_file(self):
        page = self.build_one(True)
        self.assertIn(page._get('mqtt_s_remote_net'), page._remote_label.cget('text'))
        self.assertIn(page._get('mqtt_s_tls_ca_remote'), _tips(page)[str(page._widgets['tls_ca'])])
        local = self.build_one(False)
        self.assertNotIn(local._get('mqtt_s_tls_ca_remote'), _tips(local)[str(local._widgets['tls_ca'])])
        self.assertFalse(local._remote_label.winfo_ismapped())

    def test_tooltips_of_user_password_prefix(self):
        page = self.build_one(False)
        tips = set(_tips(page).values())
        for key in ('mqtt_s_user_help', 'mqtt_s_mqtt_pass_help', 'mqtt_s_discovery_prefix_help'):
            with self.subTest(key=key):
                self.assertIn(page._get(key), tips)

    def test_fits_every_language(self):
        for remote in (False, True):
            with self.subTest(remote=remote):
                self.assertEqual(self.misfits(_page(remote), langs=all_langs(), themes=THEMES), [])

    def test_fits_wider_fonts(self):
        for remote in (False, True):
            with self.subTest(remote=remote):
                self.assertFitsWiderFonts(_page(remote), langs=all_langs(), themes=THEMES)

    def test_fits_with_the_old_paho_text(self):
        """ R83: the longer of the two notices (paho too old); the tightest rest goes to the log (FIT-REST) """
        from tkinter import ttk

        def measured(page):
            top = page.winfo_toplevel()
            top.update()
            TRACK.add((ttk.Style(page).theme_use(), page._lang, top.winfo_width()), top)
        self.assertFitsWiderFonts(_page(True, 'paho_old'), prepare=measured, langs=all_langs(), themes=THEMES)
        self.assertGreaterEqual(len(TRACK.rows), len(all_langs()))


if __name__ == '__main__':
    unittest.main()
