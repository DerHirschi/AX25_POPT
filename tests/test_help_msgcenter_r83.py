"""KOORDINATION>DIREWOLF-84 (last R83 batch): help topic 'msgcenter' - folders, row menu, hold by hand (BBS-295)
and charset Auto of PR mails (PRIO 211), de and en (the other languages fall back to en, data/help/README.txt). The
labels it quotes are the ones the GUI shows (cfg/string_tab_msgcenter.py, cfg/string_tab_bbs.py,
cfg/string_tab_bbs_window.py), the topics it points to exist, the Auto label has the form of bbs_msg_charset."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest

from cfg.string_tab_msgcenter import STR_TABLE_MC as T

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABELS = ('mc_f_drafts', 'mc_f_templates', 'mc_f_outbox', 'mc_f_sent', 'mc_f_bbs', 'mc_f_all_pn', 'mc_f_all_bl',
          'mc_f_hold', 'mc_c_size', 'mc_rm_save_file', 'mc_rm_save_template', 'mc_all_read', 'mc_rm_copy_bid',
          'mc_rm_copy_from', 'mc_rm_hold_running', 'mc_rm_hold_no_fwd', 'mc_a_hold')


def topic(lang: str, name: str = 'msgcenter') -> str:
    with open(os.path.join(ROOT, 'data', 'help', lang, 'topics', name + '.txt'), encoding='utf-8') as f:
        return f.read()


class TestMsgcenterTopic(unittest.TestCase):
    def test_labels_are_the_gui_ones(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS
        from cfg.string_tab_bbs_window import STR_TABLE_BBS_WINDOW
        for idx, lang in enumerate(('de', 'en')):
            text = ' '.join(topic(lang).split())
            for key in LABELS:
                self.assertIn(T[key][idx], text, (lang, key))
            self.assertIn(STR_TABLE_BBS['bbs_hold_r_by_hand'][idx], text, lang)
            self.assertIn(STR_TABLE_BBS_WINDOW['bw_act_unqueue'][idx], text, lang)

    def test_auto_label_form(self):
        from bbs.bbs_msg_charset import auto_label
        self.assertTrue(auto_label('CP437').startswith('Auto ('))
        for lang in ('de', 'en'):
            self.assertIn('„Auto (…)“' if lang == 'de' else '"Auto (…)"', topic(lang))

    def test_see_topics_exist(self):
        for lang in ('de', 'en'):
            see = [ln for ln in topic(lang).splitlines() if ln.startswith('@see ')][0][5:]
            for name in (s.strip().lower() for s in see.split(',')):
                self.assertTrue(os.path.isfile(os.path.join(ROOT, 'data', 'help', lang, 'topics', name + '.txt')),
                                (lang, name))

    def test_lines_and_calls(self):
        for lang in ('de', 'en'):
            for ln in topic(lang).splitlines():
                self.assertLessEqual(len(ln), 79, ln)
                self.assertNotIn('\t', ln)
            self.assertIn('MD2ABC@MD2BBB.#HH.DEU.EU', topic(lang))


if __name__ == '__main__':
    unittest.main()
