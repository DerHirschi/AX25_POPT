import cli  # noqa: F401  (import order)
"""
B7 (LUECKEN_AUDIT_GESAMT, N123 F3): new held mails notify the sysop - category 'bbs_held' (off by default), at
most once in notify 'held_every_min' minutes (5-1440, default 60; KOORDINATION) (BBS._held_notify from the 60-s
count): more held mails than at the last notice -> one notice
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

    def gap(self, minutes):
        p = mock.patch('bbs.bbs_main.POPT_CFG.get_notify_cfg', return_value={'held_every_min': minutes})
        p.start()
        self.addCleanup(p.stop)

    def test_gap_from_the_config(self):
        """ B7 (KOORDINATION): held_every_min sets the gap; read at each notice (a change counts at once) """
        self.gap(10)
        box = bbs()
        got = self.run_counts(box, [(0, 1), (300, 2), (601, 3), (900, 4), (1300, 5)])
        self.assertEqual(len(got), 3)                      # 0, 601 (> 10 min), 1300; not 300 or 900
        self.gap(1440)
        self.assertEqual(len(self.run_counts(box, [(1300 + 3600, 6), (1300 + 86401, 7)])), 4)

    def test_gap_out_of_range_is_the_default(self):
        for bad in (0, 4, 1441, 'x', None, True):
            with self.subTest(bad=bad):
                self.gap(bad)
                self.assertEqual(bbs()._held_every_s(), 3600.0)

    def test_gap_unreadable_config(self):
        p = mock.patch('bbs.bbs_main.POPT_CFG.get_notify_cfg', side_effect=RuntimeError('gone'))
        p.start()
        self.addCleanup(p.stop)
        self.assertEqual(bbs()._held_every_s(), 3600.0)
        self.assertEqual(len(self.run_counts(bbs(), [(0, 1)])), 1)

    def test_cfg_form_and_schema(self):
        from cfg.notify_cfg import HELD_EVERY_RANGE, getNew_notify_cfg, normalize_notify_cfg
        from gui.settings import notify_model as nm
        self.assertEqual((getNew_notify_cfg()['held_every_min'], HELD_EVERY_RANGE), (60, (5, 1440)))
        self.assertEqual(normalize_notify_cfg({'held_every_min': 30})['held_every_min'], 30)
        self.assertEqual(normalize_notify_cfg({})['held_every_min'], 60)            # an old config
        form = nm.form_from_cfg(getNew_notify_cfg())
        self.assertEqual(form['held_every_min'], '60')
        new, errors = nm.collect(getNew_notify_cfg(), dict(form, held_every_min=' 15 '))
        self.assertEqual((new['held_every_min'], errors), (15, []))
        for bad in ('4', '1441', 'eine', ''):
            with self.subTest(bad=bad):
                new, errors = nm.collect(getNew_notify_cfg(), dict(form, held_every_min=bad))
                self.assertEqual([e[0] for e in errors], ['notify.held_every_min'])
                self.assertEqual(new['held_every_min'], 60)
        for lang in range(11):
            with self.subTest(lang=lang):
                self.assertTrue(nm.label('notify.held_every_min', lang))
                self.assertIn('1440', nm.help_text('notify.held_every_min', lang))
                self.assertNotIn('Stunde', nm.category_help('bbs_held', lang))

    def test_category_and_texts(self):
        from cfg.notify_category_tr import CATEGORY_TR
        self.assertEqual(len(set(CATEGORY_TR['bbs_held'][0])), 9)          # the 9 languages beyond DE/EN
        self.assertIs(CATEGORIES['bbs_held'], False)
        from core.notify.texts import text
        self.assertIn('3', text('bbs_held', 'DE', n=3))
        self.assertIn('3', text('bbs_held', 'EN', n=3))


if __name__ == '__main__':
    unittest.main()
