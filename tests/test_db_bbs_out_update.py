"""KOORDINATION>BBS-105: bbs_update_out_msg writes only a draft (E) or template (VL) of the outbox.

The compose window and bbs.msg_save check the flag before; the WHERE closes the time between the check and the
UPDATE, so the DB itself never overwrites a mail in the forward (F, S+ ...) or a deleted one. Memory SQLite.
Inventions only (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from db_fixtures import make_memory_db


def struc(subject='Wochenrunde', msg=b'Hallo', mid=''):
    return {'sender': 'MD1USR', 'sender_bbs': 'MD1BBS.#HH.DEU.EU', 'receiver': 'MD2ABC',
            'recipient_bbs': 'MD2BBS.#BY.DEU.EU', 'subject': subject, 'msg': msg, 'message_size': len(msg),
            'message_type': 'P', 'mid': mid}


class TestOutUpdate(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('bbs')

    def row(self, mid):
        return self.db._send_query_bin("SELECT subject, msg, flag FROM pms_out_msg WHERE MID=%s;", (mid,))[0]

    def flag(self, mid, flag):
        self.db._commit_query_bin("UPDATE pms_out_msg SET flag=%s WHERE MID=%s;", (flag, mid))

    def test_draft_and_template_written(self):
        mid = self.db.bbs_insert_new_msg(struc())
        self.assertEqual(self.row(mid)[2], 'E')
        self.assertTrue(self.db.bbs_update_out_msg(struc('Neu', b'Text 2', mid)))
        self.assertEqual(tuple(self.row(mid))[:2], ('Neu', b'Text 2'))
        self.flag(mid, 'VL')
        self.assertTrue(self.db.bbs_update_out_msg(struc('Vorlage', b'T', mid)))
        self.assertEqual(self.row(mid)[0], 'Vorlage')

    def test_mail_in_the_forward_never_overwritten(self):
        for flag in ('F', 'S+', 'S-', 'DL', 'H'):
            mid = self.db.bbs_insert_new_msg(struc())
            self.flag(mid, flag)
            with self.subTest(flag):
                self.assertFalse(self.db.bbs_update_out_msg(struc('Fremd', b'X', mid)))
                self.assertEqual(tuple(self.row(mid)), ('Wochenrunde', b'Hallo', flag))

    def test_flag_e_only(self):
        """ KOORDINATION>BBS-114 (CORE>BBS-23): bbs.msg_save asks for a draft only, a template stays """
        mid = self.db.bbs_insert_new_msg(struc())
        self.assertTrue(self.db.bbs_update_out_msg(struc('Neu', b'N', mid), flags=('E',)))
        self.flag(mid, 'VL')
        self.assertFalse(self.db.bbs_update_out_msg(struc('Fremd', b'X', mid), flags=('E',)))
        self.assertEqual(tuple(self.row(mid)), ('Neu', b'N', 'VL'))
        self.assertTrue(self.db.bbs_update_out_msg(struc('Vorlage', b'V', mid), flags=('VL',)))
        for bad in ((), ('F',), ('E', 'S+'), None):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.db.bbs_update_out_msg(struc('Fremd', b'X', mid), flags=bad)
        self.assertEqual(tuple(self.row(mid)), ('Vorlage', b'V', 'VL'))

    def test_bbs_update_msg_passes_the_flags(self):
        from bbs.bbs_main import BBS
        bbs = object.__new__(BBS)
        bbs._db = self.db
        mid = self.db.bbs_insert_new_msg(struc())
        self.flag(mid, 'VL')
        self.assertFalse(bbs.update_msg(struc('Fremd', b'X', mid), flags=('E',)))
        self.assertTrue(bbs.update_msg(struc('Vorlage', b'V', mid)))              # the center: draft or template
        self.assertEqual(tuple(self.row(mid)), ('Vorlage', b'V', 'VL'))

    def test_unknown_or_no_mid(self):
        self.assertFalse(self.db.bbs_update_out_msg(struc(mid=999)))
        self.assertFalse(self.db.bbs_update_out_msg(struc(mid='')))


if __name__ == '__main__':
    unittest.main()
