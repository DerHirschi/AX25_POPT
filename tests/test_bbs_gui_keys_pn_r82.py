"""
KOORDINATION>BBS-262: the sysop PN 'WP SERVER' and its log line name the real place of the switch - BBS menu > BBS
settings > Housekeeping > 'Exchange / reroute ...' > 'Answer WP requests' - in each of the 11 languages with the
very texts the GUI shows (a renamed tab or button fails here). The switch is really there (box_keys_model).
"""
import unittest

from bbs import bbs_wp_link
from cfg.string_tab import STR_TABLE
from cfg.string_tab_bbs_spn import SPN
from gui.bbs_gui.bbs_settings import box_keys_model as bm


def gui_path(i: int) -> str:
    def strip(text):
        return text.replace('…', '').strip()
    return ' -> '.join(('BBS', strip(STR_TABLE['mb_bbs_settings'][i]), STR_TABLE['bbs_tab_hk'][i],
                        strip(STR_TABLE['bbs_bk_btn'][i]), STR_TABLE['bbs_bk_wp_server'][i]))


class TestPath(unittest.TestCase):
    def test_pn_names_the_gui_path_in_every_language(self):
        rows = SPN['bbs_spn_wp_server_note']
        self.assertEqual(len(rows), 11)
        for i, text in enumerate(rows):
            with self.subTest(lang=i):
                self.assertTrue(text.endswith('\r' + gui_path(i)), text)
                self.assertNotIn('-> WP ->', text)                  # the old place that never existed

    def test_log_line_is_the_english_path(self):
        self.assertEqual(bbs_wp_link.LOG_PATH, gui_path(1))

    def test_the_switch_is_in_that_dialog(self):
        self.assertIn('wp_server', dict(bm.GROUPS)['bbs_bk_grp_wp'])
        self.assertEqual(bm.label_key('wp_server'), 'bbs_bk_wp_server')

    def test_counter_a_renamed_button_breaks_it(self):
        old = STR_TABLE['bbs_bk_btn']
        try:
            STR_TABLE['bbs_bk_btn'] = tuple(t + 'x' for t in old)
            self.assertFalse(SPN['bbs_spn_wp_server_note'][0].endswith(gui_path(0)))
        finally:
            STR_TABLE['bbs_bk_btn'] = old


if __name__ == '__main__':
    unittest.main()
