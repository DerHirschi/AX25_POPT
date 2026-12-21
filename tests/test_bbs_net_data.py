""" PRIO 58c: network data from R: lines and the partner suggestion (bbs/bbs_net_data.py) """
import time
import unittest
from datetime import datetime, timezone

from bbs import bbs_net_data as nd

OWN = 'MD1BBS'


def ts(y, mo, d, h=0, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc).timestamp()


def r(call, stamp, regio='#ABC.XYZ.DEU.EU', bid=''):
    return f'R:{stamp}Z @:{call}.{regio} #:123 [Ort] $:{bid or "1_" + call}'


# newest first: MD3BBS got it from MD4BBS which got it from the origin MD5BBS
MAIL = [r('MD3BBS', '261220/1000'), r('MD4BBS', '261220/0930'), r('MD5BBS', '261220/0900', '#QQQ.ABC.NLD.EU')]
RX = ts(2026, 12, 20, 10, 30)


class FakeDB:
    def __init__(self):
        self.edges, self.origins, self.nodes = {}, {}, {}

    def bbs_net_edges_upsert(self, rows):
        for row in rows:
            self.edges[(row['day'], row['src_call'], row['dst_call'])] = dict(row)

    def bbs_net_origins_upsert(self, rows):
        for row in rows:
            self.origins[(row['day'], row['origin_call'], row['via_call'])] = dict(row)

    def bbs_net_node_upsert(self, call, address, src):
        self.nodes[call] = (address, src)

    def bbs_net_edges_since(self, day):
        return [v for k, v in self.edges.items() if k[0] >= day]

    def bbs_net_origins_since(self, day):
        return [v for k, v in self.origins.items() if k[0] >= day]


class TestParse(unittest.TestCase):
    def test_r_line(self):
        self.assertEqual(nd.parse_r_line(r('MD3BBS', '261220/1000')),
                         ('MD3BBS', 'MD3BBS.#ABC.XYZ.DEU.EU', ts(2026, 12, 20, 10, 0)))
        self.assertEqual(nd.parse_r_line(b'R:261220/1000z 2620@MD3BBS.#ABC.DEU.EU BPQK6')[0], 'MD3BBS')
        self.assertEqual(nd.parse_r_line('R:26xx20/1000Z @:MD3BBS.DEU.EU')[2], None)       # stamp unreadable
        for bad in ('Subject: x', 'R:261220/1000Z no host here', 'R:261220/1000Z @:NOT_A_CALL.EU', ''):
            self.assertIsNone(nd.parse_r_line(bad), bad)

    def test_hops_skip_noise_and_double_stamps(self):
        lines = [MAIL[0], MAIL[0], 'From: x', MAIL[1], MAIL[2]]
        self.assertEqual([h[0] for h in nd.hops_from_lines(lines)], ['MD3BBS', 'MD4BBS', 'MD5BBS'])

    def test_loop_guard(self):
        lines = [r(f'MD{i % 9 + 1}X{i:02d}', '261220/1000') for i in range(200)]
        self.assertEqual(len(nd.hops_from_lines(lines)), nd.HOPS_MAX)

    def test_analyse(self):
        edges, origin, nodes = nd.analyse_mail(MAIL, RX, OWN)
        self.assertEqual(edges, [('MD4BBS', 'MD3BBS', 1800), ('MD5BBS', 'MD4BBS', 1800), ('MD3BBS', OWN, 1800)])
        self.assertEqual(origin, ('MD5BBS', 'MD3BBS', 3, 5400))
        self.assertEqual(nodes[2], ('MD5BBS', 'MD5BBS.#QQQ.ABC.NLD.EU'))

    def test_negative_time_dropped_edge_counted(self):
        lines = [r('MD3BBS', '261220/0800'), r('MD4BBS', '261220/0930')]     # clock of MD3BBS wrong
        edges, origin, _ = nd.analyse_mail(lines, RX, OWN)
        self.assertEqual(edges[0], ('MD4BBS', 'MD3BBS', None))

    def test_own_stamp_ignored(self):
        edges, origin, _ = nd.analyse_mail([r(OWN, '261220/1020')] + MAIL, RX, OWN)
        self.assertEqual(origin[1:3], ('MD3BBS', 3))
        self.assertNotIn(OWN, [e[0] for e in edges])

    def test_no_r_lines(self):
        self.assertEqual(nd.analyse_mail(['x'], RX, OWN), ([], None, []))


class TestStore(unittest.TestCase):
    def test_collect_and_flush(self):
        st, db = nd.NetDayStore(OWN), FakeDB()
        self.assertTrue(st.add_mail(MAIL, RX, 'B'))
        self.assertTrue(st.add_mail(MAIL, RX + 60, 'P'))
        self.assertFalse(st.add_mail(['nothing'], RX))
        st.flush(db, now=RX)
        e = db.edges[('2026-12-20', 'MD3BBS', OWN)]
        self.assertEqual((e['n'], e['n_pn'], e['n_bl'], e['med_s'], e['max_s']), (2, 1, 1, 1830, 1860))
        o = db.origins[('2026-12-20', 'MD5BBS', 'MD3BBS')]
        self.assertEqual((o['n'], o['med_hops']), (2, 3))
        self.assertEqual(db.nodes['MD5BBS'][1], 'r')
        self.assertEqual(st.flush(db, now=RX), 0)                  # nothing changed

    def test_old_days_forgotten(self):
        st, db = nd.NetDayStore(OWN), FakeDB()
        st.add_mail(MAIL, RX)
        st.flush(db, now=RX + 86400)
        self.assertEqual(st.edge_rows(only_dirty=False), [])

    def test_bounded(self):
        st = nd.NetDayStore(OWN)
        for i in range(nd.DAY_KEYS_MAX + 50):
            call = f'MD{i % 9 + 1}' + chr(65 + i // 676 % 26) + chr(65 + i // 26 % 26) + chr(65 + i % 26)
            st.add_mail([r(call, '261220/1000')], RX)
        self.assertLessEqual(len(st._edges), nd.DAY_KEYS_MAX)
        self.assertGreater(st.dropped, 0)
        acc = nd._Acc()
        for i in range(500):
            acc.add(i)
        self.assertEqual(len(acc.samples), nd.SAMPLES_MAX)

    def test_restart_continues_counting(self):
        db = FakeDB()
        st = nd.NetDayStore(OWN)
        for _ in range(5):
            st.add_mail(MAIL, RX)
        st.flush(db, now=RX)
        st2 = nd.NetDayStore(OWN)                                   # restart
        st2.add_mail(MAIL, RX + 60, db=db)
        st2.flush(db, now=RX)
        self.assertEqual(db.edges[('2026-12-20', 'MD3BBS', OWN)]['n'], 6)
        self.assertEqual(db.origins[('2026-12-20', 'MD5BBS', 'MD3BBS')]['n'], 6)


def orows(origin, via, days, n, hops, med_s=600, start=ts(2026, 12, 1)):
    return [dict(day=nd.utc_day(start + i * 86400), origin_call=origin, via_call=via, n=n, med_hops=hops,
                 med_s=med_s) for i in range(days)]


NOW = ts(2026, 12, 21, 12)


class TestSuggest(unittest.TestCase):
    def test_direct(self):
        rows = orows('MD5BBS', 'MD3BBS', 10, 5, 3) + orows('MD3BBS', 'MD3BBS', 10, 5, 1)
        out = nd.suggest(rows, ['MD3BBS'], OWN, reachable=lambda c: 'netrom', now=NOW)
        self.assertEqual(len(out), 1)
        h = out[0]
        self.assertEqual((h['kind'], h['subject'], h['n'], h['saved_hops'], h['how'], h['via']),
                         ('direct', 'MD5BBS', 50, 2, 'netrom', 'MD3BBS'))
        self.assertEqual(h['share'], 0.5)

    def test_direct_needs_reachable_regular_and_far(self):
        rows = orows('MD5BBS', 'MD3BBS', 10, 5, 3)
        self.assertEqual(nd.suggest(rows, ['MD3BBS'], OWN, reachable=lambda c: '', now=NOW), [])
        self.assertEqual(nd.suggest(orows('MD5BBS', 'MD3BBS', 3, 20, 3), ['MD3BBS'], OWN,
                                    reachable=lambda c: 'mh', now=NOW), [])            # 3 days only
        self.assertEqual(nd.suggest(orows('MD5BBS', 'MD3BBS', 10, 5, 1), ['MD3BBS'], OWN,
                                    reachable=lambda c: 'mh', now=NOW), [])            # already 1 hop
        self.assertEqual(nd.suggest(rows, ['MD3BBS', 'MD5BBS'], OWN, reachable=lambda c: 'mh', now=NOW), [])
        old = orows('MD5BBS', 'MD3BBS', 10, 5, 3, start=ts(2026, 10, 1))               # outside the window
        self.assertEqual(nd.suggest(old, ['MD3BBS'], OWN, reachable=lambda c: 'mh', now=NOW), [])

    def test_direct_slow_one_between(self):
        rows = orows('MD5BBS', 'MD3BBS', 10, 5, 1, med_s=8 * 3600)
        out = nd.suggest(rows, ['MD3BBS'], OWN, reachable=lambda c: 'axip', now=NOW)
        self.assertEqual(out[0]['subject'], 'MD5BBS')

    def test_declined_quiet_then_back(self):
        rows = orows('MD5BBS', 'MD3BBS', 10, 5, 3)
        hints = {('direct', 'MD5BBS'): dict(state='declined', until_ts=nd.decline_until(NOW))}
        self.assertEqual(nd.suggest(rows, ['MD3BBS'], OWN, lambda c: 'mh', hints=hints, now=NOW), [])
        later = NOW + (nd.DECLINE_DAYS + 1) * 86400
        rows_later = orows('MD5BBS', 'MD3BBS', 10, 5, 3, start=later - 12 * 86400)
        self.assertEqual(len(nd.suggest(rows_later, ['MD3BBS'], OWN, lambda c: 'mh', hints=hints, now=later)), 1)
        hints = {('direct', 'MD5BBS'): dict(state='accepted')}
        self.assertEqual(nd.suggest(rows, ['MD3BBS'], OWN, lambda c: 'mh', hints=hints, now=NOW), [])

    def test_second_way(self):
        rows = orows('MD5BBS', 'MD3BBS', 10, 5, 1) + orows('MD6BBS', 'MD7BBS', 10, 5, 1)
        nodes = {'MD5BBS': 'MD5BBS.#QQQ.ABC.NLD.EU', 'MD6BBS': 'MD6BBS.#RRR.XYZ.DEU.EU'}
        out = nd.suggest(rows, ['MD3BBS', 'MD7BBS'], OWN, nodes=nodes, now=NOW)
        self.assertEqual(sorted(h['subject'] for h in out), ['ABC.NLD.EU', 'XYZ.DEU.EU'])
        rows += orows('MD8BBS', 'MD7BBS', 10, 5, 1)
        nodes['MD8BBS'] = 'MD8BBS.#QQQ.ABC.NLD.EU'
        out = nd.suggest(rows, ['MD3BBS', 'MD7BBS'], OWN, nodes=nodes, now=NOW)
        self.assertEqual([h['subject'] for h in out], ['XYZ.DEU.EU'])
        self.assertEqual(nd.suggest(rows[:10], ['MD3BBS'], OWN, nodes=nodes, now=NOW), [])   # one partner only

    def test_partner_bad(self):
        stats = {'MD3BBS': dict(mail_pn_rx=5, mail_bl_rx=5, mail_rx_rej=90, connect_c=20, connect_e=1),
                 'MD7BBS': dict(mail_pn_rx=50, mail_bl_rx=50, mail_rx_rej=10, connect_c=5, connect_e=15),
                 'MD9BBS': dict(mail_rx_rej=500)}                                   # no partner
        out = nd.suggest([], ['MD3BBS', 'MD7BBS'], OWN, statistics=stats, now=NOW)
        self.assertEqual([(h['subject'], h['reasons']) for h in out], [('MD3BBS', ['dup']), ('MD7BBS', ['conn'])])

    def test_region_of(self):
        self.assertEqual(nd.region_of('MD5BBS.#QQQ.ABC.NLD.EU'), 'ABC.NLD.EU')
        self.assertEqual(nd.region_of('MD5BBS.NLD.EU'), 'NLD.EU')
        self.assertEqual(nd.region_of('MD5BBS'), '')
        self.assertEqual(nd.region_of('MD5BBS.#Q.DEU.EU.WW'), 'Q.DEU.EU')


class TestNoTk(unittest.TestCase):
    def test_no_tk_import(self):
        import ast
        import inspect
        tree = ast.parse(inspect.getsource(nd))
        names = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse({'tkinter'} & (names | mods))


if __name__ == '__main__':
    unittest.main()
