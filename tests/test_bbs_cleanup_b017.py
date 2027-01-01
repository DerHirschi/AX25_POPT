"""PRIO 141 (R75): the one-time repair of a BBS database, doc/Scripts/bbs_cleanup_b017.py (guide for sysops:
doc/anleitungen/bbs_db_reparatur_b017.md). The tool imports nothing from PoPT; these tests hold it against today's PoPT:
the tables of sql_db/sql_str.py (a DB as PoPT creates it), the receive parser of today (a correct mail is never
a repair case, also with CRLF line ends), an imported mail. Plus the repairs, both modes, the dry run, the backup
under the write lock, a busy, damaged or foreign file. Temporary SQLite files only, invented calls MD<n>xxx."""
import importlib.util
import logging
import os
import sqlite3
import tempfile
import unittest

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'doc', 'Scripts', 'bbs_cleanup_b017.py')
_SPEC = importlib.util.spec_from_file_location('bbs_cleanup_b017', _PATH)
t = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(t)

R1 = b'R:261219/1200Z @:MD1BBS.#TST.DEU.EU #:1 $:11_MD1BBS'
R2 = b'R:261219/1100Z 11@MD7BOX.#TST.DEU.EU BPQK6.0.24'


def _db(path, rows):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE pms_in_msg (MSGID INTEGER PRIMARY KEY, BID TEXT, from_call TEXT, from_bbs TEXT, "
                "to_call TEXT, to_bbs TEXT, size INTEGER, subject TEXT, header BLOB, msg BLOB, path TEXT, "
                "time TEXT, rx_time TEXT, new INTEGER, flag TEXT, typ TEXT)")
    for r in rows:
        con.execute("INSERT INTO pms_in_msg (MSGID, BID, from_bbs, size, subject, header, msg, typ) "
                    "VALUES (?,?,?,?,?,?,?,?)", r)
    con.commit()
    con.close()


class TestRepairs(unittest.TestCase):
    def test_wp_lines_below_stamps(self):
        h = b'\r'.join([b'WP Update', R1, b'On 261219 MD8XYZ/U @ MD1BBS zip 12345 Max Ort'])
        new_h, new_m = t.repair_text_in_header(h, b'')
        self.assertEqual(b'WP Update\r' + R1, new_h)
        self.assertEqual(b'On 261219 MD8XYZ/U @ MD1BBS zip 12345 Max Ort', new_m)

    def test_second_block(self):
        h = b'Titel\r' + R1 + b'\r\rErster Absatz'
        new_h, new_m = t.repair_text_in_header(h, b'Zweiter')
        self.assertEqual(b'Titel\r' + R1, new_h)
        self.assertEqual(b'Erster Absatz\r\rZweiter', new_m)

    def test_head_block_untouched(self):
        self.assertIsNone(t.repair_text_in_header(b'Titel\r' + R1 + b'\r\rFrom: MD8XYZ', b'Text'))
        self.assertIsNone(t.repair_text_in_header(b'Titel\r' + R1, b'Text'))

    def test_from_bbs_lowest_stamp(self):
        self.assertEqual('MD7BOX.#TST.DEU.EU', t.repair_from_bbs(b'T\r' + R1 + b'\r' + R2))
        self.assertEqual('MD1BBS.#TST.DEU.EU', t.repair_from_bbs(b'T\n' + R1))
        self.assertEqual('', t.repair_from_bbs(b'T\rno stamp'))


class TestApply(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self._tmp.name, 'popt_db')
        f1 = b'Titel\r' + R1 + b'\rFrom: MD8XYZ@MD1BBS\rTo: ALL'
        _db(self.db, [
            (1, '11_MD1BBS', '', len(f1) + 4 + 50, 'Titel', f1, b'Rest', 'B'),        # F1_LOST + FROM_BBS_EMPTY
            (2, '12_MD1BBS', 'MD1BBS.#TST.DEU.EU', 0, 'WP', b'WP\r' + R1 + b'\rOn 261219 X', b'', 'P'),
            (3, '13_MD1BBS', '', 10, 'x', b'x\r' + R1, b'T', 'B'),                    # FROM_BBS_EMPTY only
        ])

    def tearDown(self):
        self._tmp.cleanup()

    def _rows(self):
        con = sqlite3.connect(self.db)
        try:
            return {r[0]: r[1:] for r in con.execute("SELECT MSGID, from_bbs, header, msg FROM pms_in_msg")}
        finally:
            con.close()

    def test_dry_run_counts_and_writes_nothing(self):
        before = self._rows()
        res = t.scan(self.db, 'repair')
        self.assertEqual(1, res['categories']['F1_LOST']['total'])
        self.assertEqual({'mark': 1, 'text': 1, 'from_bbs': 2},
                         {k: v['total'] for k, v in res['changes'].items()})
        self.assertEqual(before, self._rows())

    def test_mode_mark_only_marks(self):
        before = self._rows()
        res = t.apply(self.db, 'mark', os.path.join(self._tmp.name, 'bak'))
        self.assertEqual({'mark': 1}, {k: v['total'] for k, v in res['written'].items()})
        self.assertEqual(before, self._rows())
        con = sqlite3.connect(self.db)
        self.assertEqual([(1, '11_MD1BBS', 'TEXT_INCOMPLETE')],
                         con.execute("SELECT MSGID, BID, mark FROM pms_in_mark").fetchall())
        con.close()
        self.assertTrue(os.path.isfile(os.path.join(self._tmp.name, 'bak', 'popt_db')))

    def test_mode_repair_and_idempotent(self):
        t.apply(self.db, 'repair', os.path.join(self._tmp.name, 'bak1'))
        rows = self._rows()
        self.assertEqual('MD1BBS.#TST.DEU.EU', rows[1][0])
        self.assertEqual(b'On 261219 X', bytes(rows[2][2]))
        self.assertEqual(b'WP\r' + R1, bytes(rows[2][1]))
        res = t.apply(self.db, 'repair', os.path.join(self._tmp.name, 'bak2'))
        self.assertEqual({}, res['written'])
        again = t.scan(self.db, 'repair')               # R75: the second dry run has nothing to change
        self.assertEqual({}, again['changes'])
        self.assertEqual(1, again['categories']['F1_LOST']['total'])

    def test_busy_db_refused_and_unchanged(self):
        other = sqlite3.connect(self.db)
        other.execute('PRAGMA journal_mode=WAL')
        other.execute('BEGIN IMMEDIATE')
        other.execute("UPDATE pms_in_msg SET subject='y' WHERE MSGID=3")
        try:
            with self.assertRaises((RuntimeError, sqlite3.OperationalError)):
                t.apply(self.db, 'repair', os.path.join(self._tmp.name, 'bak'))
        finally:
            other.rollback()
            other.close()
        self.assertEqual('', self._rows()[1][0])

    def test_main_needs_mode_for_apply(self):
        self.assertEqual(2, t.main([self.db, '--apply']))
        self.assertEqual(0, t.main([self.db]))



def _popt_db(path):
    """ an empty BBS database with the tables exactly as PoPT creates them (SQLite) """
    from sql_db.sql_str import SQLITE_BBS_TABLES
    con = sqlite3.connect(path)
    for ddl in SQLITE_BBS_TABLES.values():
        con.executescript(ddl)
    con.commit()
    con.close()


def _parse(text: bytes) -> dict:
    """ the fields a mail gets from today's receive parser (as tests/test_bbs_fwd_no_fromto) """
    from bbs.bbs_fnc import parse_forward_header
    from bbs.bbs_fwd_connection import parse_rx_mail
    hdr = parse_forward_header(f'FB B MD5ABC EU ALL 4711_MD3AAA {len(text)}')
    hdr.update(hold=False, bin_mode=False)
    headers = {hdr['bid_mid']: hdr}
    parse_rx_mail(headers, text, 'T ')
    return headers[hdr['bid_mid']]


R3 = b'R:261224/0412z @:MD3AAA.#TST.DEU.EU [Test] $:4711_MD3AAA'
R4 = b'R:261224/0400z 4711@MD5BBB.#TST.DEU.EU BPQK6'
TODAY = {
    'openbcm': b'Titel\r' + R3 + b'\r' + R4 + b'\rFrom: MD5ABC@MD5BBB.#TST.DEU.EU\rTo: ALL@EU\r\rErster\r\rZweiter\r',
    'openbcm_x_head': b'Titel\r' + R3 + b'\rFrom: MD5ABC@MD5BBB\rTo: ALL@EU\rX-Info: a\r\rText\r',
    'openbcm_crlf': (b'Titel\r\n' + R3 + b'\r\n' + R4 + b'\r\nFrom: MD5ABC@MD5BBB\r\nTo: ALL@EU\r\n\r\n'
                     + b'Zeile eins\r\nZeile zwei\r\n\r\nAbsatz zwei mit etwas mehr Text\r\n'),
    'openbcm_lf': b'Titel\n' + R3 + b'\nFrom: MD5ABC@MD5BBB\nTo: ALL@EU\n\nText\nmehr\n',
    'fbb_wp': b'WP Update\r' + R3 + b'\rOn 261224 MD5ABC/U @ MD3AAA.#TST.DEU.EU zip ? Name\r',
    'blank_line': b'Titel\r' + R3 + b'\r\rErster\r\rZweiter\r',
    'no_blank_line': b'Titel\r' + R3 + b'\rText direkt\rnoch eine\r',
    'no_stamp': b'Titel\rText ohne R\r',
}


class TestTodaysPopt(unittest.TestCase):
    """ R75: the tool against the schema and the parser of today """

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = os.path.join(self._tmp.name, 'popt_db')

    def test_mark_table_as_popt_creates_it(self):
        from sql_db.sql_str import SQL_CREATE_PMS_IN_MARK_TAB
        norm = lambda ddl: ' '.join(ddl.split())      # noqa: E731
        self.assertEqual(norm(SQL_CREATE_PMS_IN_MARK_TAB), norm(t.MARK_TABLE_DDL))

    def test_a_correct_mail_of_today_is_no_repair_case(self):
        for name, text in TODAY.items():
            with self.subTest(name):
                row = _parse(text)
                self.assertEqual([], t.classify(row['header'], row['msg'], row['message_size'], row['sender_bbs'],
                                                row['bid'], row['subject']))

    def test_a_lost_paragraph_is_still_found_with_crlf(self):
        row = _parse(TODAY['openbcm_crlf'])
        lost = b'Ein erster Absatz, den der alte Parser verlor.\r\n\r\n'
        self.assertEqual(['F1_LOST'], t.classify(row['header'], row['msg'], int(row['message_size']) + len(lost),
                                                 row['sender_bbs'], row['bid'], row['subject']))
        row = _parse(TODAY['openbcm'])
        self.assertEqual(['F1_LOST'], t.classify(row['header'], row['msg'], int(row['message_size']) + 30,
                                                 row['sender_bbs'], row['bid'], row['subject']))

    def test_an_imported_mail_is_no_repair_case(self):
        from bbs.bbs_mail_import import r_header
        header = r_header('Titel', [R3, R4], 'MD5ABC@MD5BBB.#TST.DEU.EU', 'ALL@EU')
        self.assertEqual([], t.classify(header, b'Text\r\n', 6, 'MD5BBB.#TST.DEU.EU', '4711_MD3AAA', 'Titel'))

    def test_a_db_as_popt_creates_it(self):
        _popt_db(self.db)
        row = _parse(TODAY['openbcm'])
        con = sqlite3.connect(self.db)
        con.execute("INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, "
                    "time, rx_time, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ('4711_MD3AAA', 'MD5ABC', row['sender_bbs'], 'ALL', 'EU', row['message_size'], 'Titel',
                     row['header'], row['msg'], '2026-12-24 04:12:00', '2026-12-24 04:13:00', 'IN', 'B'))
        lost = b'Titel\r' + R3 + b'\rFrom: MD5ABC@MD5BBB\rTo: ALL@EU'
        con.execute("INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, "
                    "time, rx_time, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ('12_MD3AAA', 'MD5ABC', 'MD5BBB', 'ALL', 'EU', len(lost) + 80, 'Titel', lost, b'Rest',
                     '2026-12-24 04:12:00', '2026-12-24 04:13:00', 'IN', 'B'))
        con.commit()
        con.close()
        res = t.scan(self.db, 'mark')
        self.assertEqual((res['rows'], res['categories']['F1_LOST']['total']), (2, 1))
        out = t.apply(self.db, 'mark', os.path.join(self._tmp.name, 'bak'))
        self.assertEqual(out['written']['mark']['total'], 1)
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("SELECT BID, mark FROM pms_in_mark").fetchall(),
                         [('12_MD3AAA', 'TEXT_INCOMPLETE')])
        con.close()

    def test_foreign_or_damaged_file_is_refused(self):
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE pms_in_msg (MSGID INTEGER PRIMARY KEY, header BLOB)")
        con.commit()
        con.close()
        with self.assertRaises(t.SchemaError):
            t.scan(self.db)
        self.assertEqual(1, t.main([self.db]))
        with open(self.db, 'r+b') as f:                 # a file that is no SQLite database
            f.write(b'kaputt' * 20)
        self.assertEqual(1, t.main([self.db]))

    def test_path_with_special_characters(self):
        path = os.path.join(self._tmp.name, 'a?b#c%d')
        os.makedirs(path)
        db = os.path.join(path, 'popt_db')
        _popt_db(db)
        self.assertEqual(t.scan(db)['rows'], 0)
        self.assertEqual(t.apply(db, 'repair', os.path.join(self._tmp.name, 'bak'))['written'], {})

    def test_backup_is_taken_under_the_write_lock(self):
        _popt_db(self.db)
        seen = {}
        real = t.backup

        def spy(db_path, target_dir=''):
            other = sqlite3.connect(db_path, timeout=0)
            try:
                other.execute("INSERT INTO pms_in_mark (MSGID, BID, mark, ts) VALUES (9, 'x', 'y', 'z')")
                other.commit()
                seen['locked'] = False
            except sqlite3.OperationalError:
                seen['locked'] = True
            finally:
                other.close()
            return real(db_path, target_dir)

        t.backup = spy
        try:
            t.apply(self.db, 'mark', os.path.join(self._tmp.name, 'bak'))
        finally:
            t.backup = real
        self.assertTrue(seen['locked'])


if __name__ == '__main__':
    unittest.main()
