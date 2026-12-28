"""
Testwache R75 hunt: the distributor of an NNTP POST (doc/protokolle/bbs_nntp.md 10, bbs_smtp.md 3/7) against the
spec, beside DEV-BBS's test_bbs_nntp_reply_dist_r74: the references walked from the last back past a hidden or a
foreign one, at most 10, the local distributors (decision A R75), the header in small letters, the whole way in
the refusal, and a reply to a bulletin of the own box (bbs_smtp.md 3: over SMTP RUBRIC@<own call> is a bulletin of
the own box). Memory SQLite DB, no socket; invented calls MD<n>xxx.
"""
import unittest

import cli  # noqa: F401
from bbs.mail_server import mail_submit as ms
from test_bbs_nntp_feed import add
from test_bbs_nntp_post_r70 import code, logged_in, post, post_world

OWN = 'MD1BOX'


def mid(bid, host=OWN):
    return f'<{bid}@{host}.popt.invalid>'.encode()


def article(refs=(), in_reply=b'', dist=b'', group=b'bbs.amsat'):
    lines = [b'Newsgroups: ' + group, b'Subject: Re: x']
    if dist:
        lines.append(b'Distribution: ' + dist)
    if in_reply:
        lines.append(b'In-Reply-To: ' + in_reply)
    if refs:
        lines.append(b'References: ' + b' '.join(refs))
    return tuple(lines + [b'', b'Danke', b'.'])


class _World(unittest.TestCase):
    def world(self, dists=('WW', 'EU', 'DEU'), local=None):
        ctx, bbs, _l = post_world(dists=dists)
        if local is not None:
            bbs.cfg['local_dist'] = list(local)
        db = ctx.feed._db
        self.eu = add(db, 31, dist='EU')
        self.hidden = add(db, 32, rubric='GEHEIM', dist='DEU')
        self.own_box = add(db, 33, rubric='ALL', dist=OWN)
        self.foreign_box = add(db, 34, rubric='ALL', dist='MD2BBS')
        db.db.conn.commit()
        ctx.feed.cfg['hide_rubrics'] = ['GEHEIM']
        return ctx, bbs

    def sent_dist(self, bbs):
        return bbs.sent[-1][3] if bbs.sent else None


class ReferencesWalk(_World):
    def test_hidden_parent_then_an_older_offered_one(self):
        """ 10.2: only an offered article counts - the next one back is asked """
        ctx, bbs = self.world()
        self.assertEqual(code(post(logged_in(ctx), article(refs=(mid(self.eu), mid(self.hidden))))), b'240')
        self.assertEqual(self.sent_dist(bbs), 'EU')

    def test_foreign_host_with_the_same_bid_does_not_count(self):
        ctx, bbs = self.world()
        self.assertEqual(code(post(logged_in(ctx), article(refs=(mid(self.eu, 'MD9XYZ'),)))), b'240')
        self.assertEqual(self.sent_dist(bbs), 'WW')

    def test_at_most_ten_message_ids(self):
        """ an own id as the 11th from the last is not read: the first of the list """
        ctx, bbs = self.world()
        refs = (mid(self.eu),) + tuple(b'<n%d@example.org>' % n for n in range(ms.REFS_MAX))
        self.assertEqual(code(post(logged_in(ctx), article(refs=refs))), b'240')
        self.assertEqual(self.sent_dist(bbs), 'WW')
        refs = (mid(self.eu),) + tuple(b'<n%d@example.org>' % n for n in range(ms.REFS_MAX - 1))
        self.assertEqual(code(post(logged_in(ctx), article(refs=refs))), b'240')
        self.assertEqual(self.sent_dist(bbs), 'EU', 'the 10th id is read')

    def test_in_reply_to_before_references(self):
        ctx, bbs = self.world(dists=('WW', 'EU', 'DEU'))
        db = ctx.feed._db
        deu = add(db, 35, dist='DEU.EU')
        db.db.conn.commit()
        self.assertEqual(code(post(logged_in(ctx), article(refs=(mid(self.eu),), in_reply=mid(deu)))), b'240')
        self.assertEqual(self.sent_dist(bbs), 'DEU')


class LocalDistributors(_World):
    def test_only_local_distributors_first_of_them(self):
        """ decision A R75: web_bl_dist empty, local_dist LOKAL - a new article goes to LOKAL """
        ctx, bbs = self.world(dists=(), local=('LOKAL', 'HOME'))
        self.assertEqual(code(post(logged_in(ctx), article())), b'240')
        self.assertEqual(self.sent_dist(bbs), 'LOKAL')

    def test_header_names_a_local_one_in_small_letters(self):
        ctx, bbs = self.world(local=('LOKAL',))
        self.assertEqual(code(post(logged_in(ctx), article(dist=b'lokal'))), b'240')
        self.assertEqual(self.sent_dist(bbs), 'LOKAL')
        self.assertEqual(code(post(logged_in(ctx), article(dist=b'eu'))), b'240')
        self.assertEqual(self.sent_dist(bbs), 'EU')


class Refusals(_World):
    def test_refusal_names_the_whole_way_and_stays_one_line(self):
        ctx, bbs = self.world()
        reply = post(logged_in(ctx), article(dist=b'X' * 300))
        self.assertEqual(code(reply), b'441')
        line = reply.data
        self.assertTrue(line.endswith(b'\r\n') and line.count(b'\r\n') == 1, line)
        self.assertLess(len(line), 512)
        self.assertIn(ms.DIST_PATH.encode(), line, 'the refusal names the whole place in the GUI')
        self.assertEqual(bbs.sent, [])

    def test_reply_to_a_bulletin_of_a_foreign_box_is_refused_with_the_way(self):
        """ 10.2 + 'only distributors of the list': ALL@MD2BBS answered - MD2BBS is not in the list """
        ctx, bbs = self.world()
        reply = post(logged_in(ctx), article(refs=(mid(self.foreign_box),), group=b'bbs.all'))
        self.assertEqual(code(reply), b'441')
        self.assertIn(ms.DIST_PATH.encode(), reply.data)


class OwnBoxBulletin(_World):
    def test_smtp_takes_a_rubric_to_the_own_box(self):
        """ bbs_smtp.md 3 (R74): ALL@<own call> over SMTP is a bulletin of the own box, the list not empty """
        _ctx, bbs = self.world()
        sub = ms.Submitter(lambda: bbs, lambda: None, lambda: {'day_pn': 100, 'day_bl': 500},
                           rights=lambda call: ('SP', 'SB'), src='SMTP')
        entry = sub.rcpt('MD2ABC', f'<ALL@{OWN}>', {})
        self.assertEqual((entry.typ, entry.to, entry.at), ('B', 'ALL', OWN))

    def test_a_reply_to_that_bulletin_over_nntp(self):
        """ the same bulletin answered in its group: the distributor of the original is the own call; SMTP took
            it (bbs_smtp.md 3), NNTP 10.2 takes only distributors of the list - expected as SMTP: the reply is a
            bulletin of the own box too (spec contradiction, see the report) """
        ctx, bbs = self.world()
        reply = post(logged_in(ctx), article(refs=(mid(self.own_box),), group=b'bbs.all'))
        self.assertEqual(code(reply), b'240', reply.data)
        self.assertEqual(self.sent_dist(bbs), OWN)


if __name__ == '__main__':
    unittest.main()
