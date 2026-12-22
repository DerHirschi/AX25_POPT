""" DEV-Web W1 (draft for DEV-BBS): BBS read facade on an invented SQLite database.

RefDB implements the page queries agreed with DEV-DB (WEB>DB-2) on the real table layout
(sql_db/sql_str.py) - a reference for the sql_db version, not a replacement. """
import ast
import os
import sqlite3
import unittest

from bbs.bbs_web_facade import BbsWebFacade, COMMANDS, HIDDEN_FLAGS, MAX_LIMIT
from sql_db.sql_str import SQLITE_CREATE_PMS_IN_MAIL_TAB, SQLITE_CREATE_PMS_OUT_MAIL_TAB

IN_COLS = 'MSGID, BID, from_call, from_bbs, to_call, to_bbs, subject, size, time, rx_time, new'


class RefDB:
    def __init__(self):
        self.con = sqlite3.connect(':memory:', check_same_thread=False)    # like sql_db/sqlite.py (B4)
        self.con.execute(SQLITE_CREATE_PMS_IN_MAIL_TAB)
        self.con.execute(SQLITE_CREATE_PMS_OUT_MAIL_TAB)
        self.con.execute('CREATE INDEX pms_in_typ_to ON pms_in_msg (typ, to_call, MSGID)')
        self.queries = []

    def add_in(self, typ, to_call, from_call='MD9SND', subject=b'Hallo', msg=b'Text', flag='IN', new=1, to_bbs='',
               header=b'R:x'):
        cur = self.con.execute(
            'INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, path,'
            ' time, rx_time, new, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            ('B1', from_call, 'MD9BBS', to_call, to_bbs, len(msg), subject, header, msg, '', 't', 'rx', new, flag,
             typ))
        return cur.lastrowid

    def add_out(self, from_call, to_call, subject=b'Out', flag='E'):
        cur = self.con.execute('INSERT INTO pms_out_msg (BID, from_call, to_call, to_bbs, subject, time, type, flag)'
                               ' VALUES (?,?,?,?,?,?,?,?)', ('B2', from_call, to_call, 'MD9BBS', subject, 't', 'P',
                                                            flag))
        return cur.lastrowid

    @staticmethod
    def _where(typ, to_call, subject_like, exclude_flags, before_id=None, new_only=False):
        sql, args = ['typ=?'], [typ]
        if to_call is not None:
            sql.append('to_call=?')
            args.append(to_call)
        if exclude_flags:
            sql.append('flag NOT IN (' + ','.join('?' * len(exclude_flags)) + ')')
            args.extend(exclude_flags)
        if subject_like:
            esc = subject_like.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            sql.append("CAST(subject AS TEXT) LIKE ? ESCAPE '\\'")
            args.append(f'%{esc}%')
        if before_id:
            sql.append('MSGID<?')
            args.append(before_id)
        if new_only:
            sql.append('new=1')
        return ' AND '.join(sql), args

    def bbs_web_in_page(self, typ, to_call=None, subject_like=None, exclude_flags=(), before_id=None, limit=50):
        where, args = self._where(typ, to_call, subject_like, exclude_flags, before_id)
        self.queries.append(('page', typ, to_call, exclude_flags))
        return self.con.execute(f'SELECT {IN_COLS} FROM pms_in_msg WHERE {where} ORDER BY MSGID DESC LIMIT ?',
                                args + [min(limit, 100)]).fetchall()

    def bbs_web_in_count(self, typ, to_call=None, subject_like=None, exclude_flags=(), new_only=False):
        where, args = self._where(typ, to_call, subject_like, exclude_flags, new_only=new_only)
        self.queries.append(('count', typ, to_call, exclude_flags))
        return self.con.execute(f'SELECT COUNT(*) FROM pms_in_msg WHERE {where}', args).fetchone()[0]

    def bbs_web_in_get(self, msg_id, typ, to_call=None, exclude_flags=()):
        where, args = self._where(typ, to_call, None, exclude_flags)
        return self.con.execute(f'SELECT {IN_COLS}, header, msg FROM pms_in_msg WHERE MSGID=? AND {where}',
                                [msg_id] + args).fetchone()

    def bbs_web_out_page(self, from_call, exclude_flags=(), before_id=None, limit=50):
        sql, args = 'from_call=?', [from_call]
        if exclude_flags:
            sql += ' AND flag NOT IN (' + ','.join('?' * len(exclude_flags)) + ')'
            args.extend(exclude_flags)
        if before_id:
            sql += ' AND MID<?'
            args.append(before_id)
        return self.con.execute('SELECT MID, BID, from_call, to_call, to_bbs, subject, time, flag FROM pms_out_msg'
                                f' WHERE {sql} ORDER BY MID DESC LIMIT ?', args + [min(limit, 100)]).fetchall()

    def bbs_web_rubrics(self, typ='B', exclude_flags=(), limit=500):
        where, args = self._where(typ, None, None, exclude_flags)
        return self.con.execute(f'SELECT to_call, COUNT(*) FROM pms_in_msg WHERE {where} GROUP BY to_call'
                                ' ORDER BY to_call LIMIT ?', args + [limit]).fetchall()


class TestFacade(unittest.TestCase):
    def setUp(self):
        self.db = RefDB()
        self.f = BbsWebFacade(self.db)
        self.a1 = self.db.add_in('P', 'MD1ABC', subject=b'F\xfcr A')        # Latin-1 bytes stay bytes
        self.a_dl = self.db.add_in('P', 'MD1ABC', flag='DL')
        self.a_h = self.db.add_in('P', 'MD1ABC', flag='H')
        self.b1 = self.db.add_in('P', 'MD2XYZ', subject=b'Geheim fuer B')
        self.bl1 = self.db.add_in('B', 'ALLE', subject=b'Rundspruch 100%')
        self.bl2 = self.db.add_in('B', 'TECHNIK', subject=b'Antenne')
        self.bl_h = self.db.add_in('B', 'ALLE', flag='H')

    def test_a_never_sees_b(self):
        res = self.f.list('md1abc-7', 'P')
        self.assertEqual([i['mid'] for i in res['items']], [self.a1])
        self.assertEqual(res['total'], 1)
        self.assertIsNone(self.f.read('MD1ABC', 'P', self.b1))
        self.assertIsNone(self.f.read('MD1ABC', 'B', self.b1))           # a PN is no bulletin
        self.assertEqual(self.f.list('MD1ABC', 'B', rubric='MD2XYZ')['items'], [])
        for q in self.db.queries:
            if q[1] == 'P':
                self.assertEqual(q[2], 'MD1ABC')
            self.assertEqual(q[3], ('DL', 'H'))

    def test_dl_and_hold_hidden(self):
        self.assertIsNone(self.f.read('MD1ABC', 'P', self.a_dl))
        self.assertIsNone(self.f.read('MD1ABC', 'P', self.a_h))
        self.assertIsNone(self.f.read('MD1ABC', 'B', self.bl_h))
        self.assertEqual({i['mid'] for i in self.f.list('MD1ABC', 'B')['items']}, {self.bl1, self.bl2})
        self.assertEqual(self.f.rubrics(), [{'rubric': 'ALLE', 'count': 1}, {'rubric': 'TECHNIK', 'count': 1}])

    def test_read_bytes_copy(self):
        item = self.f.read('MD1ABC', 'P', self.a1)
        self.assertEqual(item['subject'], b'F\xfcr A')
        self.assertEqual(item['msg'], b'Text')
        self.assertEqual(item['header'], b'R:x')
        self.assertIs(item['new'], True)
        self.assertEqual(self.f.new_count('MD1ABC'), 1)
        self.assertEqual(self.f.new_count('MD2XYZ'), 1)

    def test_subject_filter_masks_wildcards(self):
        self.assertEqual([i['mid'] for i in self.f.list('MD1ABC', 'B', subject='100%')['items']], [self.bl1])
        # literal search: '%' finds only the subject that contains a '%', '_' matches no character
        self.assertEqual([i['mid'] for i in self.f.list('MD1ABC', 'B', subject='%')['items']], [self.bl1])
        self.assertEqual(self.f.list('MD1ABC', 'B', subject='_')['items'], [])

    def test_bad_input(self):
        for call in ('', None, 'ABC', 'MD1ABC;--', 5):
            self.assertEqual(self.f.list(call, 'P')['items'], [], call)
            self.assertIsNone(self.f.read(call, 'P', self.a1))
        self.assertEqual(self.f.list('MD1ABC', 'X')['items'], [])
        for mid in (0, -1, '1', True, None):
            self.assertIsNone(self.f.read('MD1ABC', 'P', mid))
        self.assertEqual(self.f.list('MD1ABC', 'B', rubric="ALLE' OR 1=1")['items'], [])

    def test_keyset_pages(self):
        for n in range(130):
            self.db.add_in('B', 'ALLE', subject=f'n{n}'.encode())
        seen, before, totals = [], None, []
        self.db.queries.clear()
        while True:
            page = self.f.list('MD1ABC', 'B', before_id=before, limit=500)
            totals.append(page['total'])
            self.assertLessEqual(len(page['items']), MAX_LIMIT)
            seen += [i['mid'] for i in page['items']]
            before = page['next']
            if before is None:
                break
        self.assertEqual(len(seen), 132)
        self.assertEqual(seen, sorted(seen, reverse=True))
        # R28 (finding DEV-Web): the total is counted once, on the first page - not again per page
        self.assertEqual(totals[0], 132)
        self.assertEqual(totals[1:], [None] * (len(totals) - 1))
        self.assertEqual(sum(1 for q in self.db.queries if q[0] == 'count'), 1)

    def test_outbox_own_only(self):
        own = self.db.add_out('MD1ABC', 'MD2XYZ')
        sent = self.db.add_out('MD1ABC', 'MD3QQQ', flag='S+')
        bad = self.db.add_out('MD1ABC', 'MD3QQQ', flag='EO')
        self.db.add_out('MD1ABC', 'MD3QQQ', flag='DL')
        self.db.add_out('MD2XYZ', 'MD1ABC')
        items = self.f.outbox('MD1ABC')['items']
        self.assertEqual([(i['mid'], i['state']) for i in items],
                         [(bad, 'problem'), (sent, 'forwarded'), (own, 'waiting')])

    def test_commands_have_roles(self):
        self.assertEqual(set(COMMANDS), {'bbs.list', 'bbs.read', 'bbs.outbox', 'bbs.rubrics', 'bbs.new_count'})
        self.assertTrue(all(COMMANDS.values()))

    @staticmethod
    def _fill_bulletins(db, n):
        rows = [('B1', 'MD9SND', 'MD9BBS', 'ALLE' if k % 2 else 'TECHNIK', '', 5, f'Bulletin {k}'.encode(),
                 b'', b'x', '', 't', 'rx', 1, 'IN', 'B') for k in range(n)]
        db.con.executemany(
            'INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, path,'
            ' time, rx_time, new, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)

    @staticmethod
    def _page_cost(n):
        """ SQLite VM steps of the page queries for page 1 and 2 of a rubric in a table of n bulletins,
        counted with the progress handler (no wall clock: the suite runs on loaded machines).
        The count query is left out: it reads all matching rows by design (DEV-BBS works on it). """
        db = RefDB()
        TestFacade._fill_bulletins(db, n)
        facade = BbsWebFacade(db)
        steps = [0]
        in_page = [False]

        def tick():
            if in_page[0]:
                steps[0] += 1
            return 0

        def page(*a, **k):
            in_page[0] = True
            try:
                return RefDB.bbs_web_in_page(db, *a, **k)
            finally:
                in_page[0] = False

        db.bbs_web_in_page = page
        db.con.set_progress_handler(tick, 10)
        first = facade.list('MD1ABC', 'B', rubric='TECHNIK')
        second = facade.list('MD1ABC', 'B', rubric='TECHNIK', before_id=first['next'])
        db.con.set_progress_handler(None, 0)
        return steps[0], first, second, db

    def test_20000_bulletins_page_fast(self):
        """ Paging uses the index: the cost of a page does not grow with the table (2000 vs 20000 rows) """
        small, _first, _second, _db = self._page_cost(2000)
        big, first, second, db = self._page_cost(20000)
        self.assertEqual(len(second['items']), 50)
        self.assertTrue(all(item['to_call'] == 'TECHNIK' for item in first['items'] + second['items']))
        self.assertTrue(all(item['mid'] < first['next'] for item in second['items']))
        self.assertGreater(small, 0)
        self.assertLess(big, small * 1.5 + 10)      # a scan would cost about 10 times as much
        where, args = RefDB._where('B', 'TECHNIK', None, HIDDEN_FLAGS, before_id=first['next'])
        plan = ' '.join(str(row[-1]) for row in db.con.execute(
            f'EXPLAIN QUERY PLAN SELECT {IN_COLS} FROM pms_in_msg WHERE {where} ORDER BY MSGID DESC LIMIT ?',
            args + [50]))
        self.assertIn('USING INDEX', plan)
        self.assertNotIn('TEMP B-TREE', plan)       # ORDER BY from the index, no sort of all rows


class TestFacadeIsolation(unittest.TestCase):
    def test_imports_no_runtime_objects(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bbs', 'bbs_web_facade.py')
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module or '')
        self.assertEqual(names, {'re'})


if __name__ == '__main__':
    unittest.main()
