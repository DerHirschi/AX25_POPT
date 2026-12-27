"""
R71 (KOORDINATION, gap audit): the help topic fern_gui says in every language what the role operator may do on
connections (own and incoming only; admin, forward and sysop connections locked, the core's refusal) and that the
remote GUI greys what the role may not use (the list of the login, a change from the next login on).
"""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
# per language: a word of the operator paragraph and one of the greyed paragraph
MARKS = {'de': ('Forward-', 'ausgegraut'), 'en': ('forward', 'greyed'), 'nl': ('forward-', 'grijs'),
         'fr': ('forward', 'grisées'), 'cz': ('forwardu', 'šedé'), 'pl': ('forwardu', 'wyszarzone'),
         'pt': ('forward', 'cinzento'), 'it': ('forward', 'grigie'), 'ru': ('форварда', 'серые'),
         'ua': ('форварду', 'сірі'), 'esp': ('forward', 'gris')}


class TestFernGuiRoles(unittest.TestCase):

    def test_both_paragraphs_in_every_language(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                with open(os.path.join(ROOT, 'data', 'help', lang, 'topics', 'fern_gui.txt'), encoding='utf-8') as f:
                    text = f.read()
                conn, grey = MARKS[lang]
                self.assertIn('RNR', text)
                self.assertIn('QSO', text)                  # the refusal shows in the channel's QSO
                self.assertIn('sysop', text.lower())
                self.assertIn(conn, text)
                self.assertIn(grey, text)
                body = [line for line in text.splitlines() if not line.startswith('#')]
                self.assertEqual([line for line in body if len(line) > 79], [])


if __name__ == '__main__':
    unittest.main()
