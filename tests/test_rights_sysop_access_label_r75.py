"""
R75 PRIO 132: the sysop access frame in the user DB (rights tab) is named for both logins it sets - the remote GUI
and the system web (core/ui_port/net and web/sys_auth both check gui_role + gui_pw_hash, rights_manager
.check_gui_login). The help pages name the frame exactly as the GUI does, in every language.
"""
import os
import re
import unittest

from cfg.string_tab import STR_TABLE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the help folders in the order of the string table's languages (data/help/README.txt)
HELP_LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')


def _help_text(lang: str, topic: str) -> str:
    with open(os.path.join(ROOT, 'data', 'help', lang, 'topics', topic + '.txt'), encoding='utf-8') as f:
        lines = [x.strip() for x in f.read().split('\n') if not x.startswith(('#', '@'))]
    return re.sub(r'\s+', ' ', ' '.join(lines))


class TestSysopAccessLabel(unittest.TestCase):
    def test_title_names_both_logins(self):
        de, en = STR_TABLE['sysweb_title'][:2]
        self.assertIn('Fern-GUI', de)
        self.assertIn('System-Web', de)
        self.assertIn('remote GUI', en)
        self.assertIn('system web', en)
        for key in ('sysweb_title_base', 'sysweb_state_none', 'sysweb_state_nopw', 'sysweb_state_ok',
                    'sysweb_state_locked', 'sysweb_help', 'sysweb_pw_dlg_title'):
            with self.subTest(key=key):
                self.assertIn('Fern-GUI', STR_TABLE[key][0])

    def test_every_language_filled(self):
        for key in ('sysweb_title', 'sysweb_title_base', 'sysweb_help', 'sysweb_pw_dlg_title'):
            with self.subTest(key=key):
                texts = STR_TABLE[key]
                self.assertEqual(len(texts), len(HELP_LANGS))
                self.assertTrue(all(t.strip() for t in texts))
                self.assertEqual(len(set(texts)), len(texts), 'a language left untranslated')

    def test_help_says_what_the_password_does(self):
        de, en = STR_TABLE['sysweb_help'][:2]
        for word in ('Basis-Rufzeichen', 'SSIDs', '„Speichern“', 'sofort', 'Nur hier im Programm'):
            self.assertIn(word, de)
        for word in ('base call', 'SSIDs', '"Save"', 'at once', 'Set only here in the program'):
            self.assertIn(word, en)

    def test_help_pages_name_the_frame_as_the_gui(self):
        """ HELP FERN_GUI and HELP SYSWEB lead to the frame by the title the user DB window shows """
        for n, lang in enumerate(HELP_LANGS):
            title = STR_TABLE['sysweb_title'][n]
            for topic in ('fern_gui', 'sysweb'):
                with self.subTest(lang=lang, topic=topic):
                    self.assertIn(title, _help_text(lang, topic))

    def test_sysweb_help_points_to_the_remote_gui(self):
        for lang in HELP_LANGS:
            with self.subTest(lang=lang):
                with open(os.path.join(ROOT, 'data', 'help', lang, 'topics', 'sysweb.txt'), encoding='utf-8') as f:
                    see = [x for x in f.read().split('\n') if x.startswith('@see ')]
                self.assertEqual(len(see), 1)
                self.assertIn('FERN_GUI', see[0])


if __name__ == '__main__':
    unittest.main()
