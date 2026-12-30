import cli  # noqa: F401  (import order)
"""
B7 (LUECKEN_AUDIT_GESAMT, N123 F3): new held mails notify the sysop - category 'bbs_held' (off by default), at
most once an hour (BBS._held_notify from the 60-s count): more held mails than at the last notice -> one notice
with the number; fewer (released) lowers the mark; none left -> the next one notifies again. Texts and the
category name in every language. No DB, no file.
"""
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from cfg.notify_cfg import CATEGORIES


def bbs():
    return BBS.__new__(BBS)


class HeldNotify(unittest.TestCase):
    def setUp(self):
        p = mock.patch('core.notify.publish')
        self.pub = p.start()
        self.addCleanup(p.stop)

    def run_counts(self, box, steps):
        for now, count in steps:
            box._held_notify({'count': count}, now=now)
        return [c.args[1] for c in self.pub.call_args_list]

    def test_once_an_hour(self):
        box = bbs()
        got = self.run_counts(box, [(0, 0), (60, 2), (120, 3), (180, 3), (3500, 4), (3700, 4), (3760, 4)])
        self.assertEqual(len(got), 2)                      # at 60 (2) and at 3700 (4); not at 120 or 3500
        self.assertIn('2', got[0])
        self.assertIn('4', got[1])
        self.assertEqual(self.pub.call_args.args[0], 'bbs_held')

    def test_released_then_new(self):
        box = bbs()
        got = self.run_counts(box, [(0, 1), (100, 0), (4000, 1), (4060, 1)])
        self.assertEqual(len(got), 2)

    def test_no_held_never(self):
        self.assertEqual(self.run_counts(bbs(), [(t, 0) for t in range(0, 9000, 60)]), [])

    def test_errors_never_raise(self):
        self.pub.side_effect = RuntimeError('down')
        with self.assertLogs('BBS', 'WARNING'):
            bbs()._held_notify({'count': 1}, now=0)

    def test_category_and_texts(self):
        from cfg.notify_category_tr import CATEGORY_TR
        self.assertEqual(len(set(CATEGORY_TR['bbs_held'][0])), 9)          # the 9 languages beyond DE/EN
        self.assertIs(CATEGORIES['bbs_held'], False)
        from core.notify.texts import text
        self.assertIn('3', text('bbs_held', 'DE', n=3))
        self.assertIn('3', text('bbs_held', 'EN', n=3))


if __name__ == '__main__':
    unittest.main()
