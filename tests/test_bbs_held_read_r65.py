"""BBS hunt R65 (KOORDINATION 321): held mails (flag H, R41) are not the user's yet. At the BOX prompt R, SR and K on
a held number answer exactly like a number that does not exist (no oracle), R leaves it unread, KM and MR leave it
alone, the new-PN count leaves it out; the sysop reads it with RH/LH. Through cliBOX with the real memory DB.
POP3, NNTP and the web exclude H already (their own tests). Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import patch

from cli_fake import make_cli
from db_fixtures import make_memory_db
from test_db_bbs_search import put_in

from bbs.bbs_main import BBS

USER = 'MD1USR'
MISSING = 99


class Base(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)
        put_in(self.db, 'PIN1_MD2X', to_call=USER, typ='P', flag='IN', subject=b'Eigene', msg=b'own text')
        put_in(self.db, 'PH2_MD2X', to_call=USER, typ='P', flag='H', subject=b'Gehalten', msg=b'held text')
        put_in(self.db, 'BIN3_MD2X', to_call='ALL', to_bbs='WW', typ='B', flag='IN', subject=b'Rund', msg=b'bl')
        put_in(self.db, 'BH4_MD2X', to_call='ALL', to_bbs='WW', typ='B', flag='H', subject=b'Spam', msg=b'held bl')
        self.ids = {bid: mid for mid, bid in self.db._send_query_bin("SELECT MSGID, BID FROM pms_in_msg;", ())}
        box = BBS.__new__(BBS)
        box._db = self.db
        self.c, _sent = make_cli('BOX', call=USER)
        self.c._port_handler.get_bbs.return_value = box
        p = patch.object(type(self.c), '_call_unproven', return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def cmd(self, name, *args):
        self.c._parameter = [str(a).encode() for a in args]
        return getattr(self.c, '_cmd_box_' + name)()

    def row(self, bid):
        return tuple(self.db._send_query_bin("SELECT flag, new FROM pms_in_msg WHERE BID = %s;", (bid,))[0])

    def same_as_missing(self, name, bid):
        mid = self.ids[bid]
        got = self.cmd(name, mid)
        self.assertEqual(got.replace(str(mid), '#'), self.cmd(name, MISSING).replace(str(MISSING), '#'), (name, bid))


class HeldAtTheBox(Base):
    def test_read_and_reply_held_like_missing(self):
        for name in ('r', 'sr'):
            for bid in ('PH2_MD2X', 'BH4_MD2X'):
                with self.subTest(name=name, bid=bid):
                    self.same_as_missing(name, bid)
        self.assertNotIn('held', self.cmd('r', self.ids['PH2_MD2X']))
        self.assertEqual(self.row('PH2_MD2X'), ('H', 1))                   # still unread for the sysop
        self.assertIn('own text', self.cmd('r', self.ids['PIN1_MD2X']))      # counter: the others read as before
        self.assertIn('bl', self.cmd('r', self.ids['BIN3_MD2X']))
        self.assertEqual(self.row('PIN1_MD2X'), ('IN', 0))

    def test_kill_held_like_missing(self):
        self.same_as_missing('k', 'PH2_MD2X')
        self.assertEqual(self.row('PH2_MD2X'), ('H', 1))                   # not past the hold log
        self.cmd('k', self.ids['PIN1_MD2X'], self.ids['PH2_MD2X'])
        self.assertEqual((self.row('PIN1_MD2X')[0], self.row('PH2_MD2X')[0]), ('DL', 'H'))

    def test_km_mr_and_count_leave_held_alone(self):
        box = self.c._port_handler.get_bbs()
        self.assertEqual(box.get_new_pn_count_by_call(USER), 1)              # the held one is not counted
        self.cmd('mr')
        self.assertEqual((self.row('PIN1_MD2X')[1], self.row('PH2_MD2X')[1]), (0, 1))
        self.db._commit_query_bin("UPDATE pms_in_msg SET new=0 WHERE BID = %s;", ('PH2_MD2X',))
        self.cmd('km')
        self.assertEqual((self.row('PIN1_MD2X')[0], self.row('PH2_MD2X')[0]), ('DL', 'H'))


class OtherPaths(Base):
    """ the other reading ways of a user keep H out already (checked for this head, KOORDINATION 321); counter: the
        same query without 'H' in its exclude list finds the mail, so the test sees it; the sysop's hold list has it """

    def test_web_pop3_nntp(self):
        from bbs.bbs_web_facade import BbsWebFacade
        web = BbsWebFacade(self.db)
        held_pn, held_bl, own = self.ids['PH2_MD2X'], self.ids['BH4_MD2X'], self.ids['PIN1_MD2X']
        self.assertIsNone(web.read(USER, 'P', held_pn))
        self.assertIsNone(web.read(USER, 'B', held_bl))
        self.assertIsNotNone(web.read(USER, 'P', own))
        self.assertEqual(self.db.bbs_pop3_get(held_pn, USER), ())
        self.assertTrue(self.db.bbs_pop3_get(held_pn, USER, exclude_flags=('DL',)))
        self.assertEqual(self.db.bbs_nntp_get(held_bl), ())
        self.assertTrue(self.db.bbs_nntp_get(held_bl, exclude_flags=('DL',)))
        self.assertEqual([mid for mid, _bid in self.db.bbs_pop3_list(USER)[1]], [own])

    def test_sysop_hold_list_has_them(self):
        bids = {str(r[1]) for r in self.db.bbs_get_hold_Tab_for_BBS_gui() or []}
        self.assertTrue({'PH2_MD2X', 'BH4_MD2X'} <= bids, bids)


class Beacon(Base):
    def test_mail_beacon_counts_without_held(self):
        """ KOORDINATION 322: $N and $L of the MAIL beacon leave held mails out; counter: released, they count """
        box = self.c._port_handler.get_bbs()
        box._pms_cfg, box._logTag = {'user': 'MD1BBS', 'regio': '#TEST.DEU.EU'}, 't: '
        values = box._mail_beacon_values()
        self.assertEqual((values['N'], values['L']), (2, self.ids['BIN3_MD2X']))
        self.db._commit_query_bin("UPDATE pms_in_msg SET flag='IN' WHERE flag='H';", ())
        values = box._mail_beacon_values()
        self.assertEqual((values['N'], values['L']), (4, self.ids['BH4_MD2X']))

class SameBytes(Base):
    """ R66 (Security-62 KANN): the answer on a held number is byte for byte the answer once that mail is really
        gone - the same number, nothing replaced; KM, MR and the new-PN count answer as without held mails """

    def raw(self, name, *args):
        got = self.cmd(name, *args)
        return got if isinstance(got, bytes) else str(got).encode('utf-8', 'surrogateescape')

    def drop_held(self):
        self.db._commit_query_bin("DELETE FROM pms_in_msg WHERE flag = 'H';", ())

    def test_read_reply_kill_held_same_bytes_as_gone(self):
        calls = [(name, self.ids[bid]) for name in ('r', 'sr', 'k') for bid in ('PH2_MD2X', 'BH4_MD2X')]
        held = [self.raw(name, mid) for name, mid in calls]
        self.drop_held()
        gone = [self.raw(name, mid) for name, mid in calls]
        for (name, mid), a, b in zip(calls, held, gone):
            with self.subTest(name=name, mid=mid):
                self.assertEqual(a, b)

    def test_km_mr_count_same_bytes_as_without_held(self):
        box = self.c._port_handler.get_bbs()
        own = "UPDATE pms_in_msg SET new = %s, flag = 'IN' WHERE BID = 'PIN1_MD2X';"

        def answers():
            self.db._commit_query_bin(own, (1,))
            count = box.get_new_pn_count_by_call(USER)
            mr = self.raw('mr')
            self.db._commit_query_bin(own, (0,))
            km = self.raw('km')
            return count, mr, km
        with_held = answers()
        self.drop_held()
        self.assertEqual(with_held, answers())


if __name__ == '__main__':
    unittest.main()
