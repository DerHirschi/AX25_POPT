import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" R74 H4 (GUI audit R72, GUI-2-246): the converse window help (data/help/<lang>/topics/converse_win.txt) explains
the pages link, rights and protection and the trace saving - before only the channel page; the protection page has
tooltips for the rates, the filter and the ban fields. The real window of tests/test_converse_window_b; the numbers
of the help as the code has them (cfg/converse_cfg.py). Calls MD<n>xxx. """
import os
import re
import unittest

from cfg import converse_cfg as cc
from cfg.string_tab_converse import STR_TABLE_CONVERSE as T
from cli.cli_help import help_store
from gui.converse_win import model
from tests import test_converse_window_b as wb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
TIPS = tuple(model.RATE_KEYS) + ('f_kind', 'f_value', 'f_dir', 'f_act', 'b_kind', 'b_value', 'b_minutes',
                                 'b_reason')


class TestGuardTips(wb.TestWindowB):
    test_navigation_and_channel_actions = None
    test_rights_and_protection = None
    test_trace_hides_user_texts_and_saves_hidden = None

    def test_every_field_of_the_protection_page_has_its_tip(self):
        win = self.open()
        self.assertEqual(sorted(win._guard_tip), sorted(TIPS))
        widgets = dict(win._rate_boxes, f_kind=win._f_kind, f_value=win._f_value, f_dir=win._f_dir,
                       f_act=win._f_act, b_kind=win._b_kind, b_value=win._b_value, b_minutes=win._b_minutes,
                       b_reason=win._b_reason)
        for key in TIPS:
            with self.subTest(key=key):
                tip = win._guard_tip[key]
                self.assertIs(tip._widget, widgets[key])
                self.assertEqual(tip._text, win._tr('cw_tip_' + key))


class TestTexts(unittest.TestCase):
    def test_tips_in_eleven_languages(self):
        for key in TIPS:
            with self.subTest(key=key):
                texts = T['cw_tip_' + key]
                self.assertEqual(len(texts), 11)
                self.assertEqual(len(set(texts)), 11)
                self.assertEqual(len({tuple(re.findall(r'\d+', t)) for t in texts}), 1, texts)

    def test_help_has_the_pages(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                with open(os.path.join(ROOT, 'data', 'help', lang, 'topics', 'converse_win.txt'),
                          encoding='utf-8') as fh:
                    text = fh.read()
                self.assertEqual(help_store.lint_help(text), [])
                self.assertTrue(all(len(line) <= 79 for line in text.split('\n')))
                for word in ('/ban', 'SSID', 'SYS', '+o', 'regex', 'PING'):
                    self.assertIn(word.lower(), text.lower())
                numbers = re.findall(r'\d+', text)
                for need in ('20', '50', '500', '0'):
                    self.assertIn(need, numbers)

    def test_numbers_as_in_the_code(self):
        self.assertEqual(len(cc.normalize_admins(['MD%dAAA' % i for i in range(1, 10)] * 3)), 9)
        many = ['MD1A%s' % chr(65 + i // 26) + chr(65 + i % 26) for i in range(30)]
        self.assertEqual(len(cc.normalize_admins(many)), 20)
        ops = [{'call': c, 'channel': 1} for c in many + ['MD2B%s' % chr(65 + i) + 'A' for i in range(26)]]
        self.assertEqual(len(cc.normalize_chanops(ops)), 50)


if __name__ == '__main__':
    unittest.main()
