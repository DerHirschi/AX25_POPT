"""
R78 gap audit B1/B5 (KOORDINATION>WEB-45): the help of System-Web and of web.gui.result_max follow the code.

- sysweb: no language says 'read only' any more; de/en name the switch with its label from the schema, the actions
  of stage B (with their sudo window and rate), the settings form (only narrower) and the step-up; the other
  languages at least the switch;
- fern_gui (all 11 languages since R79, B10): 'result too large' and web.gui.result_max with the default and the
  range of core/ui_port/net/transfers.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
READ_ONLY = ('nur\nlesen', 'nur lesen', 'read only', 'alleen lezen', 'lecture seule', 'jen ke čtení', 'tylko odczyt',
             'só\nleitura', 'solo\nlettura', 'только\nчтение', 'лише читання', 'solo lectura')
SWITCH = {'nl': 'Acties toestaan', 'fr': 'Autoriser les actions', 'cz': 'Povolit akce', 'pl': 'Zezwól na akcje',
          'pt': 'Permitir ações', 'it': 'Consenti azioni', 'ru': 'Разрешить действия', 'ua': 'Дозволити дії',
          'esp': 'Permitir acciones'}


def _text(lang, topic):
    with io.open(os.path.join(ROOT, 'data', 'help', lang, 'topics', topic + '.txt'), encoding='utf-8') as f:
        return f.read()


def _flat(text):
    return ' '.join(text.split())


class TestSysWebHelp(unittest.TestCase):
    def test_no_language_says_read_only(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                text = _text(lang, 'sysweb')
                for word in READ_ONLY:
                    self.assertNotIn(word, text)

    def test_de_en_name_the_switch_actions_form_and_step_up(self):
        from cfg import cfg_schema
        from web import sys_actions
        for lang, n in (('de', 0), ('en', 1)):
            label = {i['path']: i['label'] for i in cfg_schema.describe('web', n)}['web.sys.sys_actions']
            text = _flat(_text(lang, 'sysweb'))
            with self.subTest(lang=lang):
                self.assertIn(label, text)
                self.assertIn(f'{int(sys_actions.SUDO_WINDOW // 60)} ', text)
                self.assertIn(f'{sys_actions.ACT_RATE} ', text)
                self.assertIn('Step-up' if lang == 'de' else 'step-up', text)
                self.assertIn('***', text)
        self.assertEqual((sys_actions.ACT_WINDOW, sys_actions.SUDO_WINDOW), (60.0, 15 * 60.0))   # 'je Minute'

    def test_other_languages_name_the_switch(self):
        for lang, word in SWITCH.items():
            with self.subTest(lang=lang):
                self.assertIn(word, _flat(_text(lang, 'sysweb')))


class TestResultMaxHelp(unittest.TestCase):
    def test_limit_default_and_range(self):
        from core.ui_port.net import transfers
        lo, hi = transfers.RESULT_MAX_RANGE
        mib = 1024 * 1024
        values = (f'{transfers.RESULT_MAX_DEFAULT // mib} MiB', f'{lo // 1024} KiB', f'{hi // mib} MiB')
        self.assertEqual(values, ('16 MiB', '256 KiB', '64 MiB'))
        for lang in LANGS:                      # R79 (B10): the paragraph in all 11 languages
            text = _flat(_text(lang, 'fern_gui'))
            with self.subTest(lang=lang):
                self.assertIn('web.gui.result_max', text)
                self.assertIn('result too large', text)
                for value in values:
                    self.assertIn(value, text)


if __name__ == '__main__':
    unittest.main()
