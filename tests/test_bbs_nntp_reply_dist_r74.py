"""R74 (KOORDINATION, second user bug): Thunderbird answers a bulletin over NNTP POST - '441 no distributor for
bulletins (web_bl_dist empty)': the reply took the first distributor of a web setting and not the one of the
article it answers, and the refusal named no way to fix it.
(1) the distributor of a POST: the Distribution header, else the one of the answered article of the own box
    (In-Reply-To, References from the last back), else the first of the sysop list; only from that list;
(2) the refusals name the place in the GUI (Settings > BBS > General > Bulletin distributors for the web);
(3) a rubric 'TEST ' (an auto-mail task saved 'TEST @ DEU' with its blanks): the address fields of a mail and of
    an auto-mail task never keep a blank.
Memory SQLite DB, no socket, no Tk; invented calls MD<n>xxx."""
import unittest
from unittest.mock import MagicMock

import cli  # noqa: F401
from bbs import bbs_constant
from bbs.mail_server import mail_submit as ms
from test_bbs_nntp_feed import add
from test_bbs_nntp_post_r70 import code, logged_in, post, post_world


def reply_to(bid, dist_head=b'', refs=b'References', group=b'bbs.amsat'):
    lines = [b'Newsgroups: ' + group, b'Subject: Re: x']
    if dist_head:
        lines.append(b'Distribution: ' + dist_head)
    if bid:
        lines.append(refs + b': <first@example.org> <' + bid.encode() + b'@MD1BOX.popt.invalid>')
    return tuple(lines + [b'', b'Danke', b'.'])


class TestRefs(unittest.TestCase):
    def test_order_and_limit(self):
        raw = (b'In-Reply-To: <c@x>\r\nReferences: <a@x> <b@x>\r\n <c@x>\r\nSubject: s\r\n\r\nt\r\n')
        self.assertEqual(ms.article_refs(raw), ['<c@x>', '<b@x>', '<a@x>'])
        many = b'References: ' + b' '.join(b'<%d@x>' % n for n in range(30)) + b'\r\n\r\n'
        refs = ms.article_refs(many)
        self.assertEqual((len(refs), refs[0]), (ms.REFS_MAX, '<29@x>'))
        self.assertEqual(ms.article_refs(b'\xff\xfe'), [])


class TestReplyDistributor(unittest.TestCase):
    def world(self, dists=('WW', 'EU', 'DEU')):
        ctx, bbs, _l = post_world(dists=dists)
        db = ctx.feed._db
        add(db, 21, dist='EU')
        add(db, 22, dist='DEU.EU')
        add(db, 23, dist='NA')
        add(db, 24, rubric='GEHEIM', dist='EU')
        db.db.conn.commit()
        ctx.feed.cfg['hide_rubrics'] = ['GEHEIM']
        return ctx, bbs

    def test_a_reply_goes_into_the_distributor_of_the_original(self):
        ctx, bbs = self.world()
        s = logged_in(ctx)
        for bid, refs, want in (('21_MD2BBS', b'References', 'EU'), ('22_MD2BBS', b'In-Reply-To', 'DEU')):
            with self.subTest(bid=bid):
                self.assertEqual(code(post(s, reply_to(bid, refs=refs))), b'240')
                self.assertEqual(bbs.sent[-1][3], want)

    def test_the_header_wins(self):
        ctx, bbs = self.world()
        self.assertEqual(code(post(logged_in(ctx), reply_to('21_MD2BBS', dist_head=b'WW'))), b'240')
        self.assertEqual(bbs.sent[-1][3], 'WW')

    def test_unknown_or_hidden_original_takes_the_first_of_the_list(self):
        ctx, bbs = self.world()
        s = logged_in(ctx)
        for bid in ('99_MD2BBS', '24_MD2BBS', ''):
            with self.subTest(bid=bid):
                self.assertEqual(code(post(s, reply_to(bid))), b'240')
                self.assertEqual(bbs.sent[-1][3], 'WW')

    def test_original_outside_the_list_is_refused_with_the_way(self):
        ctx, bbs = self.world()
        reply = post(logged_in(ctx), reply_to('23_MD2BBS'))
        self.assertEqual(code(reply), b'441')
        self.assertIn(b'distributor NA not allowed', reply.data)
        self.assertIn(b'Settings > BBS > General > Bulletin distributors for the web', reply.data)
        self.assertEqual(bbs.sent, [])

    def test_empty_list_names_the_way(self):
        ctx, _bbs = self.world(dists=())
        reply = post(logged_in(ctx), reply_to('21_MD2BBS'))
        self.assertEqual(code(reply), b'441')
        self.assertIn(b'the sysop list is empty (Settings > BBS > General', reply.data)

    def test_dist_of(self):
        ctx, _bbs = self.world()
        self.assertEqual(ctx.feed.dist_of('22_MD2BBS'), 'DEU')
        self.assertEqual(ctx.feed.dist_of('24_MD2BBS'), '')          # hidden rubric: not offered
        self.assertEqual(ctx.feed.dist_of('nope'), '')


class TestNoBlankInAddresses(unittest.TestCase):
    def test_clean_address_fields(self):
        msg = {'receiver': 'TEST ', 'recipient_bbs': ' DEU', 'subject': 'Ein Betreff', 'sender': 'MD2ABC'}
        self.assertIs(bbs_constant.clean_address_fields(msg), msg)
        self.assertEqual(msg, {'receiver': 'TEST', 'recipient_bbs': 'DEU', 'subject': 'Ein Betreff',
                               'sender': 'MD2ABC'})

    def test_an_old_auto_mail_task(self):
        conf = bbs_constant.automail_msg_conf({'receiver': 'test ', 'recipient_bbs': ' deu', 'subject': 'a b',
                                               'msg': ''})
        self.assertEqual((conf['receiver'], conf['recipient_bbs'], conf['subject']), ('TEST', 'DEU', 'a b'))

    def test_new_msg_stores_no_blank(self):
        from bbs.bbs_main import BBS
        b = object.__new__(BBS)
        b._db = MagicMock()
        b.new_msg({'receiver': 'TEST ', 'recipient_bbs': ' DEU', 'msg': b'x'})
        stored = b._db.bbs_insert_new_msg.call_args[0][0]
        self.assertEqual((stored['receiver'], stored['recipient_bbs']), ('TEST', 'DEU'))


if __name__ == '__main__':
    unittest.main()
