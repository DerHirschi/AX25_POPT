"""
NETX change update building blocks (doc/protokolle/bbs_netx.md 2.2, 3.2.1; KOORDINATION>BBS-252, R82): routes and
links rows from own data, every change trigger and every drift field, quiet time, daily cap, change went back,
interval run within 24 h, delta vs whole, the delta block (delta=, rx/lx) through build/parse. Invented calls.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import calendar
import unittest

from bbs import bbs_netx
from bbs import bbs_netx_change as nc

NOW = calendar.timegm((2026, 12, 29, 12, 0, 0))


def path(dest, via, hops=2, days=1, regions=('#AB', '', '', '', 'DEU', 'EU')):
    from datetime import datetime
    when = datetime.fromtimestamp(NOW - days * 86400).strftime('%Y-%m-%d %H:%M:%S')
    d = dict(destBBS=dest, fromBBS=via, hops=hops, lastUpdate=when)
    d.update({f'destR{n}': r for n, r in enumerate(regions, 1)})
    return d


class TestRoutesRows(unittest.TestCase):
    P = {'MD3BBS', 'MD7BBS'}

    def test_bbs_row_needs_two_ways_in_30_days(self):
        rows, trunc = nc.routes_rows([path('MD4BBS', 'MD3BBS', 2, 1), path('MD4BBS', 'MD3BBS', 4, 3),
                                      path('MD4BBS', 'MD3BBS', 9, 40)], self.P, NOW)
        self.assertEqual((rows, trunc), ([('MD4BBS', 'B', 'MD3BBS', 3, 1, 2)], False))

    def test_one_row_per_target_best_way(self):
        rows, _t = nc.routes_rows([path('MD4BBS', 'MD3BBS', 3)] * 2 + [path('MD4BBS', 'MD7BBS', 1)] * 3,
                                  self.P, NOW)
        self.assertEqual(rows, [('MD4BBS', 'B', 'MD7BBS', 1, 1, 3)])

    def test_rare_bbs_under_its_region(self):
        rows, _t = nc.routes_rows([path('MD4BBS', 'MD3BBS'), path('MD5BBS', 'MD3BBS', 4)], self.P, NOW)
        self.assertEqual(rows, [('#AB.DEU.EU', 'R', 'MD3BBS', 3, 1, 2)])

    def test_not_a_partner_own_call_bad_values(self):
        rows, _t = nc.routes_rows([path('MD4BBS', 'MD9XYZ')] * 2 + [path('MD2BBS', 'MD3BBS')] * 2 +
                                  [dict(path('MD4BBS', 'MD3BBS'), lastUpdate='x')] * 2 +
                                  [dict(path('MD4BBS', 'MD3BBS'), hops='?')] * 2 +
                                  [path('10.0.0.1', 'MD3BBS')] * 2, self.P, NOW, own_call='MD2BBS-1')
        self.assertEqual(rows, [])

    def test_limit_and_trunc(self):
        paths = [path(f'MD{n % 10}B{chr(65 + n // 260)}{chr(65 + n // 10 % 26)}', 'MD3BBS') for n in range(450)] * 2
        rows, trunc = nc.routes_rows(paths, self.P, NOW)
        self.assertEqual((len(rows), trunc), (400, True))

    def test_rows_build_a_block(self):
        rows, _t = nc.routes_rows([path('MD4BBS', 'MD3BBS')] * 2, self.P, NOW)
        head = dict(call='MD2BBS', bbs='MD2BBS.#AB.DEU.EU', sw='PoPT/2.127.90', kind='routes', seq='1k',
                    gen='2026-12-29T12:00Z')
        status, block = bbs_netx.parse(bbs_netx.build(head, nc.encode('routes', rows)))
        self.assertEqual((status, block['rows']), ('ok', [('r.1', 'MD4BBS,B,MD3BBS,2,1,2')]))


class TestLinksRows(unittest.TestCase):

    def test_rule_i_ip_medium_one_per_call(self):
        cands = [dict(call='MD3BBS', ltype='N', medium='R', state='1', ok_pct=90, age_d=0),
                 dict(call='md3bbs', ltype='F', medium='I', state='0', ok_pct=50, age_d=2),
                 dict(call='MD8USR', ltype='D', medium='R', state='1', ok_pct=None, age_d=1),
                 dict(call='10.0.0.1', ltype='F'), dict(call='MD7NOD', ltype='X')]
        infra = {'MD3BBS', 'MD7NOD'}.__contains__
        rows, _t = nc.links_rows(cands, infra)
        self.assertEqual(rows, [('MD3BBS', 'F', '', '0', '50', '2')])
        rows, _t = nc.links_rows(cands, infra, tell_ip=True)
        self.assertEqual(rows[0][2], 'I')


class TestDiff(unittest.TestCase):
    R = [('MD4BBS', 'B', 'MD3BBS', 2, 1, 5), ('#AB.DEU.EU', 'R', 'MD3BBS', 3, 4, 2)]
    L = [('MD3BBS', 'F', 'R', '1', '90', '0')]

    def test_each_trigger(self):
        old = nc.snapshot('routes', self.R)
        for i, value in ((1, 'R'), (2, 'MD7BBS'), (3, 3)):
            rows = [tuple(value if n == i else v for n, v in enumerate(self.R[0]))] + self.R[1:]
            self.assertEqual(nc.diff('routes', old, rows), ([rows[0]], []), i)
        self.assertEqual(nc.diff('routes', old, self.R[:1]), ([], ['#AB.DEU.EU']))
        new = self.R + [('MD5BBS', 'B', 'MD3BBS', 1, 0, 2)]
        self.assertEqual(nc.diff('routes', old, new), ([new[2]], []))
        oldl = nc.snapshot('links', self.L)
        for i, value in ((1, 'N'), (2, ''), (3, '0')):
            rows = [tuple(value if n == i else v for n, v in enumerate(self.L[0]))]
            self.assertEqual(nc.diff('links', oldl, rows)[0], rows, i)

    def test_drift_never(self):
        old = nc.snapshot('routes', self.R)
        drift = [r[:4] + (r[4] + 9, r[5] + 7) for r in self.R]
        self.assertEqual(nc.diff('routes', old, drift), ([], []))
        oldl = nc.snapshot('links', self.L)
        self.assertEqual(nc.diff('links', oldl, [self.L[0][:4] + ('12', '30')]), ([], []))


class TestPlan(unittest.TestCase):
    R = [(f'MD{n}BBS', 'B', 'MD3BBS', 2, 1, 5) for n in range(4, 10)]

    def test_none_delta_whole(self):
        old = nc.snapshot('routes', self.R)
        self.assertEqual(nc.plan('routes', self.R, old, 7), ('none', []))
        rows = self.R[:5] + [('MD9BBS', 'B', 'MD7BBS', 2, 1, 5)]
        self.assertEqual(nc.plan('routes', rows, old, 7), ('delta', [('r.1', 'MD9BBS,B,MD7BBS,2,1,5')]))
        self.assertEqual(nc.plan('routes', self.R[:5], old, 7), ('delta', [('rx.1', 'MD9BBS')]))
        many = [r[:2] + ('MD7BBS',) + r[3:] for r in self.R[:4]] + self.R[4:]
        kind, out = nc.plan('routes', many, old, 7)
        self.assertEqual((kind, len(out)), ('whole', 6))
        self.assertEqual(nc.plan('routes', rows, old, None)[0], 'whole')
        self.assertEqual(nc.plan('routes', rows, None, 7)[0], 'whole')

    def test_delta_block_round_trip(self):
        head = dict(call='MD2BBS', bbs='MD2BBS.#AB.DEU.EU', sw='PoPT/2.127.90', kind='links', seq='1m',
                    gen='2026-12-29T12:00Z', delta='1k')
        rows = nc.encode('links', [('MD3BBS', 'F', 'R', '0', '', '1')], ['MD7NOD'])
        status, block = bbs_netx.parse(bbs_netx.build(head, rows))
        self.assertEqual((status, block['head']['delta'], block['rows'], block['gone']),
                         ('ok', '1k', [('l.1', 'MD3BBS,F,R,0,,1')], [('lx.1', 'MD7NOD')]))

    def test_gone_rows_only_in_a_delta_of_their_kind(self):
        head = dict(call='MD2BBS', bbs='MD2BBS.#AB.DEU.EU', sw='PoPT/2.127.90', kind='links', seq='1m',
                    gen='2026-12-29T12:00Z')
        with self.assertRaises(ValueError):
            bbs_netx.build(head, [('lx.1', 'MD7NOD')])
        with self.assertRaises(ValueError):
            bbs_netx.build(dict(head, delta='1k'), [('rx.1', 'MD7NOD')])
        with self.assertRaises(ValueError):
            bbs_netx.build(dict(head, kind='udb', delta='1k'))
        text = bbs_netx.build(dict(head, delta='1k'), [('lx.1', 'MD7NOD')]).replace('delta=1k\n', '')
        lines = text.split('\n')[1:-1]
        body = [ln for ln in lines if not ln.startswith(('lines=', 'crc='))]
        body.append(f'lines={len(body)}')
        from core.notify.status_block import checksum
        body.append(f'crc={checksum(body)}')
        status, why = bbs_netx.parse('\n'.join([bbs_netx.BEGIN] + body + [bbs_netx.END]))
        self.assertEqual((status, why), ('damaged', 'row of another kind'))


class TestThrottle(unittest.TestCase):

    def test_quiet_time_and_new_change(self):
        t = nc.ChangeThrottle(30)
        self.assertEqual(t.state(NOW), 'idle')
        t.note_change(NOW)
        self.assertEqual(t.state(NOW + 29 * 60), 'change_wait')
        t.note_change(NOW + 29 * 60)                 # a further change restarts the quiet time
        self.assertEqual(t.state(NOW + 31 * 60), 'change_wait')
        self.assertEqual(t.state(NOW + 59 * 60), 'due')

    def test_daily_cap_utc_day(self):
        t = nc.ChangeThrottle(10)
        t.note_change(NOW)
        t.sent(NOW + 600)
        t.note_change(NOW + 700)
        self.assertEqual(t.state(NOW + 2 * 3600), 'change_wait')
        self.assertEqual(t.state(NOW + 12 * 3600 + 60), 'due')        # next UTC day (NOW is 12:00 UTC)

    def test_went_back_and_interval(self):
        t = nc.ChangeThrottle(10)
        t.note_change(NOW)
        t.went_back()
        self.assertEqual((t.state(NOW + 3600), t.sent_n), ('idle', 0))
        t.note_change(NOW)
        self.assertEqual(t.state(NOW + 3600, interval_due=NOW + 20 * 3600), 'change_wait')
        self.assertEqual(t.state(NOW + 3600, interval_due=NOW + 26 * 3600), 'due')
        t.whole_run_sent()
        self.assertEqual(t.state(NOW + 3600), 'idle')

    def test_quiet_range_and_state_round_trip(self):
        self.assertEqual((nc.ChangeThrottle(1).quiet, nc.ChangeThrottle(999).quiet, nc.ChangeThrottle('x').quiet),
                         (600, 14400, 1800))
        t = nc.ChangeThrottle(10)
        t.note_change(NOW)
        t.sent(NOW)
        again = nc.ChangeThrottle.from_dict(t.to_dict(), 10)
        self.assertEqual(again.to_dict(), t.to_dict())
        bad = nc.ChangeThrottle.from_dict({'last_change': True, 'sent_day': 5, 'sent_n': -1})
        self.assertEqual(bad.to_dict(), {'last_change': None, 'sent_day': '', 'sent_n': 0})
        self.assertEqual(nc.ChangeThrottle.from_dict(None).to_dict()['sent_n'], 0)

    def test_last_change_ahead_dropped(self):
        """ SECURITY>KOORDINATION-839 KANN 1: a last_change over a day ahead would hold a change back for ever """
        ok = nc.ChangeThrottle.from_dict({'last_change': NOW + 3600}, 10, now=NOW)
        self.assertEqual(ok.last_change, NOW + 3600)
        for bad in (NOW + 86401, float('nan'), 10 ** 12):
            with self.subTest(bad=bad):
                self.assertIsNone(nc.ChangeThrottle.from_dict({'last_change': bad}, 10, now=NOW).last_change)


if __name__ == '__main__':
    unittest.main()
