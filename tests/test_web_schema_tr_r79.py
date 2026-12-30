"""
R78 gap audit B7 (KOORDINATION>WEB-46): the pages built from the web schema - the settings tab "Web"
(gui/settings/web_model.py) and the System-Web settings form (web/sys_forms.py) - in all 11 languages through
cfg/string_tab_web_schema_tr.py; the TLS / allow_plain warnings first.

- every text of cfg/schema/web.py (groups, labels, help, choices) and of web_model's map hints has 9 translations,
  none empty, the placeholders '{}' and the names (TLS, 127.0.0.1, web.gui...) kept; no entry without a text;
- DE and EN stay the schema's; a text without an entry falls back to EN;
- the settings tab and the System-Web form show the language asked for.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import re
import unittest

from cfg import string_tab_web_schema_tr as tr
from cfg.schema.web import ENTRIES, GROUPS
from gui.settings import web_model as wm

MAP_HINTS = ('folder data/map_tiles_web', 'file data/map_tiles_web.mbtiles',
             '{} not checked (no connection to the core).', '{} missing - the map shows the grid only.',
             '{} not readable - the map shows the grid only.', '{} without zoom folders - grid only.',
             '{} found.', '{} found, zoom {}-{}.')
NAMES = ('TLS', '127.0.0.1', 'trusted_proxies', 'WEBCODE', 'data/map_tiles_web', 'OpenStreetMap', 'PEM')


def schema_pairs():
    pairs = list(GROUPS.values())
    for entry in ENTRIES:
        pairs += [entry['label'], entry['help']] + [label for _value, label in entry['choices']]
    return [p for p in pairs if p]


class TestTable(unittest.TestCase):
    def test_every_schema_text_is_translated(self):
        for pair in schema_pairs():
            with self.subTest(en=pair[1][:40]):
                self.assertIn(pair[1], tr.TR)

    def test_map_hints_of_web_model_are_translated_and_in_its_source(self):
        with open('gui/settings/web_model.py', encoding='utf-8') as f:
            src = f.read()
        for en in MAP_HINTS:
            with self.subTest(en=en):
                self.assertIn(repr(en), src)
                self.assertIn(en, tr.TR)

    def test_entries_are_complete_and_keep_names(self):
        for en, texts in tr.TR.items():
            with self.subTest(en=en[:40]):
                self.assertEqual(len(texts), tr.LANGS)
                self.assertTrue(all(isinstance(t, str) and t.strip() for t in texts))
                for t in texts:
                    self.assertEqual(t.count('{}'), en.count('{}'))
                    for name in NAMES:
                        if name in en:
                            self.assertIn(name, t)

    def test_no_entry_without_a_text(self):
        used = {p[1] for p in schema_pairs()} | set(MAP_HINTS)
        self.assertEqual(set(tr.TR) - used, set())

    def test_tls_and_plain_warnings_first(self):
        first = list(tr.TR)[:3]
        self.assertEqual(first[0], 'Allow without TLS')
        self.assertTrue(any(en.startswith('WARNING') for en in first))


class TestText(unittest.TestCase):
    def test_de_en_stay_the_schema_s(self):
        for pair in schema_pairs():
            self.assertEqual(wm.text_of(pair, 0), pair[0])
            self.assertEqual(wm.text_of(pair, 1), pair[1])

    def test_other_languages_and_fallback(self):
        pair = GROUPS['web.sys']
        self.assertEqual([wm.text_of(pair, lang) for lang in range(2, 11)], list(tr.TR[pair[1]]))
        self.assertEqual(wm.text_of(('Neu', 'New text'), 5), 'New text')
        self.assertEqual(wm.text_of(pair, 11), pair[1])
        self.assertEqual(wm.text_of(pair, None), pair[1])
        self.assertEqual(tr.text((), 4), '')


class TestPages(unittest.TestCase):
    def test_plain_warning_and_map_hint_in_french(self):
        # PRIO 100 W3-2: System-Web warns under web.sys.net (allow_plain has no effect there)
        tag, text = wm.plain_warning('sys', {'net': 'home', 'host': '192.0.2.5'}, 3)
        self.assertEqual(tag, 'down')
        self.assertTrue(text.startswith('AVERTISSEMENT'))
        self.assertIsNone(wm.plain_warning('sys', {'allow_plain': True}, 3))
        tag, text = wm.plain_warning('bbs', {'allow_plain': True}, 3)
        self.assertEqual(tag, 'wait')
        self.assertIn('TLS', text)
        tag, text = wm.map_source_hint('folder', 10, lambda mode: {'exists': True, 'usable': True,
                                                                    'zoom': (1, 9)})
        self.assertEqual(text, 'carpeta data/map_tiles_web encontrado, zoom 1-9.')

    def test_settings_tab_titles_and_choices(self):
        self.assertEqual(wm.area_title('bbs', 8), 'Веб BBS')
        field = next(f for f in wm.fields('bbs') if f['key'] == 'map_tiles')
        self.assertIn('Só mosaicos guardados', [label for _value, label in wm.choice_names(field, 6)])

    def test_system_web_form(self):
        from cfg.web_cfg import getNew_web_cfg
        from web import sys_forms
        area = getNew_web_cfg()
        for lang, word in ((0, 'Max. Verbindungen'), (1, 'Max. connections'), (2, 'Max. verbindingen'),
                           (9, "Макс. з'єднань")):
            fields = {f['path']: f for f in sys_forms.form_fields('web', area, lang)}
            with self.subTest(lang=lang):
                self.assertEqual(fields['web.sys.max_conn']['label'], word)
                self.assertTrue(re.search(r'TLS', fields['web.sys.allow_plain']['help']))
        fr = {f['path']: f for f in sys_forms.form_fields('web', area, 3)}
        self.assertEqual(fr['web.sys.max_conn']['group_label'], 'Web système')
        self.assertIn('Tuiles stockées seulement', [c[1] for c in fr['web.bbs.map_tiles']['choices']])


if __name__ == '__main__':
    unittest.main()
