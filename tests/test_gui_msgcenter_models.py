"""PRIO 86 (N150) message center: Tk-free models - reply quote trimming (user F4), subjects, signatures,
folder tree, actions per folder (N5), filter and sort. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest

from gui.msgcenter import compose_model as cm
from gui.msgcenter import folder_model as fm

THREAD = ('Hallo Max,\n'
          'Samstag passt, 10 Uhr.\n'
          '\n'
          'MD1HST schrieb:\n'
          '> Passt dir Samstag?\n'
          '>> MD2ABC schrieb:\n'
          '>> Wann treffen wir uns?\n'
          '> \n'
          '> -- \n'
          '> 73 de MD1HST\n'
          '\n'
          '-- \n'
          '73 de MD2ABC')


class TestQuote(unittest.TestCase):
    def test_only_the_last_message(self):
        q = cm.reply_quote(THREAD, 'MD2ABC')
        self.assertEqual(q, 'MD2ABC:\n> Hallo Max,\n> Samstag passt, 10 Uhr.\n')
        self.assertNotIn('>>', q)
        self.assertNotIn('schrieb', q)
        self.assertNotIn('73 de', q)

    def test_switch_off_and_limit(self):
        self.assertEqual(cm.reply_quote(THREAD, 'MD2ABC', enabled=False), '')
        long_body = '\n'.join(f'Zeile {i}' for i in range(50))
        q = cm.reply_quote(long_body, max_lines=20).splitlines()
        self.assertEqual(len(q), 21)
        self.assertEqual(q[-1], '> [...]')
        self.assertEqual(q[0], '> Zeile 0')
        self.assertEqual(len(cm.reply_quote(long_body, max_lines=0).splitlines()), 50)   # 0: no limit

    def test_keep_old_quotes_when_asked(self):
        q = cm.reply_quote(THREAD, 'MD2ABC', cut_old=False)
        self.assertIn('> > Passt dir Samstag?', q)
        self.assertIn('> MD1HST schrieb:', q)
        self.assertNotIn('73 de MD2ABC', q)                     # the signature goes anyway

    def test_english_head_and_empty(self):
        self.assertEqual(cm.reply_quote('ok\nOn Monday MD1HST wrote:\n> old'), '> ok\n')
        self.assertEqual(cm.reply_quote('> only a quote\n-- \nsig'), '')
        # a line that only looks like a head but has no quote after it stays
        self.assertIn('> Er schrieb: gut', cm.reply_quote('Er schrieb: gut\nmehr'))

    def test_subjects(self):
        # PRIO 174 (BBS-218): the reply counts up - two answers before, the third is Re^3
        self.assertEqual(cm.reply_subject('AW: Re: Treffen'), 'Re^3: Treffen')
        self.assertEqual(cm.reply_subject('Re[2]: Treffen'), 'Re^3: Treffen')
        self.assertEqual(cm.forward_subject('Re: Treffen'), 'Fwd: Treffen')
        self.assertEqual(cm.reply_subject(''), 'Re:')

    def test_reply_and_forward_body(self):
        msg = {'from': 'MD2ABC', 'to': 'MD1HST', 'subject': 'Treffen', 'time': '23.12.26 18:04', 'body': THREAD}
        body = cm.reply_body(msg, '73 de MD1HST')
        self.assertTrue(body.startswith('MD2ABC:\n> Hallo Max,'))
        self.assertTrue(body.endswith('-- \n73 de MD1HST\n'))
        fwd = cm.forward_body(msg)
        self.assertIn('From: MD2ABC', fwd)
        self.assertIn('>> Wann treffen wir uns?', fwd)              # a forward keeps the message whole


class TestSignatures(unittest.TestCase):
    def test_insert_replaces_never_stacks(self):
        body = cm.insert_signature('Text\n', 'sig one')
        self.assertEqual(body, 'Text\n\n-- \nsig one\n')
        body = cm.insert_signature(body, 'sig two')
        self.assertEqual(body, 'Text\n\n-- \nsig two\n')
        self.assertEqual(cm.insert_signature(body, ''), 'Text\n')


class TestTree(unittest.TestCase):
    def test_tree_with_bbs(self):
        tree = fm.build_tree({'pms_in': (3, 18), 'drafts': 1, 'fwd_q': 7, 'hold': 2},
                             rubrics={'TECHNIK': (4, 9), 'ALLE': (0, 3), 'LEER': (0, 0)},
                             partners={'MD4BBS': 2, 'MD2BBS': 5})
        ids = [t.id for t in tree]
        self.assertEqual(ids[:3], ['pms', 'pms_in', 'important'])
        self.assertIn('rubric:TECHNIK', ids)
        self.assertNotIn('rubric:LEER', ids)                          # only rubrics with mail
        self.assertLess(ids.index('rubric:ALLE'), ids.index('rubric:TECHNIK'))
        self.assertEqual(ids[ids.index('fwd_q') + 1:ids.index('fwd_q') + 3], ['partner:MD2BBS', 'partner:MD4BBS'])
        by_id = {t.id: t for t in tree}
        self.assertEqual(by_id['pms_in'].count, 3)                     # new
        self.assertEqual(by_id['drafts'].count, 1)                    # total
        self.assertEqual(by_id['rubric:TECHNIK'].count, 4)
        self.assertEqual(by_id['partner:MD2BBS'].count, 5)
        for t in tree:                                                # parents before children
            self.assertTrue(not t.parent or t.parent in ids[:ids.index(t.id)], t)

    def test_list_columns(self):
        """ sketch 2.3: queue and its partners show BID/type/waiting since, every other folder the mail columns """
        from gui.msgcenter import folder_model as fm
        self.assertEqual(fm.list_columns('fwd_q'), fm.QUEUE_COLUMNS)
        self.assertEqual(fm.list_columns(fm.PARTNER_PREFIX + 'MD2BBS'), fm.QUEUE_COLUMNS)
        for item in ('pms_in', 'hold', 'bbs_pn', fm.RUBRIC_PREFIX + 'TECHNIK'):
            self.assertEqual(fm.list_columns(item), fm.MAIL_COLUMNS, item)
        self.assertNotIn('subject', fm.QUEUE_COLUMNS)

    def test_pms_only(self):
        ids = [t.id for t in fm.build_tree(bbs_on=False)]
        self.assertNotIn('bbs', ids)
        self.assertNotIn('fwd_q', ids)
        self.assertIn('templates', ids)
        self.assertIn('archive', ids)

    def test_many_rubrics_folded(self):
        rubrics = {f'R{i:02d}': (1, 2) for i in range(40)}
        tree = [t for t in fm.build_tree(rubrics=rubrics) if t.parent == 'pms_bl']
        self.assertEqual(len(tree), fm.MAX_RUBRICS + 1)
        self.assertEqual(tree[-1].id, 'rubric:*')
        self.assertEqual(tree[-1].total, 20)


class TestActions(unittest.TestCase):
    def test_per_folder(self):
        self.assertEqual(fm.actions_for('pms_in'), {fm.A_NEW})
        inbox = fm.actions_for('pms_in', 1)
        self.assertTrue({fm.A_REPLY, fm.A_STAR, fm.A_UNREAD, fm.A_ARCHIVE} <= inbox)
        self.assertNotIn(fm.A_HOLD, inbox)
        self.assertNotIn(fm.A_REPLY, fm.actions_for('pms_in', 2))       # reply: exactly one mail
        self.assertIn(fm.A_DELETE, fm.actions_for('pms_in', 2))
        self.assertIn(fm.A_REPLY, fm.actions_for('rubric:TECHNIK', 1))
        self.assertEqual(fm.actions_for('partner:MD2BBS', 1),            # R50 stage B: reroute, one mail
                         {fm.A_NEW, fm.A_HOLD, fm.A_REROUTE, fm.A_DEQUEUE, fm.A_SEND_NOW})
        self.assertIn(fm.A_FROM_TEMPLATE, fm.actions_for('templates', 1))
        self.assertEqual(fm.actions_for('trash', 3), {fm.A_NEW, fm.A_RESTORE})
        self.assertTrue(fm.is_bbs_folder('partner:MD2BBS'))
        self.assertFalse(fm.is_bbs_folder('pms_in'))


class TestFilterSort(unittest.TestCase):
    NOW = time.mktime((2026, 12, 23, 18, 0, 0, 0, 0, -1))
    ROWS = [{'bid': '1', 'from': 'MD2ABC', 'to': 'MD1HST', 'subject': 'Treffen Samstag', 'time': NOW - 3600,
             'new': True, 'size': 1200},
            {'bid': '2', 'from': 'MD3XYZ', 'to': 'MD1HST', 'subject': 'Antenne verkauft', 'time': NOW - 2 * 86400,
             'important': True, 'size': 800},
            {'bid': '3', 'from': 'md2abc', 'to': 'ALLE', 'subject': 'Testmail', 'time': None, 'size': None}]

    def ids(self, rows):
        return [r['bid'] for r in rows]

    def test_filter(self):
        self.assertEqual(self.ids(fm.filter_rows(self.ROWS, 'md2abc')), ['1', '3'])
        self.assertEqual(self.ids(fm.filter_rows(self.ROWS, 'treffen MD2ABC')), ['1'])
        self.assertEqual(self.ids(fm.filter_rows(self.ROWS, 'treffen MD3XYZ')), [])
        self.assertEqual(self.ids(fm.filter_rows(self.ROWS, quick='unread')), ['1'])
        self.assertEqual(self.ids(fm.filter_rows(self.ROWS, quick='important')), ['2'])
        self.assertEqual(self.ids(fm.filter_rows(self.ROWS, quick='today', now=self.NOW)), ['1'])

    def test_sort(self):
        self.assertEqual(self.ids(fm.sort_rows(self.ROWS, 'time')), ['1', '2', '3'])
        self.assertEqual(self.ids(fm.sort_rows(self.ROWS, 'time', descending=False)), ['2', '1', '3'])
        self.assertEqual(self.ids(fm.sort_rows(self.ROWS, 'from', descending=False)), ['1', '3', '2'])
        self.assertEqual(self.ids(fm.sort_rows(self.ROWS, 'size')), ['1', '2', '3'])   # missing last


if __name__ == '__main__':
    unittest.main()
