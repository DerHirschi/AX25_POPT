"""PRIO 163 step 4 (KOORDINATION>BBS-212, bbs_nntp.md 3.3/3.6/10, SECURITY>BBS-101): the bulletin themes are the
NNTP groups. A theme group holds the visible rubrics of its theme (to_call IN (...)), a rubric no theme takes is in
the group of the default theme; hide_rubrics comes first and counts nowhere; the old rubric groups stay readable as
aliases (not listed, a theme of the same name wins); articles carry Keywords and '[RUBRIC] ' before the subject;
POST into a theme group finds its rubric (Keywords, the answered article, the one exact rubric of the theme, else
441). Own tests of DEV-BBS on a memory SQLite DB; invented calls and bulletins only."""
import unittest

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from bbs import bbs_themes as th
from bbs.mail_server import mail_submit as ms
from bbs.mail_server import newsfeed as nf
from bbs.mail_server import nntp_session as ns
from bbs.mail_server.maildrop import message_id, news_rubric, news_subject, render
from db_fixtures import make_memory_db
from test_bbs_nntp_feed import OWN, OWN_BBS, add
from test_bbs_nntp_session import FakeAuth, FakeSec, PW, Clock, code
from test_bbs_smtp_r70 import FakeBBS

THEMES = {'themes': [
    {'id': 'SAT', 'label': 'Satellit\r\nX-Evil: 1', 'match': ['AMSAT', 'KEPS', 'SAT*', 'ALLE']},
    {'id': 'DX', 'label': '', 'match': ['DX', 'DX*']},
    {'id': 'LEER', 'label': 'Leer', 'match': ['NONE']},
    {'id': 'DIVERS', 'label': '', 'match': []}], 'default': 'DIVERS'}
TEXTS = {'bbs_theme_dx': 'DX-Verkehr', 'bbs_theme_divers': 'Verschiedenes'}


class World:
    def __init__(self, cfg=None, themes=THEMES, post=False):
        self.db = db = make_memory_db(with_data=False)
        self.n = {}
        for n, rubric in enumerate(('AMSAT', 'KEPS', 'AMSAT', 'SATNEWS', 'DX', 'DXNEWS', 'QTC', 'ALLE', 'A-B'), 1):
            self.n.setdefault(rubric, []).append(n)
            add(db, n, rubric=rubric, subject=f'Betreff {n}'.encode())
        add(db, 20, typ='P', rubric='MD1XYZ')
        db.db.conn.commit()
        self.assign = th.Assignment(themes) if themes else None
        self.clock = Clock()
        self.cfg = dict({'allow_plain': False, 'group_prefix': 'bbs', 'hide_rubrics': ['ALLE'], 'max_conn_call': 3,
                         'max_over': 1000, 'max_size': 2 * 1024 * 1024, 'render_budget': 32 * 1024 * 1024,
                         'idle_auth': 180, 'idle_trans': 600, 'allow_post': post}, **(cfg or {}))
        self.feed = nf.Newsfeed(db, OWN, OWN_BBS, self.cfg, clock=self.clock, themes=lambda: self.assign,
                                text_of=TEXTS.get)
        self.ctx = ns.NntpContext(FakeSec(), FakeAuth({'MD1XYZ': (PW, True)}), self.feed, self.cfg, clock=self.clock)
        self.bbs = FakeBBS(('WW', 'EU'))
        if post:
            self.ctx.submitter = ms.Submitter(lambda: self.bbs, lambda: None, lambda: {'day_pn': 100, 'day_bl': 500},
                                              counter=ms.DayCounter(self.clock), rights=lambda call: ('SP', 'SB'),
                                              src='NNTP')

    def session(self):
        s = ns.NntpSession(self.ctx, '127.0.0.1')
        s.handle(b'AUTHINFO USER MD1XYZ')
        assert code(s.handle(b'AUTHINFO PASS ' + PW.encode())) == b'281'
        return s

    def mid(self, n) -> str:
        return message_id(f'{n}_MD2BBS', n, OWN)


def lines_of(reply) -> list:
    return reply.data.decode('utf-8').split('\r\n')[1:-2]


class Groups(unittest.TestCase):
    def test_one_group_per_theme_with_bulletins_hidden_first(self):
        w = World()
        groups = w.feed.groups()
        self.assertEqual([g.name for g in groups], ['bbs.divers', 'bbs.dx', 'bbs.sat'])
        sat = w.feed.group('bbs.sat')
        self.assertEqual((sat.rubric, sat.count, sat.low, sat.high, sat.theme), (('AMSAT', 'KEPS', 'SATNEWS'), 4, 1, 4,
                                                                                  'SAT'))
        self.assertEqual(w.feed.group('bbs.divers').rubric, ('QTC',), 'a rubric without a theme: default theme')
        self.assertIsNone(w.feed.group('bbs.leer'), 'a theme without bulletins is no group')
        self.assertNotIn('ALLE', repr(groups), 'hide_rubrics counts in no group (MUSS 2)')
        self.assertNotIn('A-B', repr(groups), 'old data without a valid name: not offered')

    def test_upper_case_and_short_form(self):
        w = World({'group_case': 'upper'})
        self.assertEqual([g.name for g in w.feed.groups()], ['bbs.DIVERS', 'bbs.DX', 'bbs.SAT'])
        self.assertEqual(w.feed.group('sat').name, 'bbs.SAT', 'the theme id alone selects its group')
        self.assertEqual(w.feed.group('bbs.sat').name, 'bbs.SAT')

    def test_description_lists_rubrics_one_clean_line(self):
        w = World()
        s = w.session()
        rows = lines_of(s.handle(b'LIST NEWSGROUPS'))
        self.assertEqual(rows, ['bbs.divers\tVerschiedenes: QTC (PoPT BBS MD1BOX)',
                                'bbs.dx\tDX-Verkehr: DX DXNEWS (PoPT BBS MD1BOX)',
                                'bbs.sat\tSatellit X-Evil: 1: AMSAT KEPS SATNEWS (PoPT BBS MD1BOX)'])
        self.assertEqual(nf.clean_label('a\tb\x00c\u2028d' + 'x' * 40), 'a b c d' + 'x' * 17)
        grp = nf.Group('bbs.x', tuple(f'R{n:07d}' for n in range(40)), 40, 1, 40, None, 'X', 'X')
        text = w.feed.description(grp)
        self.assertLessEqual(len(text), nf.DESCRIPTION_MAX + 40)
        self.assertIn(' ... (PoPT BBS MD1BOX)', text)

    def test_list_active_has_no_alias(self):
        w = World()
        names = [line.split(' ')[0] for line in lines_of(w.session().handle(b'LIST ACTIVE'))]
        self.assertEqual(names, ['bbs.divers', 'bbs.dx', 'bbs.sat'])

    def test_themes_off_as_before(self):
        w = World(themes=None)
        self.assertEqual([g.name for g in w.feed.groups()],
                         ['bbs.amsat', 'bbs.dx', 'bbs.dxnews', 'bbs.keps', 'bbs.qtc', 'bbs.satnews'])
        art = w.feed.article(1)[2].decode()
        self.assertIn('\r\nSubject: Betreff 1\r\n', art, 'no prefix in a rubric group')
        self.assertIn('\r\nKeywords: AMSAT\r\n', art, 'Keywords always')
        self.assertIn('\r\nNewsgroups: bbs.amsat\r\n', art)

    def test_changed_themes_read_at_once(self):
        w = World()
        self.assertEqual(len(w.feed.groups()), 3)
        w.assign = None
        self.assertEqual(len(w.feed.groups()), 6, 'a new Assignment: no 60 s wait')
        w.assign = th.Assignment(THEMES)
        self.assertEqual(len(w.feed.groups()), 3)

    def test_broken_themes_fall_back_to_rubrics(self):
        w = World()
        w.feed._themes = lambda: 1 / 0
        with self.assertLogs(level='WARNING'):
            self.assertIn('bbs.amsat', [g.name for g in w.feed.groups()])


class Reading(unittest.TestCase):
    def test_group_listgroup_over_of_a_theme(self):
        w = World()
        s = w.session()
        self.assertEqual(s.handle(b'GROUP bbs.sat').data, b'211 4 1 4 bbs.sat\r\n')
        self.assertEqual(lines_of(s.handle(b'LISTGROUP')), ['1', '2', '3', '4'])
        over = lines_of(s.handle(b'OVER 1-9'))
        self.assertEqual([line.split('\t')[1] for line in over],
                         ['[AMSAT] Betreff 1', '[KEPS] Betreff 2', '[AMSAT] Betreff 3', '[SATNEWS] Betreff 4'])
        self.assertTrue(all(line.endswith(f'Xref: MD1BOX bbs.sat:{line.split(chr(9))[0]}') for line in over))
        self.assertEqual(lines_of(s.handle(b'HDR Subject 2')), ['2 [KEPS] Betreff 2'])
        self.assertEqual(code(s.handle(b'ARTICLE 8')), b'423', 'the hidden rubric of the theme: never (MUSS 2)')
        self.assertEqual(code(s.handle(b'ARTICLE 5')), b'423', 'an article of another theme')

    def test_article_head(self):
        w = World()
        s = w.session()
        s.handle(b'GROUP bbs.sat')
        head = s.handle(b'HEAD 2').data.decode()
        self.assertIn('\r\nNewsgroups: bbs.sat\r\n', head)
        self.assertIn('\r\nKeywords: KEPS\r\n', head)
        self.assertIn('\r\nSubject: [KEPS] Betreff 2\r\n', head)
        self.assertIn('\r\nX-BBS-Rubric: KEPS\r\n', head)

    def test_subject_switch_off(self):
        w = World({'subject_rubric': False})
        s = w.session()
        s.handle(b'GROUP bbs.sat')
        head = s.handle(b'HEAD 2').data.decode()
        self.assertIn('\r\nSubject: Betreff 2\r\n', head)
        self.assertIn('\r\nKeywords: KEPS\r\n', head)
        self.assertEqual(lines_of(s.handle(b'HDR Subject 2')), ['2 Betreff 2'])

    def test_by_message_id(self):
        w = World()
        s = w.session()
        s.handle(b'GROUP bbs.dx')
        self.assertEqual(s.handle(f'STAT {w.mid(5)}'.encode()).data.decode(), f'223 5 {w.mid(5)}\r\n')
        self.assertEqual(s.handle(f'STAT {w.mid(1)}'.encode()).data.decode(), f'223 0 {w.mid(1)}\r\n',
                         'in another group: number 0 (RFC 3977 6.2.1)')
        self.assertEqual(code(s.handle(f'STAT {w.mid(8)}'.encode())), b'430', 'hidden')


class Alias(unittest.TestCase):
    def test_old_rubric_group_readable_not_listed(self):
        w = World()
        s = w.session()
        self.assertEqual(s.handle(b'GROUP bbs.amsat').data, b'211 2 1 3 bbs.amsat\r\n')
        self.assertEqual(lines_of(s.handle(b'LISTGROUP')), ['1', '3'])
        self.assertEqual(s.handle(b'GROUP AMSAT').data, b'211 2 1 3 bbs.amsat\r\n', 'the short form too')
        head = s.handle(b'HEAD 3').data.decode()
        self.assertIn('\r\nNewsgroups: bbs.sat\r\n', head, 'the article names its theme group')
        self.assertNotIn(b'bbs.amsat', s.handle(b'LIST ACTIVE').data)
        self.assertNotIn(b'bbs.amsat', s.handle(b'LIST NEWSGROUPS').data)
        self.assertNotIn(b'bbs.amsat', s.handle(b'NEWGROUPS 20000101 000000').data)

    def test_hidden_rubric_no_alias(self):
        w = World()
        s = w.session()
        self.assertEqual(code(s.handle(b'GROUP bbs.alle')), b'411')
        self.assertEqual(code(s.handle(b'LISTGROUP ALLE')), b'411')

    def test_theme_of_the_same_name_wins(self):
        w = World()
        s = w.session()
        self.assertEqual(s.handle(b'GROUP bbs.dx').data, b'211 2 5 6 bbs.dx\r\n', 'theme DX, not rubric DX')
        self.assertEqual(s.handle(b'GROUP DX').data, b'211 2 5 6 bbs.dx\r\n')

    def test_switch_off(self):
        w = World({'rubric_alias': False})
        s = w.session()
        self.assertEqual(code(s.handle(b'GROUP bbs.amsat')), b'411')
        self.assertEqual(code(s.handle(b'GROUP AMSAT')), b'411')
        self.assertEqual(code(s.handle(b'GROUP bbs.sat')), b'211')


class HeaderInjection(unittest.TestCase):
    """ SECURITY>BBS-101 MUSS 1: Keywords, the prefix, Newsgroups, LIST NEWSGROUPS only of checked values """
    def test_rubric_of_old_data(self):
        for bad in ('A-B', 'a\r\nX-Evil: 1', 'TOOLONGRUB', 'amsat', '', None, b'AMSAT', 'ÄÖ'):
            with self.subTest(bad=bad):
                self.assertEqual(news_rubric(bad), '')
                self.assertEqual(news_subject('Betreff', bad, True), 'Betreff')
        self.assertEqual(news_subject('Betreff', 'AMSAT', True), '[AMSAT] Betreff')
        self.assertEqual(news_subject('a\r\nX-Evil: 1', 'AMSAT', True), '[AMSAT] aX-Evil: 1', 'one line')

    def test_render_with_a_bad_rubric(self):
        row = (9, '9_MD2BBS', 'MD2ABC', 'MD2BBS.#NRW.DEU.EU', 'A\r\nX-Evil: 1', 'WW', b'Betreff', b'', b'Text\r',
               '2026-12-25 10:00:00', '2026-12-25 10:00:00')
        data = render(row, OWN, OWN_BBS, (), news={'group': 'bbs.divers', 'prefix': True}).decode()
        head = data.split('\r\n\r\n')[0]
        self.assertNotIn('Keywords', head)
        self.assertIn('\r\nSubject: Betreff\r\n', head)
        self.assertNotIn('\r\nX-Evil', head)


class Post(unittest.TestCase):
    def post(self, w, group, *head, refs=b''):
        s = w.session()
        lines = (b'Newsgroups: ' + group,) + head + ((b'References: ' + refs,) if refs else ()) + \
            (b'', b'Text', b'.')
        reply = s.handle(b'POST')
        self.assertEqual(code(reply), b'340')
        for line in lines[:-1]:
            s.handle(line)
        return s.handle(lines[-1])

    def test_keywords_name_the_rubric_and_the_prefix_goes(self):
        w = World(post=True)
        reply = self.post(w, b'bbs.sat', b'Subject: Re: [AMSAT] Bake', b'Keywords: amsat')
        self.assertEqual(reply.data, b'240 article received\r\n')
        self.assertEqual(w.bbs.sent[-1][2:5], ('AMSAT', 'WW', 'Re: Bake'))
        self.assertEqual(code(self.post(w, b'bbs.sat', b'Subject: [SATNEU] x', b'Keywords: satneu, funk')), b'240')
        self.assertEqual(w.bbs.sent[-1][2:5], ('SATNEU', 'WW', 'x'), 'a new rubric the theme takes (SAT*)')

    def test_keywords_more_than_one_or_other_theme(self):
        w = World(post=True)
        reply = self.post(w, b'bbs.sat', b'Subject: x', b'Keywords: AMSAT, KEPS')
        self.assertEqual(reply.data, b'441 posting failed: more than one rubric of bbs.sat in Keywords (AMSAT KEPS)'
                                     b'\r\n')
        reply = self.post(w, b'bbs.sat', b'Subject: x', b'Keywords: QTC')
        self.assertIn(b'441 posting failed: no rubric: name one in a Keywords header', reply.data,
                      'a rubric of another theme is no rubric of this group; SAT has two exact rubrics')
        self.assertEqual(w.bbs.sent, [])

    def test_never_a_hidden_rubric(self):
        """ MUSS 2: ALLE is hidden - neither by Keywords nor as the one exact rubric """
        w = World(post=True, themes={'themes': [{'id': 'SAT', 'label': '', 'match': ['AMSAT', 'ALLE']},
                                                {'id': 'DIVERS', 'label': '', 'match': []}], 'default': 'DIVERS'})
        self.assertEqual(code(self.post(w, b'bbs.sat', b'Subject: x', b'Keywords: ALLE')), b'240')
        self.assertEqual(w.bbs.sent[-1][2], 'AMSAT', 'the one visible exact rubric of the theme')
        self.assertNotIn('ALLE', [m[2] for m in w.bbs.sent])

    def test_reply_takes_the_rubric_of_the_answered_article(self):
        w = World(post=True)
        reply = self.post(w, b'bbs.sat', b'Subject: Re: [KEPS] Betreff 2', refs=w.mid(2).encode())
        self.assertEqual(code(reply), b'240')
        self.assertEqual(w.bbs.sent[-1][2:5], ('KEPS', 'WW', 'Re: Betreff 2'))
        reply = self.post(w, b'bbs.sat', b'Subject: Re: x', refs=w.mid(5).encode())
        self.assertEqual(code(reply), b'441', 'the answered article is in another theme')

    def test_one_exact_rubric_or_441(self):
        w = World(post=True)
        self.assertEqual(code(self.post(w, b'bbs.dx', b'Subject: x')), b'240')
        self.assertEqual(w.bbs.sent[-1][2], 'DX', 'theme DX: one exact rubric')
        for group in (b'bbs.sat', b'bbs.divers'):
            with self.subTest(group=group):
                self.assertIn(b'441 posting failed: no rubric', self.post(w, group, b'Subject: x').data)

    def test_alias_group_posts_as_before(self):
        w = World(post=True)
        self.assertEqual(code(self.post(w, b'bbs.keps', b'Subject: [KEPS] x')), b'240')
        self.assertEqual(w.bbs.sent[-1][2:5], ('KEPS', 'WW', 'x'))

    def test_strip_subject(self):
        self.assertEqual(nf.strip_subject('[AMSAT] x', 'AMSAT'), 'x')
        self.assertEqual(nf.strip_subject('Re: [amsat] x', 'AMSAT'), 'Re: x')
        self.assertEqual(nf.strip_subject('[KEPS] x', 'AMSAT'), '[KEPS] x', 'only the posted rubric')
        self.assertEqual(nf.strip_subject('x [AMSAT]', 'AMSAT'), 'x [AMSAT]')
        self.assertEqual(nf.strip_subject('', 'AMSAT'), '')


class Wiring(unittest.TestCase):
    def test_db_in_list(self):
        w = World()
        self.assertEqual(w.db.bbs_nntp_stat(('AMSAT', 'KEPS')), (3, 1, 3))
        self.assertEqual(w.db.bbs_nntp_numbers(('DX', 'DXNEWS', 'DX')), [5, 6])
        self.assertEqual(w.db.bbs_nntp_numbers(()), [], 'an empty theme group selects nothing')
        self.assertEqual(w.db.bbs_nntp_get(1, ('KEPS',)), ())
        self.assertEqual(w.db.bbs_nntp_get(1, ('KEPS', 'AMSAT'))[0], 1)
        self.assertEqual(w.db.bbs_nntp_numbers(("A' OR 1=1 --",)), [], 'bound values')

    def test_manager_gives_the_themes_of_the_box(self):
        from types import SimpleNamespace
        from bbs.mail_server import manager
        assign = th.Assignment(THEMES)
        ctx = manager.make_nntp_context({}, None, lambda: None, FakeSec(), OWN, OWN_BBS, themes=lambda: assign)
        self.assertIs(ctx.feed.assignment(), assign)
        servers = manager.MailServers.__new__(manager.MailServers)
        servers._bbs = SimpleNamespace(get_themes=lambda: assign)
        self.assertIs(servers._box_themes(), assign)
        servers._bbs = None
        self.assertIsNone(servers._box_themes())
        self.assertIsInstance(manager._box_text('bbs_theme_divers'), str)

    def test_config_switches(self):
        from bbs.mail_server.cfg_apply import AUDIT_KEYS_SERVER
        from cfg.mail_srv_cfg import check_nntp, getNew_nntp_cfg, normalize_nntp_cfg
        new = getNew_nntp_cfg()
        self.assertEqual((new['rubric_alias'], new['subject_rubric']), (True, True))
        self.assertEqual(normalize_nntp_cfg({'rubric_alias': False})['rubric_alias'], False)
        self.assertEqual(normalize_nntp_cfg({'subject_rubric': 'no'})['subject_rubric'], True)
        self.assertEqual(check_nntp(dict(new, rubric_alias=1, subject_rubric='x')),
                         [['rubric_alias', 'mailsrv_err_bool'], ['subject_rubric', 'mailsrv_err_bool']])
        self.assertIn('rubric_alias', AUDIT_KEYS_SERVER['nntp'])
        self.assertIn('subject_rubric', AUDIT_KEYS_SERVER['nntp'])

    def test_exact_rubrics(self):
        a = th.Assignment({'themes': [{'id': 'A', 'label': '', 'match': ['SAT*']},
                                      {'id': 'B', 'label': '', 'match': ['SATX', 'KEPS', '@LOCAL']},
                                      {'id': 'D', 'label': '', 'match': []}], 'default': 'D'}, local=['TEST'])
        self.assertEqual(a.exact_rubrics('B'), ['KEPS', 'TEST'], 'SATX goes to the earlier prefix theme A')
        self.assertEqual(a.exact_rubrics('d'), [])
        self.assertEqual(a.exact_rubrics('NOPE'), [])


if __name__ == '__main__':
    unittest.main()
