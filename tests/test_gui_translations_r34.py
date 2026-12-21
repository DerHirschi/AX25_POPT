import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R34: texts of the port group window (pg_*), routing locks (rtl_*, rt_col_locks), menu bar (mb_*) and the monitor
filter are filled in all 11 languages; placeholders and lock marks kept; the port group monitor has its menu name
as window title."""
import inspect
import unittest

from cfg.string_tab_mon import STR_TABLE_MON, _DE_EN, _TR_MON
from fnc.str_fnc import get_strTab

PREFIXES = ('pg_', 'rtl_', 'rt_col_locks', 'mb_', 'monf_')
MARKS = ('E<', 'E>', 'Rn', 'Pn')


def keys():
    return [k for k in _DE_EN if k.startswith(PREFIXES)]


class TestAllLanguages(unittest.TestCase):

    def test_every_key_translated(self):
        self.assertGreater(len(keys()), 150)
        self.assertEqual([k for k in keys() if k not in _TR_MON], [])

    def test_eleven_non_empty_texts(self):
        for key in keys():
            row = STR_TABLE_MON[key]
            with self.subTest(key=key):
                self.assertEqual(len(row), 11)
                self.assertTrue(all(isinstance(t, str) and t.strip() for t in row))

    def test_placeholders_and_marks_kept(self):
        for key in keys():
            de = _DE_EN[key][0]
            for lang, text in enumerate(STR_TABLE_MON[key]):
                with self.subTest(key=key, lang=lang):
                    self.assertEqual(text.count('{}'), de.count('{}'))
                    for mark in MARKS:
                        if mark in de:
                            self.assertIn(mark, text)

    def test_not_english_in_dutch(self):
        """ NL (DEV-Doku asked for it): the long texts are not just the English ones """
        same = [k for k in keys() if len(_DE_EN[k][1]) > 12 and STR_TABLE_MON[k][2] == _DE_EN[k][1]]
        self.assertEqual(same, [])

    def test_through_get_strTab(self):
        self.assertEqual(get_strTab('pg_title', 2), 'Poortgroep')
        self.assertEqual(get_strTab('pg_rs_primary_fb', 0), 'Primärport (Rückfall)')


class TestPortGroupMonitorTitle(unittest.TestCase):

    def test_title_from_menu_text(self):
        from gui.guiDualPortMon import DualPort_Monitor
        src = inspect.getsource(DualPort_Monitor.__init__)
        self.assertNotIn("'Dual-Port Monitor'", src)
        self.assertIn("get_strTab('mb_pg_monitor'", src)
        self.assertEqual(get_strTab('mb_pg_monitor', 0), 'Portgruppen-Monitor')
        self.assertTrue(all(STR_TABLE_MON['mb_pg_monitor']))


if __name__ == '__main__':
    unittest.main()
