import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
GCV-99 (Blackbox R83 E17.30P): 'lang_gen check' showed placeholders that differ from EN - nl close_port,
port_closed, setting_saved (the port / the page name '{}' lost) and fr cmd_bwstat_3 (the port '{}' lost; the CLI
formats it in). Now every language of today's STR_TABLE has EN's placeholders: no text loses a value and no
.format meets a text without its field. Counter-check: the old tables were red here (nl 3, fr 1).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
import lang_gen as L     # noqa: E402


class TestPlaceholders(unittest.TestCase):
    def test_no_language_differs_from_en(self):
        rep = L.check(L.load_current())
        self.assertEqual({}, {code: r['placeholder'] for code, r in rep.items() if r['placeholder']})

    def test_formatted_with_the_value(self):
        from cfg.constant import LANG_IND
        from fnc.str_fnc import get_strTab
        for key in ('close_port', 'port_closed', 'setting_saved', 'cmd_bwstat_3'):
            for code, ind in LANG_IND.items():
                with self.subTest(key=key, code=code):
                    self.assertIn('MD5XYZ', get_strTab(key, ind).format('MD5XYZ'))


if __name__ == '__main__':
    unittest.main()
