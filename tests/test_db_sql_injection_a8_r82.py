"""
Audit A8 / N2/7 (KOORDINATION>BBS-244): a forward mail whose text or subject looks like a SQL injection
pattern is stored (the INSERT is parameterised), and the log holds only field names and lengths, never the
text. Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from db_fixtures import make_memory_db
from fnc.sql_fnc import search_sql_injections, sql_text_tag

SECRET = "Treffen bei Anna' OR 1=1 -- Hausnummer 7"


def mail(db, bid, subject='test', msg=b'hello\r\n', sender='MD1ABC'):
    return db.bbs_insert_msg_fm_fwd({
        'bid_mid': bid, 'sender': sender, 'sender_bbs': 'MD1BBS.#TST.DEU.EU', 'flag': '$',
        'message_type': 'P', 'recipient_bbs': 'MD3BBS.#TST.DEU.EU', 'receiver': 'MD3XYZ',
        'subject': subject, 'path': [], 'msg': msg, 'header': b'R:261229/0100Z @:MD1BBS\r\n',
        'message_size': len(msg), 'time': '2026-12-29 01:00:00', 'fwd_path': []})


def stored(db):
    return {r[0]: (r[1], bytes(r[2])) for r in
            db._send_query("SELECT BID, subject, msg FROM pms_in_msg ORDER BY MSGID;") or ()}


class TestForwardMailKept(unittest.TestCase):

    def setUp(self):
        from cfg import log_helpers
        self.db = make_memory_db(with_data=False)
        patcher = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle(60))   # fresh per test
        patcher.start()
        self.addCleanup(patcher.stop)

    def _logged(self, fn):
        with self.assertLogs(level='WARNING') as cm:
            res = fn()
        return res, '\n'.join(cm.output)

    def test_text_with_pattern_is_stored_and_not_logged(self):
        res, log = self._logged(lambda: mail(self.db, 'A00001MD1BBS', msg=SECRET.encode() + b'\r\n'))
        self.assertTrue(res)
        self.assertEqual(stored(self.db)['A00001MD1BBS'][1], SECRET.encode() + b'\r')    # GCV-68: CR line ends
        self.assertIn('A00001MD1BBS', log)
        self.assertIn('msg', log)
        self.assertNotIn('Anna', log)
        self.assertNotIn('1=1', log)

    def test_subject_with_pattern_is_stored_unchanged(self):
        subj = "Re: x' union select y"
        res, log = self._logged(lambda: mail(self.db, 'A00002MD1BBS', subject=subj))
        self.assertTrue(res)
        self.assertEqual(stored(self.db)['A00002MD1BBS'][0], subj)
        self.assertIn('subject', log)
        self.assertNotIn('union', log.lower())

    def test_many_bad_mails_give_one_warning(self):
        with self.assertLogs(level='WARNING') as cm:
            for n in range(5):
                self.assertTrue(mail(self.db, f'B0000{n}MD1BBS', subject="a' or 1=1", msg=SECRET.encode()))
        self.assertEqual(len(cm.records), 1)
        self.assertIn('subject, msg', cm.output[0])
        self.assertEqual(len(stored(self.db)), 5)

    def test_table_survives_the_classic_payload(self):
        self.assertTrue(mail(self.db, 'A00003MD1BBS', subject="x'); DROP TABLE pms_in_msg; --"))
        self.assertTrue(mail(self.db, 'A00004MD1BBS'))
        self.assertEqual(sorted(stored(self.db)), ['A00003MD1BBS', 'A00004MD1BBS'])

    def test_mid_check_with_pattern_queries_normally(self):
        mail(self.db, "A00005' OR 1=1")
        with self.assertLogs(level='DEBUG') as cm:
            self.assertTrue(self.db.bbs_check_mid_exists("A00005' OR 1=1"))
        self.assertNotIn('1=1', '\n'.join(cm.output))
        self.assertFalse(self.db.bbs_check_mid_exists("NOPE' OR 1=1"))


class TestSearchFunction(unittest.TestCase):

    def test_hit_logs_length_only_at_debug(self):
        with self.assertLogs(level='DEBUG') as cm:
            self.assertTrue(search_sql_injections(SECRET.encode()))
        out = '\n'.join(cm.output)
        self.assertNotIn('Anna', out)
        self.assertNotIn('sha', out)
        self.assertIn(f'len {len(SECRET.encode())}', out)
        self.assertTrue(all(r.levelname == 'DEBUG' for r in cm.records))

    def test_plain_text_and_none(self):
        self.assertFalse(search_sql_injections('73 de MD1ABC, alles klar'))
        self.assertFalse(search_sql_injections(None))
        self.assertFalse(search_sql_injections(b''))

    def test_tag_is_the_length_only(self):
        self.assertEqual(sql_text_tag('abc'), 'len 3')
        self.assertEqual(sql_text_tag(b'abc'), 'len 3')
        self.assertEqual(sql_text_tag(None), 'len 0')


if __name__ == '__main__':
    unittest.main()
