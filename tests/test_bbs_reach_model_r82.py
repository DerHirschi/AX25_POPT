"""
KOORDINATION>BBS-262 c: reach_model, the Tk-free model of the view "Reachability" (bbs_forward.md 3.25, PRIO 158,
SECURITY>BBS-98). Only the documented answer of bbs.reach_profile is taken, a broken one offers no action; the
grid with the outside state; the texts in every language; the action arguments only for a current suggestion over
all ways. Invented calls MD<n>xxx only.
"""
import copy
import time
import unittest

from bbs import bbs_fwd_reach as fr
from gui.bbs_gui.bbs_settings import reach_model as rm


def tr_de(key):
    from cfg.string_tab_bbs import STR_TABLE_BBS
    return STR_TABLE_BBS[key][0]



def grid(n=0, k=0):
    return {'n': [[n] * 24 for _d in range(7)], 'k': [[k] * 24 for _d in range(7)]}


WIN = {'window_from': '22:00', 'window_to': '06:00', 'window_days': [5, 6]}


def prof(**kw):
    out = {'call': 'MD2BBS', 'way': '', 'grid': grid(4, 3), 'hours': 672, 'reached': 504, 'since': time.time() - 5e6,
           'suggestion': {'state': fr.SUGGEST, 'window': dict(WIN), 'key': fr.apply_key('MD2BBS', WIN),
                          'inside': 0.9, 'outside': 0.1, 'hours': 672, 'weeks': 8, 'quota': 0.75},
           'conn_window': {'window_from': '', 'window_to': '', 'window_days': []}, 'adopted': None, 'probe': False}
    out.update(kw)
    return out


class TestClean(unittest.TestCase):
    def test_good_answer(self):
        p = rm.clean(prof())
        self.assertEqual((p['call'], p['way'], p['hours'], p['reached']), ('MD2BBS', '', 672, 504))
        self.assertEqual(p['suggestion']['state'], fr.SUGGEST)
        self.assertEqual(rm.action_args(p), {'call': 'MD2BBS', 'suggestion': fr.apply_key('MD2BBS', WIN)})

    def test_broken_answers_give_nothing(self):
        bad = [None, [], {}, prof(call='MD2 BBS'), prof(call='X' * 11), prof(grid={'n': [], 'k': []}),
               prof(hours=-1), prof(reached=700), prof(hours=True), prof(grid=dict(grid(), n=[[1] * 23] * 7))]
        g = grid(2, 3)
        bad.append(prof(grid=g))                                     # k > n
        g = grid(2, 1)
        g['n'][0][0] = 1.5
        bad.append(prof(grid=g))
        for raw in bad:
            with self.subTest(raw=repr(raw)[:60]):
                self.assertEqual(rm.clean(raw), {})
                self.assertIsNone(rm.action_args(rm.clean(raw)))

    def test_a_doubtful_suggestion_offers_no_action(self):
        for sug in ({'state': fr.SUGGEST, 'window': WIN, 'key': ''}, {'state': fr.SUGGEST, 'window': WIN, 'key': 'x' * 65},
                    {'state': fr.SUGGEST, 'window': WIN, 'key': 'a\nb'}, {'state': fr.SUGGEST, 'window': None, 'key': 'k'},
                    {'state': fr.SUGGEST, 'window': {}, 'key': 'k'}, {'state': 'take', 'window': WIN, 'key': 'k'},
                    'ok', None):
            with self.subTest(sug=sug):
                p = rm.clean(prof(suggestion=sug))
                self.assertEqual(p['suggestion']['state'], fr.NO_DATA)
                self.assertFalse(rm.can_act(p))

    def test_counter_declined_keeps_its_window(self):
        p = rm.clean(prof(suggestion=dict(prof()['suggestion'], state=fr.DECLINED)))
        self.assertEqual(p['suggestion']['window']['window_days'], [5, 6])
        self.assertFalse(rm.can_act(p))                             # declined: nothing to take over

    def test_only_all_ways_acts(self):
        self.assertFalse(rm.can_act(rm.clean(prof(way='a'))))
        self.assertEqual(rm.clean(prof(way='x'))['way'], '')
        self.assertTrue(rm.can_act(rm.clean(prof(way=''))))

    def test_probe_only_exactly_true(self):
        self.assertFalse(rm.clean(prof(probe=1))['probe'])
        self.assertTrue(rm.clean(prof(probe=True))['probe'])

    def test_never_in_place(self):
        raw = prof()
        before = copy.deepcopy(raw)
        rm.clean(raw)
        self.assertEqual(raw, before)


class TestCells(unittest.TestCase):
    def test_states(self):
        g = grid(0, 0)
        g['n'][0][0], g['k'][0][0] = 5, 5               # good
        g['n'][0][1], g['k'][0][1] = 5, 0               # bad
        g['n'][0][2], g['k'][0][2] = 4, 2               # mixed
        g['n'][0][3], g['k'][0][3] = 1, 1               # too few: unknown
        win = {'window_from': '00:00', 'window_to': '04:00', 'window_days': []}
        c = rm.cells(rm.clean(prof(grid=g, hours=15, reached=8, conn_window=win)))
        self.assertEqual(c[0][:4], [fr.CELL_GOOD, fr.CELL_BAD, fr.CELL_MIXED, fr.CELL_UNKNOWN])
        self.assertEqual(c[0][10], rm.OUTSIDE)          # no try and the window shut
        self.assertEqual((len(c), {len(r) for r in c}), (7, {24}))
        always = rm.cells(rm.clean(prof(grid=grid(0, 0), hours=0, reached=0)))
        self.assertEqual({s for r in always for s in r}, {fr.CELL_UNKNOWN})     # counter: always open

    def test_empty(self):
        self.assertEqual({s for r in rm.cells({}) for s in r}, {fr.CELL_UNKNOWN})


class TestTexts(unittest.TestCase):
    def test_every_key_in_eleven_languages(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS, _TR_BBS
        keys = set(rm.WAY_KEYS.values()) | set(rm.STATE_KEYS.values()) | set(rm.DAY_KEYS) | set(rm.SUGGEST_KEYS.values())
        keys |= {'bbs_reach_btn', 'bbs_reach_title', 'bbs_reach_way_label', 'bbs_reach_always', 'bbs_reach_all_days',
                 'bbs_reach_none', 'bbs_reach_head', 'bbs_reach_now', 'bbs_reach_probe_on', 'bbs_reach_apply',
                 'bbs_reach_decline', 'bbs_reach_applied', 'bbs_reach_apply_failed'}
        for key in sorted(keys):
            row = STR_TABLE_BBS[key]
            with self.subTest(key=key):
                self.assertEqual(len(row), 11)
                self.assertTrue(all(row))
                self.assertEqual({r.count('{}') for r in row}, {row[0].count('{}')})
                self.assertIn(key, _TR_BBS, 'no translation row: English everywhere')

    def test_texts(self):
        p = rm.clean(prof(probe=True, conn_window=WIN))
        self.assertEqual(rm.window_text(WIN, tr_de), '22:00-06:00 Sa,So')
        self.assertEqual(rm.window_text({}, tr_de), 'immer')
        self.assertEqual(rm.window_text({'window_from': '08:00', 'window_to': '10:00', 'window_days': []}, tr_de),
                         '08:00-10:00 alle Tage')
        self.assertEqual(rm.header(p, tr_de), 'MD2BBS: 672 h versucht in 8 Wochen, 75 % erreicht')
        self.assertIn('Wochenprobe', rm.now_text(p, tr_de))
        self.assertNotIn('Wochenprobe', rm.now_text(rm.clean(prof()), tr_de))
        self.assertEqual(rm.suggestion_text(p, tr_de),
                         'Vorschlag: Anruffenster 22:00-06:00 Sa,So (innen 90 %, außen 10 % erreicht)')
        self.assertIn('91', rm.suggestion_text(rm.clean(prof(suggestion=dict(prof()['suggestion'],
                                                                                state=fr.DECLINED))), tr_de))
        few = rm.suggestion_text(rm.clean(prof(suggestion={'state': fr.NO_DATA, 'hours': 20, 'weeks': 1})), tr_de)
        self.assertEqual(few, 'Noch kein Vorschlag: braucht 3 Wochen und 60 h (jetzt 1 Wochen, 20 h)')
        self.assertIn('80 %', rm.suggestion_text(rm.clean(prof(suggestion={'state': fr.MOSTLY_REACHED,
                                                                            'quota': 0.8})), tr_de))
        self.assertEqual(rm.header({}, tr_de), 'Keine Daten für diesen Partner.')

    def test_apply_result(self):
        self.assertTrue(rm.apply_result_text([True, ''], tr_de).startswith('Übernommen'))
        self.assertEqual(rm.apply_result_text([False, 'not current'], tr_de), 'Nicht übernommen: not current')
        self.assertTrue(rm.apply_result_text(None, tr_de).startswith('Nicht'))
        self.assertTrue(rm.apply_result_text([1, ''], tr_de).startswith('Nicht'))      # 1 is no True


class TestFacadeMatch(unittest.TestCase):
    def test_same_limits_as_the_facade(self):
        from bbs import bbs_ui_port_settings as port
        self.assertEqual(rm.WAYS, port.REACH_WAYS)
        self.assertEqual(rm.KEY_MAX, port.REACH_KEY_MAX)
        self.assertGreaterEqual(rm.COUNT_MAX, fr.KEEP_DAYS // 7 + 1)


if __name__ == '__main__':
    unittest.main()
