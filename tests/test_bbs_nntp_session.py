"""NNTP reader session, connection and manager (KOORDINATION>BBS-141, doc/protokolle/bbs_nntp.md 3, 4, 5, 6):
own tests of DEV-BBS on a memory SQLite DB with the fakes of the POP3 tests. No socket, no Tk; invented calls."""
import unittest

from bbs.mail_server import nntp_session as ns
from bbs.mail_server.newsfeed import Newsfeed
from bbs.mail_server.nntp_conn import NntpConn
from db_fixtures import make_memory_db
from pop3_fakes import FakeAuth, FakeSec
from test_bbs_nntp_feed import OWN, OWN_BBS, add

PW = 'geheim-beispiel'


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def world(cfg=None, rows=3):
    db = make_memory_db(with_data=False)
    for n in range(1, rows + 1):
        add(db, n)
    db.db.conn.commit()
    clock = Clock()
    cfg = dict({'allow_plain': False, 'group_prefix': 'bbs', 'hide_rubrics': [], 'max_conn_call': 3,
                'max_over': 1000, 'max_size': 2 * 1024 * 1024, 'render_budget': 32 * 1024 * 1024,
                'idle_auth': 180, 'idle_trans': 600}, **(cfg or {}))
    feed = Newsfeed(db, OWN, OWN_BBS, cfg, clock=clock)
    ctx = ns.NntpContext(FakeSec(), FakeAuth({'MD1XYZ': (PW, True)}), feed, cfg, clock=clock)
    return ctx, db, clock


def code(reply) -> bytes:
    return reply.data[:3]


def logged_in(ctx, ip='127.0.0.1'):
    s = ns.NntpSession(ctx, ip)
    s.handle(b'AUTHINFO USER MD1XYZ')
    reply = s.handle(b'AUTHINFO PASS ' + PW.encode())
    assert code(reply) == b'281', reply
    return s


class TestParse(unittest.TestCase):
    def test_range(self):
        self.assertEqual(ns.parse_range('5'), (5, 5))
        self.assertEqual(ns.parse_range('5-'), (5, None))
        self.assertEqual(ns.parse_range('5-9'), (5, 9))
        for bad in ('', '-5', 'a', '5-x', '1' * 11):
            self.assertIsNone(ns.parse_range(bad), bad)

    def test_newgroups_time(self):
        when = ns.parse_newgroups_time('20261225', '100000', True)
        self.assertEqual((when.year, when.hour, when.utcoffset().total_seconds()), (2026, 10, 0))
        self.assertEqual(ns.parse_newgroups_time('261225', '100000', True).year, 2026)
        self.assertIsNone(ns.parse_newgroups_time('2026122', '100000', False))
        self.assertIsNone(ns.parse_newgroups_time('20261340', '100000', False))


class TestSession(unittest.TestCase):
    def test_before_login(self):
        ctx, _db, _c = world()
        s = ns.NntpSession(ctx, '127.0.0.1')
        self.assertEqual(s.greeting()[:3], b'201')
        self.assertIn(b'AUTHINFO USER', s.handle(b'CAPABILITIES').data)
        self.assertEqual(code(s.handle(b'GROUP bbs.amsat')), b'480')
        self.assertEqual(code(s.handle(b'MODE STREAM')), b'500')
        self.assertEqual(code(s.handle(b'AUTHINFO PASS x')), b'482')
        self.assertEqual(code(s.handle(b'AUTHINFO SASL PLAIN')), b'501')

    def test_foreign_plain_483(self):
        ctx, _db, _c = world()
        s = ns.NntpSession(ctx, '192.0.2.7')
        self.assertNotIn(b'AUTHINFO', s.handle(b'CAPABILITIES').data)
        self.assertEqual(code(s.handle(b'AUTHINFO USER MD1XYZ')), b'483')

    def test_login_delay_and_capabilities_after(self):
        ctx, _db, _c = world()
        s = ns.NntpSession(ctx, '127.0.0.1')
        self.assertEqual(code(s.handle(b'AUTHINFO USER MD1XYZ')), b'381')
        reply = s.handle(b'AUTHINFO PASS ' + PW.encode())
        self.assertEqual((code(reply), reply.delay), (b'281', ns.PASS_DELAY))
        capa = s.handle(b'CAPABILITIES').data
        self.assertNotIn(b'AUTHINFO', capa)
        self.assertNotIn(b'STARTTLS', capa)
        self.assertEqual(code(s.handle(b'AUTHINFO USER MD1XYZ')), b'502')

    def test_group_article_next(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        self.assertEqual(s.handle(b'GROUP bbs.amsat').data, b'211 3 1 3 bbs.amsat\r\n')
        self.assertEqual(s.handle(b'NEXT').data[:6], b'223 2 ')
        self.assertEqual(s.handle(b'LAST').data[:6], b'223 1 ')
        self.assertEqual(code(s.handle(b'LAST')), b'422')
        art = s.handle(b'ARTICLE')
        self.assertTrue(art.data.startswith(b'220 1 <1_MD2BBS@MD1BOX.popt.invalid>\r\n'))
        self.assertTrue(art.data.endswith(b'\r\n.\r\n'))
        head = s.handle(b'HEAD 2').data
        self.assertIn(b'Newsgroups: bbs.amsat\r\n', head)
        self.assertNotIn(b'Zeile 1', head)
        self.assertIn(b'Zeile 1', s.handle(b'BODY 2').data)
        self.assertEqual(code(s.handle(b'ARTICLE 99')), b'423')
        self.assertEqual(code(s.handle(b'ARTICLE <99_MD2BBS@MD1BOX.popt.invalid>')), b'430')

    def test_by_msgid_number_only_in_current_group(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        self.assertEqual(s.handle(b'STAT <2_MD2BBS@MD1BOX.popt.invalid>').data[:6], b'223 0 ')
        s.handle(b'GROUP bbs.amsat')
        self.assertEqual(s.handle(b'STAT <2_MD2BBS@MD1BOX.popt.invalid>').data[:6], b'223 2 ')

    def test_no_group_412(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        for line in (b'ARTICLE 1', b'NEXT', b'OVER 1-', b'LISTGROUP'):
            self.assertEqual(code(s.handle(line)), b'412', line)
            s.errors = 0

    def test_over_and_hdr(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        s.handle(b'GROUP bbs.amsat')
        lines = s.handle(b'OVER 2-').data.split(b'\r\n')
        self.assertEqual(lines[0][:3], b'224')
        self.assertEqual([ln.split(b'\t')[0] for ln in lines[1:-2]], [b'2', b'3'])
        self.assertEqual(len(lines[1].split(b'\t')), 9)
        self.assertEqual(lines[1].split(b'\t')[8], b'Xref: MD1BOX bbs.amsat:2')     # RFC 3977 8.3.2: with the name
        self.assertIn(b'\r\n2 MD1BOX bbs.amsat:2\r\n', s.handle(b'HDR Xref 2').data)       # HDR: the value only
        self.assertEqual(code(s.handle(b'HDR X-BBS-Path 1-')), b'503')
        self.assertIn(b'\r\n1 Betreff\r\n', s.handle(b'HDR Subject 1-').data)
        self.assertEqual(code(s.handle(b'OVER 50-60')), b'423')

    def test_xhdr_is_hdr_with_221(self):
        """ RFC 2980 2.6 (BBS-144 K1): XHDR gives the lines of HDR, code 221; its errors are those of HDR """
        ctx, _db, _c = world()
        s = logged_in(ctx)
        s.handle(b'GROUP bbs.amsat')
        hdr, xhdr = s.handle(b'HDR Subject 1-').data, s.handle(b'XHDR Subject 1-').data
        self.assertEqual(xhdr[:4], b'221 ')
        self.assertEqual(xhdr.split(b'\r\n', 1)[1], hdr.split(b'\r\n', 1)[1])
        self.assertEqual(code(s.handle(b'XHDR X-BBS-Path 1-')), b'503')
        self.assertEqual(code(s.handle(b'XHDR')), b'501')

    def test_max_over_newest(self):
        ctx, _db, _c = world({'max_over': 100}, rows=105)
        s = logged_in(ctx)
        s.handle(b'GROUP bbs.amsat')
        body = s.handle(b'LISTGROUP').data.split(b'\r\n')[1:-2]
        self.assertEqual((len(body), body[0], body[-1]), (100, b'6', b'105'))

    def test_list_wildmat(self):
        ctx, db, _c = world()
        add(db, 10, rubric='TEST')
        s = logged_in(ctx)
        self.assertNotIn(b'bbs.test', s.handle(b'LIST ACTIVE bbs.*,!bbs.test').data)
        self.assertIn(b'bbs.test 4 4 n', s.handle(b'LIST ACTIVE !bbs.test,bbs.*').data)
        self.assertEqual(code(s.handle(b'LIST ACTIVE ' + b'*' * 9)), b'501')
        self.assertIn(b'bbs.amsat\tRubrik AMSAT', s.handle(b'LIST NEWSGROUPS').data)
        self.assertIn(b'\r\n:bytes\r\n', s.handle(b'LIST OVERVIEW.FMT').data)

    def test_newgroups(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        self.assertIn(b'bbs.amsat', s.handle(b'NEWGROUPS 20261201 000000').data)
        self.assertNotIn(b'bbs.amsat', s.handle(b'NEWGROUPS 20270101 000000').data)
        self.assertEqual(code(s.handle(b'NEWGROUPS 2026 1')), b'501')

    def test_errors(self):
        ctx, _db, _c = world()
        s = ns.NntpSession(ctx, '127.0.0.1')
        for _ in range(4):
            s.handle(b'FOOBAR')
            s.handle(b'CAPABILITIES')
            s.handle(b'AUTHINFO USER MD1XYZ')
        self.assertFalse(s.handle(b'DATE').close)
        self.assertTrue(s.handle(b'FOOBAR').close)                     # before the login nothing resets
        s = ns.NntpSession(ctx, '127.0.0.1')
        for _ in range(4):
            s.handle(b'MODE STREAM')                                    # a feed bot: counted also before login
            s.handle(b'MODE READER')
        self.assertTrue(s.handle(b'MODE STREAM').close)

    def test_post_and_db_off_not_counted(self):
        ctx, db, _c = world()
        s = logged_in(ctx)
        for _ in range(8):
            self.assertEqual(code(s.handle(b'POST')), b'440')
        ctx.feed._db = None
        for _ in range(8):
            reply = s.handle(b'GROUP bbs.amsat')
            self.assertEqual(code(reply), b'403')
            self.assertFalse(reply.close)

    def test_render_budget_and_cache(self):
        ctx, db, clock = world({'render_budget': 4 * 1024 * 1024}, rows=0)
        for n in range(1, 7):
            add(db, n, msg=b'x' * 70 + b'\r' * 1 + b'y' * 70 * 15000)
        s = logged_in(ctx)
        s.handle(b'GROUP bbs.amsat')
        answers = [code(s.handle(f'ARTICLE {n}'.encode())) for n in range(1, 7)]
        self.assertEqual(answers[0], b'220')
        self.assertIn(b'403', answers)
        last_ok = max(i for i, a in enumerate(answers, 1) if a == b'220')
        self.assertEqual(code(s.handle(f'BODY {last_ok}'.encode())), b'222')       # cached, no new render
        clock.now += ns.RENDER_WINDOW + 1
        self.assertEqual(code(s.handle(b'ARTICLE 6')), b'220')

    def test_render_budget_overshoot_one_article(self):
        """ spec 3.6 (BBS-144 K2): the budget is charged after rendering - the article that crosses it is still
        given out (overshoot at most max_size), the next rendering command gets 403 """
        ctx, db, _clock = world({'render_budget': 4 * 1024 * 1024}, rows=0)
        for n in range(1, 5):
            add(db, n, msg=b'z' * 1500 * 1024)
        s = logged_in(ctx)
        s.handle(b'GROUP bbs.amsat')
        self.assertEqual([code(s.handle(f'BODY {n}'.encode())) for n in range(1, 5)],
                         [b'222', b'222', b'222', b'403'])

    def test_reading_changes_nothing(self):
        ctx, db, _c = world()
        before = db.db.conn.execute('SELECT * FROM pms_in_msg ORDER BY MSGID').fetchall()
        s = logged_in(ctx)
        for line in (b'GROUP bbs.amsat', b'ARTICLE 1', b'BODY 2', b'OVER 1-', b'QUIT'):
            s.handle(line)
        self.assertEqual(db.db.conn.execute('SELECT * FROM pms_in_msg ORDER BY MSGID').fetchall(), before)

    def test_call_limit(self):
        ctx, _db, _c = world({'max_conn_call': 2})
        a, b = logged_in(ctx, '127.0.0.1'), logged_in(ctx, '127.0.0.2')
        c = ns.NntpSession(ctx, '127.0.0.3')
        c.handle(b'AUTHINFO USER MD1XYZ')
        reply = c.handle(b'AUTHINFO PASS ' + PW.encode())
        self.assertEqual((code(reply), reply.close), (b'400', True))
        self.assertEqual(ctx.sec.kinds('login_fail'), [])
        self.assertEqual(ctx.sec.kinds('report'), [])                  # a right password: no scanner report
        a.handle(b'QUIT')
        self.assertEqual(code(logged_in(ctx, '127.0.0.4').handle(b'DATE')), b'111')
        self.assertFalse(b.state == ns.CLOSED)

    def test_scanner_reports(self):
        ctx, _db, _c = world()
        s = ns.NntpSession(ctx, '127.0.0.1')
        s.handle(b'AUTHINFO USER MD1XYZ')
        s.handle(b'QUIT')
        self.assertEqual([c[2] for c in ctx.sec.kinds('report')], ['decode_error'])
        s = ns.NntpSession(ctx, '127.0.0.1')
        s.end('shutdown')
        self.assertEqual(len(ctx.sec.kinds('report')), 1)

    def test_exception_ends_only_session(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        s.handle(b'GROUP bbs.amsat')
        ctx.feed.article = None             # a broken feed
        with self.assertLogs('PoPT', 'ERROR'):
            reply = s.handle(b'ARTICLE 1')
        self.assertTrue(reply.close)


class TestConn(unittest.TestCase):
    def conn(self, ctx):
        out = []
        c = NntpConn(ctx, '127.0.0.1', 50000, send=out.append, close=lambda: None, start_tls=lambda: None,
                     call_later=None, clock=ctx.clock)
        return c, out

    def test_line_512(self):
        ctx, _db, _c = world()
        c, out = self.conn(ctx)
        c.start()
        c.feed(b'DATE' + b' ' * 506 + b'\r\n')         # 512 bytes with CRLF
        self.assertEqual(out[-1][:3], b'111')
        c.feed(b'DATE' + b' ' * 507 + b'\r\n')
        self.assertEqual(out[-1], ns.E_LONG)
        self.assertFalse(c.closed)

    def test_idle_and_shutdown(self):
        ctx, _db, clock = world()
        c, out = self.conn(ctx)
        c.start()
        clock.now += 181
        c.tick()
        self.assertEqual((out[-1], c.closed), (ns.E_TIMEOUT, True))
        c, out = self.conn(ctx)
        c.start()
        c.shutdown()
        self.assertEqual(out[-1], b'400 server shutting down\r\n')


if __name__ == '__main__':
    unittest.main()
