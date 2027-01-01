"""
PRIO 100 D (berichte/PLAN_P100_W2W3_R83.md): the help sysweb in 11 languages follows W2/W3.

- every language names the switch web.sys.net, its three stages and behind_proxy with the labels the settings page
  shows (the schema for DE/EN, cfg/string_tab_web_schema_tr for the others), says https / 403 for the proxy and the
  button of the remote GUI files (W3-1);
- no language says any more that it runs on this computer only without the switch, nor that the settings only
  narrow the access (W2-4 ended "only narrower").
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest

from test_help_sysweb_r78 import LANGS, _flat, _text

NARROWER = ('nur enger', 'only narrows', 'alleen strenger', 'only narrower')
# (DE, EN) of the settings page (cfg/schema/web.py web.sys.net with its choices, web.sys.behind_proxy)
LABELS = (('Aus dem Netz', 'From the network'), ('Aus (nur dieser Rechner)', 'Off (this computer only)'),
          ('Heimnetz (private Adressen)', 'Home network (private addresses)'),
          ('Auch öffentliche Adressen', 'Public addresses too'), ('Hinter Reverse-Proxy', 'Behind reverse proxy'))


def _label(pair, lang_index):
    from cfg.string_tab_web_schema_tr import text
    return text(pair, lang_index)


def _gui_files(lang_index):
    from fnc.str_fnc import get_strTab
    return get_strTab('web_sys_tls_from_gui', lang_index)


class TestSysWebHelpW3(unittest.TestCase):
    def test_every_language_names_the_net_stages_and_the_proxy(self):
        for n, lang in enumerate(LANGS):
            text = _flat(_text(lang, 'sysweb'))
            with self.subTest(lang=lang):
                for pair in LABELS:
                    self.assertIn(_label(pair, n), text, pair)
                self.assertIn(_gui_files(n), text)
                self.assertIn('https', text)
                self.assertIn('403', text)
                self.assertIn('***', text)

    def test_counter_no_only_narrower(self):
        for lang in LANGS:
            text = _flat(_text(lang, 'sysweb')).lower()
            with self.subTest(lang=lang):
                for word in NARROWER:
                    self.assertNotIn(word, text)

    def test_the_labels_are_those_of_the_page(self):
        from cfg import cfg_schema
        for n in (0, 1):
            items = {i['path']: i for i in cfg_schema.describe('web', n)}
            shown = repr(items['web.sys.net']) + repr(items['web.sys.behind_proxy'])
            for pair in LABELS:
                self.assertIn(pair[n], shown)
        self.assertEqual(_label(LABELS[4], 2), 'Achter reverse proxy')


if __name__ == '__main__':
    unittest.main()
