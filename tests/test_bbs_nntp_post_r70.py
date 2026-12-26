"""PRIO 102 (R70, N176): NNTP POST through the acceptance of SMTP (doc/protokolle/bbs_nntp.md 10, bbs_smtp.md 7).
Own tests of DEV-BBS: the switch allow_post (off: 440 as before), POST only after login and only with TLS or from
this computer, exactly one offered group, the distributor (Distribution header or the first of web_bl_dist), the
rights SB, the shared day counter of SMTP, From/Message-ID of the client ignored, dot unstuffing, the raw limits,
the article line of 998 bytes on the connection, audit without text. No socket, no Tk; invented calls."""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401
from bbs.mail_server import mail_submit as ms
from bbs.mail_server import nntp_session as ns
from bbs.mail_server.nntp_conn import NntpConn
from cfg.mail_srv_cfg import check_nntp, getNew_nntp_cfg, normalize_nntp_cfg
from test_bbs_nntp_session import code, logged_in, world
from test_bbs_smtp_r70 import FakeBBS

ARTICLE = (b'From: Jemand <jemand@example.org>', b'Newsgroups: bbs.amsat', b'Subject: Re: Bake',
           b'Message-ID: <x1@example.org>', b'References: <2.MD1BOX@MD1BOX>', b'', b'Danke!', b'..Punkt', b'.')


def post_world(cfg=None, rights=('SP', 'SB'), dists=('WW', 'EU'), day_bl=500):
    ctx, db, clock = world(dict({'allow_post': True}, **(cfg or {})))
    bbs = FakeBBS(dists)
    limits = {'day_pn': 100, 'day_bl': day_bl}
    ctx.submitter = ms.Submitter(lambda: bbs, lambda: None, lambda: limits, counter=ms.DayCounter(clock),
                                 rights=lambda call: rights, src='NNTP')
    return ctx, bbs, limits


def post(s, lines=ARTICLE):
    reply = s.handle(b'POST')
    if code(reply) != b'340':
        return reply
    for line in lines[:-1]:
        assert s.handle(line).data == b'', line
    return s.handle(lines[-1])


class Switch(unittest.TestCase):
    def test_off_is_as_before(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        self.assertEqual(ns.NntpSession(ctx, '127.0.0.1').greeting()[:3], b'201')
        self.assertEqual(s.handle(b'POST').data, b'440 posting not permitted\r\n')
        self.assertNotIn(b'POST', s.handle(b'CAPABILITIES').data)
        self.assertIn(b' n\r\n', s.handle(b'LIST ACTIVE').data)
        ctx, _b, _l = post_world()
        ctx.submitter = None                                      # no acceptance: never POST
        self.assertEqual(code(logged_in(ctx).handle(b'POST')), b'440')

    def test_on_offers_post(self):
        ctx, _b, _l = post_world()
        self.assertEqual(ns.NntpSession(ctx, '127.0.0.1').greeting()[:3], b'200')
        s = logged_in(ctx)
        self.assertIn(b'POST\r\n', s.handle(b'CAPABILITIES').data)
        self.assertEqual(s.handle(b'MODE READER').data[:3], b'200')
        self.assertIn(b'bbs.amsat 3 1 y\r\n', s.handle(b'LIST ACTIVE').data)

    def test_config(self):
        self.assertFalse(getNew_nntp_cfg()['allow_post'])
        self.assertTrue(normalize_nntp_cfg({'allow_post': True})['allow_post'])
        self.assertFalse(normalize_nntp_cfg({'allow_post': 'yes'})['allow_post'])
        self.assertEqual(check_nntp(dict(getNew_nntp_cfg(), allow_post=1)), [['allow_post', 'mailsrv_err_bool']])
        from cfg.schema import LOCAL_FIELDS
        self.assertIn('allow_post', LOCAL_FIELDS['bbs_mail_servers'])           # an import never opens it


class Post(unittest.TestCase):
    def test_post_stores_a_bulletin(self):
        ctx, bbs, _l = post_world()
        s = logged_in(ctx)
        self.assertEqual(post(s).data, b'240 article received\r\n')
        [(sender, typ, to, at, subject, body, src)] = bbs.sent
        self.assertEqual((sender, typ, to, at, subject, src), ('MD1XYZ', 'B', 'AMSAT', 'WW', 'Re: Bake', 'NNTP'))
        self.assertEqual(body, 'Danke!\n.Punkt\n'.encode('cp437'))                 # dot unstuffed, From ignored
        [audit] = ctx.sec.kinds('audit')
        self.assertEqual((audit[1], audit[2], audit[3]['group'], audit[3]['to']),
                         ('post', 'MD1XYZ', 'bbs.amsat', 'AMSAT@WW'))
        self.assertNotIn('Danke', repr(audit))

    def test_distribution_header(self):
        ctx, bbs, _l = post_world()
        s = logged_in(ctx)
        lines = (b'Newsgroups: bbs.amsat', b'Distribution: eu', b'Subject: x', b'', b'y', b'.')
        self.assertEqual(code(post(s, lines)), b'240')
        self.assertEqual(bbs.sent[-1][3], 'EU')
        bad = (b'Newsgroups: bbs.amsat', b'Distribution: DL.EU', b'Subject: x', b'', b'y', b'.')
        self.assertEqual(code(post(s, bad)), b'441')
        ctx, bbs, _l = post_world(dists=())
        self.assertIn(b'no distributor', post(logged_in(ctx)).data)

    def test_exactly_one_offered_group(self):
        ctx, bbs, _l = post_world({'hide_rubrics': ['SYSOP']})
        s = logged_in(ctx)
        for groups in (b'bbs.amsat,bbs.dx', b'bbs.neu', b'', b'alt.test'):
            lines = (b'Newsgroups: ' + groups, b'Subject: x', b'', b'y', b'.')
            with self.subTest(groups):
                self.assertEqual(post(s, lines).data, b'441 posting failed: exactly one offered newsgroup needed\r\n')
        self.assertEqual(bbs.sent, [])

    def test_a_rubric_like_a_call_stays_a_bulletin(self):
        """ never classify(): the group's rubric is the bulletin, even if it looks like a call """
        ctx, bbs, _l = post_world()
        entry = ctx.submitter.bulletin('MD1XYZ', '7PLUS', '')
        self.assertEqual((entry.typ, entry.to, entry.at), ('B', '7PLUS', 'WW'))

    def test_only_tls_or_local(self):
        ctx, _b, _l = post_world({'allow_plain': True})
        s = logged_in(ctx, ip='198.51.100.7')                     # plain login from outside allowed ...
        self.assertEqual(s.handle(b'POST').data, b'440 posting only with TLS or from this computer\r\n')
        self.assertNotIn(b'POST', s.handle(b'CAPABILITIES').data)
        s.tls_active = True                                       # ... POST only with TLS
        self.assertEqual(code(s.handle(b'POST')), b'340')

    def test_before_login(self):
        ctx, _b, _l = post_world()
        self.assertEqual(code(ns.NntpSession(ctx, '127.0.0.1').handle(b'POST')), b'480')

    def test_rights(self):
        ctx, bbs, _l = post_world(rights=('SP',))
        s = logged_in(ctx)
        self.assertEqual(s.handle(b'POST').data, b'440 posting not permitted for this call\r\n')
        self.assertEqual([(c[2], c[3]['reason']) for c in ctx.sec.kinds('report')], [('cmd_denied', 'right')])

    def test_shared_day_limit(self):
        ctx, bbs, limits = post_world(day_bl=1)
        s = logged_in(ctx)
        self.assertEqual(code(post(s)), b'240')
        self.assertEqual(post(s).data, b'441 posting failed: day limit reached\r\n')
        self.assertEqual(len(bbs.sent), 1)
        limits['day_bl'] = 0                                      # read live: 0 = unlimited
        self.assertEqual(code(post(s)), b'240')

    def test_raw_limits_and_mime(self):
        ctx, bbs, _l = post_world({'max_size': 64 * 1024})
        s = logged_in(ctx)
        big = (b'Newsgroups: bbs.amsat', b'Subject: x', b'') + (b'y' * 900,) * 100 + (b'.',)
        self.assertEqual(post(s, big).data, b'441 posting failed: article too big\r\n')
        html = (b'Newsgroups: bbs.amsat', b'Subject: x', b'Content-Type: text/html', b'', b'<p>y</p>', b'.')
        self.assertIn(b'plain text only', post(s, html).data)
        self.assertEqual(bbs.sent, [])
        self.assertEqual(code(s.handle(b'GROUP bbs.amsat')), b'211')         # the session reads on


class Manager(unittest.TestCase):
    def test_one_day_counter_for_smtp_and_post(self):
        from bbs.mail_server.manager import MailServers
        from cfg.mail_srv_cfg import normalize_mail_srv_cfg
        from pop3_fakes import FakeSec
        store = SimpleNamespace(data={'nntp': {'port': 10095, 'allow_post': True}, 'smtp': {'day_bl': 7}})
        store.get_CFG_mail_srv = lambda: store.data
        bbs = SimpleNamespace(get_userDB=lambda: None, get_pms_cfg=lambda: {'user': 'MD1BOX'}, _db=None)
        mgr = MailServers(bbs, cfg_store=store, security_cls=lambda name: FakeSec(), revocations=False)
        cfg = normalize_mail_srv_cfg(store.data)
        nntp, smtp = mgr.context(cfg['nntp'], 'nntp'), mgr.context(cfg['smtp'], 'smtp')
        self.assertIs(nntp.submitter.counter, smtp.submitter.counter)
        self.assertEqual((nntp.submitter.src, smtp.submitter.src), ('NNTP', 'SMTP'))
        self.assertEqual(nntp.submitter.limits()['day_bl'], 7)                  # the SMTP limits, read live
        store.data['smtp']['day_bl'] = 3
        self.assertEqual(nntp.submitter.limits()['day_bl'], 3)


class Conn(unittest.TestCase):
    def test_article_line_of_998_bytes(self):
        ctx, bbs, _l = post_world()
        out = []
        c = NntpConn(ctx, '127.0.0.1', send=out.append, close=lambda: None, start_tls=lambda: None,
                     call_later=lambda d, f, *a: SimpleNamespace(cancel=lambda: None))
        c.start()
        c.session.handle(b'AUTHINFO USER MD1XYZ')
        c.session.handle(b'AUTHINFO PASS geheim-beispiel')
        c.feed(b'POST\r\n')
        self.assertEqual(out[-1][:3], b'340')
        c.feed(b'Newsgroups: bbs.amsat\r\nSubject: lang\r\n\r\n' + b'z' * 998 + b'\r\n.\r\n')
        self.assertEqual(out[-1], b'240 article received\r\n')
        self.assertEqual(len(bbs.sent[0][5]), 999)
        c.feed(b'GROUP ' + b'x' * 600 + b'\r\n')                 # a command keeps its 512
        self.assertEqual(out[-1], ns.E_LONG)


if __name__ == '__main__':
    unittest.main()
