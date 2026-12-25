"""NNTP news feed on a real (memory) SQLite DB (KOORDINATION>BBS-141, bbs_nntp.md 2.3, 3.3-3.6, 6.3):
sql_db/db_bbs_nntp.py, bbs/mail_server/newsfeed.py and maildrop.render(news=...). Own tests of DEV-BBS;
invented calls and bulletins only."""
import unittest
from datetime import datetime

from bbs.mail_server import newsfeed as nf
from bbs.mail_server.maildrop import MaildropOff, render
from db_fixtures import lock_is_free, make_memory_db

OWN, OWN_BBS = 'MD1BOX', 'MD1BOX.#NRW.DEU.EU'


def add(db, n, typ='B', rubric='AMSAT', dist='WW', flag='IN', msg=b'Zeile 1\rZeile 2\r', subject=b'Betreff',
        size=None):
    rx = datetime(2026, 12, 25, 10, n % 60).strftime('%Y-%m-%d %H:%M:%S')
    bid = f'{n}_MD2BBS'
    db.db.conn.execute(
        "INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, time, "
        "rx_time, new, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (bid, 'MD2ABC', 'MD2BBS.#NRW.DEU.EU', rubric, dist, len(msg) if size is None else size, subject,
         b'R:261225/0958 @:MD2BBS.#NRW.DEU.EU', msg, rx, rx, 1, flag, typ))
    return bid


class World:
    def __init__(self, cfg=None):
        self.db = db = make_memory_db(with_data=False)
        self.a1 = add(db, 1)
        self.p = add(db, 2, typ='P', rubric='MD1XYZ')       # a PN is never in a group, also not by BID
        self.d1 = add(db, 3, rubric='DX', dist='EU')
        self.dl = add(db, 4, flag='DL')
        self.h = add(db, 5, flag='H')
        self.a2 = add(db, 6, msg='\u00e4\u00f6\r'.encode('utf-8') * 3)     # CR counted in bytes
        self.bad = add(db, 7, rubric='A-B')                  # no valid group name
        self.hid = add(db, 8, rubric='ALLE')
        db.db.conn.commit()
        self.clock = [1000.0]
        self.cfg = dict({'group_prefix': 'bbs', 'hide_rubrics': ['ALLE'], 'max_size': 2 * 1024 * 1024}, **(cfg or {}))
        self.feed = nf.Newsfeed(db, OWN, OWN_BBS, self.cfg, clock=lambda: self.clock[0])


class TestDB(unittest.TestCase):
    def test_groups_bulletins_only(self):
        w = World()
        rows = w.db.bbs_nntp_groups()
        self.assertEqual([r[:4] for r in rows], [('A-B', 1, 7, 7), ('ALLE', 1, 8, 8), ('AMSAT', 2, 1, 6),
                                                 ('DX', 1, 3, 3)])
        self.assertTrue(lock_is_free(w.db))

    def test_numbers_and_range(self):
        w = World()
        self.assertEqual(w.db.bbs_nntp_numbers('AMSAT'), [1, 6])
        self.assertEqual(w.db.bbs_nntp_numbers('AMSAT', 2, 6), [6])
        self.assertEqual(w.db.bbs_nntp_numbers('AMSAT', limit=1), [6])      # the newest kept
        self.assertEqual(w.db.bbs_nntp_numbers('MD1XYZ'), [])

    def test_over_from_row(self):
        w = World()
        rows = w.db.bbs_nntp_over('AMSAT')
        self.assertEqual([(r[0], r[9], r[10]) for r in rows], [(1, 16, 2), (6, 15, 3)])     # size, CR in bytes

    def test_get_and_bid(self):
        w = World()
        self.assertEqual(w.db.bbs_nntp_get(2), ())                          # the PN
        self.assertEqual(w.db.bbs_nntp_by_bid(w.p), ())
        self.assertEqual(w.db.bbs_nntp_by_bid(w.dl), ())
        self.assertEqual(w.db.bbs_nntp_get(1, 'DX'), ())                    # not in this group
        self.assertEqual(w.db.bbs_nntp_get(1, 'AMSAT')[1], w.a1)
        self.assertEqual(w.db.bbs_nntp_by_bid(w.d1)[0], 3)
        self.assertEqual(w.db.bbs_nntp_by_bid('%'), ())                     # bound, never LIKE
        self.assertEqual(w.db.bbs_nntp_by_bid('x' * 41), ())
        self.assertEqual(w.db.bbs_nntp_over_bid(w.a2)[0], 6)
        self.assertEqual(w.db.bbs_nntp_over_bid(w.p), ())


class TestFeed(unittest.TestCase):
    def test_groups_named_hidden_skipped(self):
        w = World()
        self.assertEqual([g.name for g in w.feed.groups()], ['bbs.amsat', 'bbs.dx'])
        self.assertEqual(w.feed.skipped, 1)
        grp = w.feed.group('BBS.AMSAT')
        self.assertEqual((grp.rubric, grp.count, grp.low, grp.high), ('AMSAT', 2, 1, 6))
        self.assertIsNone(w.feed.group('bbs.alle'))

    def test_group_cache(self):
        w = World()
        w.feed.groups()
        add(w.db, 9, rubric='WX')
        w.clock[0] += nf.GROUPS_TTL - 1
        self.assertIsNone(w.feed.group('bbs.wx'))
        w.clock[0] += 2
        self.assertIsNotNone(w.feed.group('bbs.wx'))

    def test_db_off(self):
        w = World()
        w.feed.groups()
        w.feed._db = None
        self.assertEqual(len(w.feed.groups()), 2)       # within the cache time
        w.clock[0] += 100
        with self.assertRaises(MaildropOff):            # DB off: 403, also with an old list (spec 5)
            w.feed.groups()
        feed = nf.Newsfeed(None, OWN, OWN_BBS, w.cfg)
        with self.assertRaises(MaildropOff):
            feed.groups()

    def test_stat_step(self):
        w = World()
        grp = w.feed.group('bbs.amsat')
        self.assertEqual(w.feed.stat(grp), (2, 1, 6))
        self.assertEqual((w.feed.step(grp, 1), w.feed.step(grp, 6), w.feed.step(grp, 6, False)), (6, 0, 1))
        w.db.db.conn.execute("UPDATE pms_in_msg SET flag = 'DL' WHERE to_call = 'AMSAT';")
        self.assertEqual(w.feed.stat(grp), (0, 7, 6))                  # RFC 3977 6.1.1: empty group

    def test_newgroups(self):
        from datetime import timezone
        w = World()
        since = datetime(2026, 12, 25, 10, 2).astimezone(timezone.utc)
        self.assertEqual([g.name for g in w.feed.newgroups(since)], ['bbs.dx'])

    def test_prefix(self):
        w = World({'group_prefix': 'pr2'})
        self.assertEqual(w.feed.groups()[0].name, 'pr2.amsat')

    def test_article(self):
        w = World()
        num, name, data = w.feed.article(1, w.feed.group('bbs.amsat'))
        self.assertEqual((num, name), (1, 'bbs.amsat'))
        head = data.split(b'\r\n\r\n')[0].decode()
        self.assertIn('Path: MD1BOX!not-for-mail\r\n', head)
        self.assertIn('Newsgroups: bbs.amsat\r\n', head)
        self.assertIn('Message-ID: <1_MD2BBS@MD1BOX.popt.invalid>\r\n', head)
        self.assertIn('Distribution: ww\r\n', head)
        self.assertIn('X-BBS-Rubric: AMSAT\r\nX-BBS-Dist: WW\r\n', head)
        self.assertIn('X-BBS-Type: B\r\n', head)
        self.assertIn('Lines: 2', head)
        for name_ in ('Return-Path', 'Received', 'To:'):
            self.assertNotIn(name_, head)
        self.assertIsNone(w.feed.article(2))                    # PN
        self.assertIsNone(w.feed.article(8))                    # hidden rubric
        self.assertIsNone(w.feed.article(7))                    # no valid group name
        self.assertIsNone(w.feed.article_by_bid(w.p))
        self.assertEqual(w.feed.article_by_bid(w.d1)[:2], (3, 'bbs.dx'))

    def test_over_fields(self):
        w = World()
        rows = w.feed.over(w.feed.group('bbs.amsat'))
        num, fields = rows[0]
        self.assertEqual(num, 1)
        self.assertEqual(fields['subject'], 'Betreff')
        self.assertEqual(fields['from'], 'MD2ABC <MD2ABC@MD2BBS.#NRW.DEU.EU>')
        self.assertEqual(fields['message-id'], '<1_MD2BBS@MD1BOX.popt.invalid>')
        self.assertEqual((fields[':bytes'], fields[':lines']), ('16', '2'))
        self.assertEqual(fields['xref'], 'MD1BOX bbs.amsat:1')
        self.assertEqual(w.feed.over_bid(w.a2)[0], 6)
        self.assertIsNone(w.feed.over_bid(w.hid))
        self.assertIsNone(w.feed.over_bid(w.p))

    def test_over_never_renders(self):
        w = World()
        calls = []
        orig = nf.render
        nf.render = lambda *a, **k: calls.append(1) or orig(*a, **k)
        self.addCleanup(setattr, nf, 'render', orig)
        w.feed.over(w.feed.group('bbs.amsat'))
        w.feed.over_bid(w.a1)
        self.assertEqual(calls, [])

    def test_over_field_no_tab_crlf(self):
        w = World()
        bid = add(w.db, 10, subject=b'a\tb\r\nX-Evil: 1')
        _num, fields = w.feed.over_bid(bid)
        self.assertNotIn('\t', ''.join(fields.values()))
        self.assertNotIn('\r', ''.join(fields.values()))
        self.assertNotIn('\n', ''.join(fields.values()))
        self.assertEqual(nf._field('a\tb\r\nc'), 'a bc')


class TestRenderPop3Unchanged(unittest.TestCase):
    def test_pop3_header_order(self):
        row = (5, '5_MD2BBS', 'MD2ABC', 'MD2BBS.#NRW.DEU.EU', 'MD1XYZ', 'MD1BOX.#NRW.DEU.EU', b'Hallo',
               b'R:261225/0958 @:MD2BBS', b'Text\r', '2026-12-25 10:00:00', '2026-12-25 10:01:00')
        head = render(row, OWN, OWN_BBS, boundary_key='k').split(b'\r\n\r\n')[0].decode().split('\r\n')
        self.assertEqual([h.split(':')[0] for h in head],
                         ['Return-Path', 'Received', 'Message-ID', 'Date', 'From', 'To', 'Subject', 'MIME-Version',
                          'Content-Type', 'Content-Transfer-Encoding', 'X-BBS-BID', 'X-BBS-Path', 'X-BBS-Type'])
        self.assertIn('X-BBS-Type: P', head)


class TestNames(unittest.TestCase):
    def test_wildmat(self):
        m = nf.wildmat
        self.assertTrue(m('bbs.*', 'bbs.amsat'))
        self.assertTrue(m('*', 'bbs.dx'))
        self.assertFalse(m('bbs.*,!bbs.dx', 'bbs.dx'))
        self.assertTrue(m('!bbs.dx,bbs.*', 'bbs.dx'))           # the last matching item decides
        self.assertTrue(m('bbs.?x', 'bbs.dx'))
        self.assertFalse(m('bbs.?', 'bbs.dx'))
        self.assertFalse(m('bbs.[a]*', 'bbs.amsat'))            # '[' is an ordinary character
        self.assertTrue(m('bbs.[a]*', 'bbs.[a]msat'))
        self.assertTrue(m('*a*b*c*', 'xaybzc'))
        self.assertFalse(m('*a*b*c*d', 'a' * 60 + 'bc'))

    def test_wildmat_limits(self):
        ok = nf.wildmat_ok
        self.assertTrue(ok('bbs.*'))
        self.assertFalse(ok(''))
        self.assertFalse(ok('a' * 65))
        self.assertFalse(ok('*' * 9))
        self.assertFalse(ok(','.join(['a'] * 9)))
        self.assertFalse(ok('bbs. x'))
        self.assertFalse(ok('bbs.\xe4'))

    def test_parse_msgid(self):
        p = nf.parse_msgid
        self.assertEqual(p('<1_MD2BBS@MD1BOX.popt.invalid>', OWN), '1_MD2BBS')
        self.assertEqual(p('<1_MD2BBS@md1box.POPT.invalid>', OWN), '1_MD2BBS')
        self.assertEqual(p('<1_MD2BBS@example.org>', OWN), '')
        for bad in ('1_MD2BBS', '<>', '<a b@MD1BOX.popt.invalid>', '<a>b@MD1BOX.popt.invalid>', None,
                    '<' + 'x' * 240 + '@MD1BOX.popt.invalid>'):
            self.assertIsNone(p(bad, OWN), bad)


if __name__ == '__main__':
    unittest.main()
