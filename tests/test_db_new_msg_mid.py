"""
Bug hunt DB under concurrent access (22.12.): bbs_insert_new_msg / bbs_insert_incoming_msg_to_fwd returned the
"last MID" of pms_out_msg, read in a second call after the INSERT. When another thread inserted a mail in between
(GUI 'new mail' in the Tk thread, system mails and forward in the core thread) the caller got that mail's MID and
went on (BID, forward queue) with the wrong mail. Now the row id of the INSERT itself. All values are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import types
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from sql_db.db_main import SQL_Database


def mail(n, bid=None):
    body = f'body {n}'.encode()
    m = {'sender': 'MD1ABC', 'sender_bbs': 'MD1BBS.#TST.DEU.EU', 'receiver': 'MD3XYZ',
         'recipient_bbs': 'MD2BBS.#TST.DEU.EU', 'subject': f'mail {n}', 'msg': body, 'message_size': len(body),
         'message_type': 'P', 'header': b'R:261222/2300Z @:MD2BBS.#TST.DEU.EU'}
    if bid:
        m['bid_mid'] = bid
    return m


class TestNewMsgMid(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        with mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace()), \
                mock.patch('sql_db.db_main.MYSQL', False):
            self.db = SQL_Database(port_handler=None)
        with self.assertLogs('PoPT', 'INFO'):
            self.db.check_tables_exists('bbs')

    def tearDown(self):
        with self.assertLogs('PoPT', 'INFO'):
            self.db.close_db()
        super().tearDown()

    def subject(self, mid):
        return self.db.bbs_get_msg_fm_outTab_by_mid(mid).get('subject')

    def other_insert_right_after(self):
        """ Another mail is inserted right after each INSERT into pms_out_msg (as a second thread would) """
        backend = self.db.db
        conn = backend.conn
        count = [0]

        def after(result, query):
            if 'INSERT INTO `pms_out_msg`' in query and not count[0]:
                count[0] += 1
                conn.execute("INSERT INTO pms_out_msg (from_call, to_call, subject, type) "
                             "VALUES ('MD9ZZZ', 'MD8ZZZ', 'other', 'P');")
            return result
        names = [n for n in ('execute_insert', 'execute_query_bin') if hasattr(backend, n)]
        patches = []
        for name in names:
            real = getattr(backend, name)
            patches.append(mock.patch.object(backend, name,
                                             side_effect=lambda q, d, _real=real, **kw: after(_real(q, d, **kw), q)))
        return patches

    def check_own_mid(self, insert, m):
        patches = self.other_insert_right_after()
        for p in patches:
            p.start()
        try:
            mid = insert(m)
        finally:
            for p in patches:
                p.stop()
        self.assertTrue(mid)
        self.assertEqual(self.subject(mid), m['subject'])

    def test_new_msg_gets_its_own_mid(self):
        self.db.bbs_insert_new_msg(mail(1))
        self.check_own_mid(self.db.bbs_insert_new_msg, mail(2))

    def test_incoming_to_fwd_gets_its_own_mid(self):
        self.check_own_mid(self.db.bbs_insert_incoming_msg_to_fwd, mail(3, bid='000003MD3BBS'))

    def test_threads(self):
        wrong, lock = [], threading.Lock()

        def worker(k):
            for i in range(60):
                m = mail(k * 1000 + i)
                ins = self.db.bbs_insert_new_msg if i % 2 else self.db.bbs_insert_incoming_msg_to_fwd
                if not i % 2:
                    m['bid_mid'] = f'{k * 1000 + i:06d}MD3BBS'
                mid = ins(m)
                if self.subject(mid) != m['subject']:
                    with lock:
                        wrong.append((m['subject'], mid))
        workers = [threading.Thread(target=worker, args=(k,), daemon=True) for k in range(4)]
        for w in workers:
            w.start()
        for w in workers:
            w.join(30)
        self.assertEqual(wrong, [])

    def test_db_off_gives_0(self):
        with mock.patch.object(self.db, '_call_backend', return_value=None):
            self.assertEqual(self.db.bbs_insert_new_msg(mail(4)), 0)


if __name__ == '__main__':
    unittest.main()
