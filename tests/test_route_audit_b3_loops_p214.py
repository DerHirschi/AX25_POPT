"""KOORDINATION>BBS-214/215 (user find 28.12.): the route audit B3 reported forward loops that cannot be - the own
box twice in the path, entries from years ago, the same destination several times.

- A learned path with the own box (or the BBS flag 'loop') is hidden: learned before R79 and before the BID table,
  today impossible. No B3, no pair state 'loop', no KPI Loops; only a counter in the detail of the destination.
- A foreign box twice: B3 with risk low, only for paths seen within window_days.
- One B3 per destination: the newest path as example, the count of paths, the boxes that are twice.
Invented calls (MD<n>xxx) only."""
import time
import unittest
from types import SimpleNamespace

from cfg.string_tab_stat import STR_TABLE_STAT
from core.route_audit import rules as rl
from core.statistics import bbs_routes_provider as br

NOW = float(int(time.time()))
H = 3600.0
D = 86400.0
OWN = 'MD0BBS'


def path(flow, seen, dest=None, **more):
    """ a learned path from the mail flow (origin first) - stored neighbour first, as fwdPaths """
    stored = list(reversed(flow))
    item = {'path': stored, 'dest': dest or flow[0], 'seen': seen}
    item.update(more)
    return item


def source(*paths):
    return {'own': OWN, 'paths': list(paths),
            'partners': {'MD2BBB': {'configured': True, 'port_id': 1, 'last_ts': NOW - H, 'last_ok': True}}}


def run(src, **cfg):
    return rl.rule_b3({'bbs': {'routes': [], 'facts': {'kind': 'bbs', 'source': src}}}, NOW, cfg)


def analyse(src, **cfg):
    return br.analyse(src, NOW, rl.settings(cfg))


class TestOwnBoxHidden(unittest.TestCase):
    def test_user_find_own_box_twice(self):
        """ the user's example: A > B > OWN > C > D > C > OWN - no loop, our BID check refuses a mail we had """
        src = source(path(['MD1AAA', 'MD2BBB', OWN, 'MD3CCC', 'MD4DDD', 'MD3CCC', OWN, 'MD2BBB'], NOW - H),
                     path(['MD1AAA', 'MD2BBB'], NOW - 2 * H))
        self.assertEqual(run(src), [])
        res = analyse(src)
        self.assertEqual(res['own_old'], {'MD1AAA': 1})
        self.assertEqual([p['path'] for p in res['paths']], [['MD2BBB', 'MD1AAA']])
        self.assertNotIn('loop', {p['state'] for p in res['pairs']})

    def test_own_box_and_a_foreign_box_twice(self):
        """ the own box in it wins: hidden, also when a foreign box is twice too """
        src = source(path(['MD1AAA', 'MD5EEE', 'MD4DDD', 'MD5EEE', OWN, 'MD2BBB'], NOW - H))
        self.assertEqual(run(src), [])
        self.assertEqual(analyse(src)['own_old'], {'MD1AAA': 1})

    def test_flag_of_the_bbs_and_the_stored_row(self):
        """ the way the BBS hands the table over (bbs/fwd_route_data._paths sets 'loop' for the own call) """
        from bbs import fwd_route_data as frd
        row = (f'MD2BBB>{OWN}>MD3CCC>MD1AAA', 'MD1AAA', 'MD2BBB', 4, '#SAX', 'DEU', 'EU', '', '', '', NOW - H)
        db = SimpleNamespace(bbs_get_fwdPaths=lambda: [row])
        src = source(*frd._paths(db, OWN))
        self.assertTrue(src['paths'][0]['loop'])
        self.assertEqual(run(src), [])
        self.assertEqual(analyse(src)['own_old'], {'MD1AAA': 1})

    def test_kpi_and_detail_counter(self):
        src = source(path(['MD1AAA', OWN, 'MD2BBB'], NOW - H), path(['MD1AAA', 'MD3CCC', OWN, 'MD2BBB'], NOW - 2 * H),
                     path(['MD1AAA', 'MD2BBB'], NOW - 3 * H))
        prov = br.BbsRoutesProvider(lambda: src, clock=lambda: NOW)
        kpis = {k.id: k.value for k in prov.kpis(0, NOW)}
        self.assertEqual(kpis['loop'], 0)
        det = prov.route_detail('MD2BBB>MD1AAA', 0, NOW)
        self.assertEqual(det['rows'][0], [None, 'ra_d_bbs_own_old', {'n': 2}])
        self.assertEqual(len(prov.routes(0, NOW).rows), 1)       # the hidden paths are not in the table
        clean = source(path(['MD1AAA', 'MD2BBB'], NOW - 3 * H))
        rows = br.BbsRoutesProvider(lambda: clean, clock=lambda: NOW).route_detail('MD2BBB>MD1AAA', 0, NOW)['rows']
        self.assertNotIn('ra_d_bbs_own_old', [r[1] for r in rows])


class TestForeignLoop(unittest.TestCase):
    def test_risk_low_and_reason(self):
        sugs = run(source(path(['MD1AAA', 'MD5EEE', 'MD4DDD', 'MD5EEE', 'MD2BBB'], NOW - H)))
        self.assertEqual(len(sugs), 1)
        sug = sugs[0]
        self.assertEqual((sug.id, sug.risk, sug.reason_key), ('B3|bbs|MD1AAA', 'low', 'ra_s_b3_reason'))
        self.assertEqual(sug.reason_params['path'], 'MD1AAA > MD5EEE > MD4DDD > MD5EEE > MD2BBB')
        self.assertEqual(sug.reason_params['box'], 'MD5EEE')
        self.assertIsNone(sug.apply)

    def test_old_entries_are_no_open_suggestion(self):
        """ entries from years ago (here two years) are not in the audit window """
        old = path(['MD1AAA', 'MD5EEE', 'MD4DDD', 'MD5EEE', 'MD2BBB'], NOW - 730 * D)
        self.assertEqual(run(source(old)), [])
        self.assertNotEqual(br.analyse(source(old), NOW, rl.settings())['pairs'][0]['state'], 'loop')
        self.assertEqual(run(source(dict(old, seen=None))), [])

    def test_window_days_bound(self):
        flow = ['MD1AAA', 'MD5EEE', 'MD4DDD', 'MD5EEE', 'MD2BBB']
        self.assertEqual(len(run(source(path(flow, NOW - 6 * D)), window_days=7)), 1)
        self.assertEqual(len(run(source(path(flow, NOW - 7 * D)), window_days=7)), 1)        # the bound counts
        self.assertEqual(run(source(path(flow, NOW - 7 * D - 1)), window_days=7), [])
        self.assertEqual(len(run(source(path(flow, NOW - 29 * D)))), 1)                        # default 30 days
        self.assertEqual(run(source(path(flow, NOW - 31 * D))), [])

    def test_one_suggestion_per_destination(self):
        """ the same destination three times with a slightly other path: one suggestion with the count """
        src = source(path(['MD1AAA', 'MD5EEE', 'MD4DDD', 'MD5EEE', 'MD2BBB'], NOW - 3 * H),
                     path(['MD1AAA', 'MD5EEE', 'MD6FFF', 'MD5EEE', 'MD2BBB'], NOW - 1 * H),
                     path(['MD1AAA', 'MD7GGG', 'MD4DDD', 'MD7GGG', 'MD2BBB'], NOW - 2 * H),
                     path(['MD8HHH', 'MD3CCC', 'MD9III', 'MD3CCC', 'MD2BBB'], NOW - 5 * H),
                     path(['MD1AAA', 'MD2BBB'], NOW - H))
        sugs = {s.id: s for s in run(src)}
        self.assertEqual(sorted(sugs), ['B3|bbs|MD1AAA', 'B3|bbs|MD8HHH'])
        sug = sugs['B3|bbs|MD1AAA']
        self.assertEqual(sug.reason_key, 'ra_s_b3_reason_n')
        self.assertEqual(sug.reason_params['n'], 3)
        self.assertEqual(sug.reason_params['path'], 'MD1AAA > MD5EEE > MD6FFF > MD5EEE > MD2BBB')    # the newest
        self.assertEqual(sug.reason_params['box'], 'MD5EEE, MD7GGG')
        self.assertEqual(sug.since, NOW - 3 * H)                    # the first sight
        self.assertEqual(sugs['B3|bbs|MD8HHH'].reason_key, 'ra_s_b3_reason')

    def test_basis_stays_while_the_boxes_stay(self):
        """ the basis decides if a hidden suggestion comes back: a further path with the same box keeps it """
        one = path(['MD1AAA', 'MD5EEE', 'MD4DDD', 'MD5EEE', 'MD2BBB'], NOW - 3 * H)
        same = path(['MD1AAA', 'MD5EEE', 'MD6FFF', 'MD5EEE', 'MD2BBB'], NOW - 1 * H)
        other = path(['MD1AAA', 'MD7GGG', 'MD4DDD', 'MD7GGG', 'MD2BBB'], NOW - 2 * H)
        basis = run(source(one))[0].basis
        self.assertEqual(run(source(one, same))[0].basis, basis)
        self.assertNotEqual(run(source(one, other))[0].basis, basis)

    def test_twice_in_mail_flow(self):
        self.assertEqual(br.twice(['MD2BBB', 'MD7GGG', 'MD5EEE', 'MD7GGG', 'MD5EEE', 'MD1AAA']), ['MD5EEE', 'MD7GGG'])
        self.assertEqual(br.twice(['MD2BBB', 'MD1AAA']), [])


class TestTexts(unittest.TestCase):
    def test_all_languages_format(self):
        for key, params in (('ra_s_b3_reason_n', {'n': 3, 'box': 'MD5EEE', 'path': 'MD1AAA > MD2BBB'}),
                            ('ra_s_b3_reason', {'path': 'MD1AAA > MD2BBB'}),
                            ('ra_d_bbs_own_old', {'n': 2}), ('ra_s_b3_benefit', {})):
            texts = STR_TABLE_STAT[key]
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                self.assertTrue(text.format(**params), key)
        self.assertNotIn('ra_s_b3_reason_own', STR_TABLE_STAT)
        self.assertIn('BID', STR_TABLE_STAT['ra_s_b3_benefit'][0])


if __name__ == '__main__':
    unittest.main()
