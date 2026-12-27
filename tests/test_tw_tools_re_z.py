"""
Testwache R73 (KOORDINATION, owner of tools/): the validation patterns in tools/ end with \\Z, not '$' ('$' lets a
trailing newline through). One test per pattern: the good value still matches, the same value + '\\n' no longer.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import exe_hiddenimports as eh      # noqa: E402
import station_eval as se           # noqa: E402

DEBUG = '2026-12-27 12:00:00.123 P0 MD1AAA>MD2BBB frame_rx len=12'
MAIN = '2026-12-27 12:00:00,123 INFO     [core] PoPT core_tasker.loop:42: started'


class Patterns(unittest.TestCase):
    def check(self, rx, good):
        self.assertIsNotNone(rx.match(good), good)
        self.assertIsNone(rx.match(good + '\n'), repr(good + '\n'))

    def test_mod(self):
        self.check(eh._MOD_RE, 'core.rights.registry')

    def test_main_glob(self):
        for name in ('popt261227.log', 'popt261227-0351.log', 'popt261227.log.3'):
            with self.subTest(name=name):
                self.check(se.MAIN_GLOB, name)

    def test_name(self):
        self.check(se._NAME, 'core_tasker')

    def test_num(self):
        for num in ('42', '-1.5'):
            with self.subTest(num=num):
                self.check(se._NUM, num)

    def test_debug_line_still_reads(self):
        m = se._DEBUG_LINE.match(DEBUG)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(6), 'frame_rx')
        self.assertIsNotNone(se._DEBUG_LINE.match(DEBUG + '  '))        # trailing blanks as before

    def test_main_line_still_reads(self):
        m = se._MAIN_LINE.match(MAIN)
        self.assertIsNotNone(m)
        self.assertEqual((m.group(3), m.group(4), m.group(5)), ('INFO', 'core_tasker', 'started'))
        self.assertIsNone(se._MAIN_LINE.match(MAIN + '\nX'))

    def test_no_dollar_left_in_tools(self):
        from test_tw_re_match_dollar_guard import scan
        left = sorted(p for p in scan() if p[0].startswith('tools/'))
        self.assertEqual(left, [])


if __name__ == '__main__':
    unittest.main()
