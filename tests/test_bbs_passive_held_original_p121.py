"""PRIO 121 (live log 28.12.): a private mail heard in the passive forward (held, reason passive_pn, BID in the BID
table with status S) refused the original: the partner offered the same BID in the regular forward, PoPT answered
'-' (duplicate) and the partner took it for delivered - the original never came, only the held copy stayed.
Now (bbs_forward.md 3.6): a BID known only by a HELD passive copy (flag H and a PF_HEARD: mark) is wanted ('+');
the original is stored, then exactly that copy goes and its PF_HEARD: marks move to the original. Unchanged: a
passive copy that went on, a held mail of the regular forward, a discarded copy and the passive forward itself
still refuse. Replay: the heard session of tests/test_bbs_passive_fwd (Air) on an in-memory DB, then the real
BBSConnection. Invented calls MD<n>xxx."""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import test_bbs_passive_fwd as pft
from bbs.bbs_constant import FWD_RESP_HLD
from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg
from db_fixtures import make_memory_db
from test_bbs_fwd_w0rli_flow import link

BID = '501_MD2AAA'
PROP = 'FB P MD5USR MD1OWN MD6USR {bid} 300'


class World(pft.Base):
    def setUp(self):
        super().setUp()
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        p = mock.patch('bbs.bbs_fwd_connection.POPT_CFG.get_BBS_cfg', return_value={'enable_fwd': True})
        p.start()
        self.addCleanup(p.stop)
        self.db = make_memory_db(with_data=False)
        self.box = object.__new__(BBS)
        self.box._db = self.db
        self.box._logTag = 'T '
        self.box._pms_cfg = dict(getNew_BBS_cfg(), user=pft.OWN)

    def heard(self, bid=BID):
        """ replay: the passive forward takes the private mail of A to B, held (as live: + the BID table, S) """
        fake = pft.FakeBBS()
        fake._db = self.db
        air = self.session([PROP.format(bid=bid).replace('FB', 'FA').encode()], b'+',
                           [pft.bin_mail(pft.mail_text(bid.encode(), b'Gehoerte Kopie\r'))])
        self.run_air(air, fake)
        self.box.note_rx_bid(bid)
        return self.rows(bid)[0][0]

    def rows(self, bid=BID):
        return [tuple(r) for r in self.db._send_query_bin(
            "SELECT MSGID, flag, msg FROM pms_in_msg WHERE BID = %s ORDER BY MSGID;", (bid,))]

    def conn(self, rej=''):
        bbs = mock.MagicMock()
        bbs.is_bid_in_db = self.box.is_bid_in_db
        bbs.passive_held_copy = self.box.passive_held_copy
        bbs.replace_passive_copy = self.box.replace_passive_copy
        bbs.check_reject_tab.return_value = rej
        bbs.insert_incoming_fwd_bid.return_value = True
        bbs.get_db.return_value = self.db
        bbs.get_fwdCfg = lambda call: {'dest_call': call, 'port_id': 0}
        bbs.get_pms_cfg.return_value = {'bin_mode': False}
        bbs.features_flag = ['F', 'M', 'H']
        return BBSConnection(bbs, link(pft.A), tx=False)

    def offer(self, bid=BID, rej='', store=True):
        c = self.conn(rej)
        answer, _ = c._parse_header([PROP.format(bid=bid).encode()])
        if store and answer in ('+', FWD_RESP_HLD):
            c._parse_msg_safe(pft.mail_text(bid.encode(), b'Das Original\r'))
        return answer


class TestHeldPassiveCopy(World):
    def test_replay_the_original_replaces_the_held_copy(self):
        copy_id = self.heard()
        self.assertEqual(self.rows()[0][1], 'H')
        self.assertEqual(self.db.bbs_bid_get(BID)[4], 'S')                    # the live state
        self.assertEqual(self.box.passive_held_copy(BID), copy_id)
        self.assertEqual(self.offer(), '+')
        [(msg_id, flag, text)] = self.rows()
        self.assertNotEqual(msg_id, copy_id)
        self.assertEqual(flag, '$')                                            # the original goes on as usual
        self.assertIn(b'Das Original', bytes(text))
        self.assertEqual(self.db.bbs_get_in_marks(BID), ['PF_HEARD:' + pft.A, 'PF_HEARD:' + pft.B])
        self.assertEqual(self.offer(store=False), '-')                         # now it is here: a duplicate

    def test_original_held_by_a_rule_stays(self):
        copy_id = self.heard()
        self.assertEqual(self.offer(rej=FWD_RESP_HLD), FWD_RESP_HLD)
        [(msg_id, flag, text)] = self.rows()
        self.assertNotEqual(msg_id, copy_id)
        self.assertEqual((flag, b'Das Original' in bytes(text)), ('H', True))

    def test_original_not_stored_the_copy_stays(self):
        copy_id = self.heard()
        c = self.conn()
        self.assertEqual(c._parse_header([PROP.format(bid=BID).encode()])[0], '+')
        with mock.patch.object(self.db, 'bbs_insert_msg_fm_fwd', return_value=False), \
                mock.patch.object(c, '_keep_rx_error'):
            c._parse_msg_safe(pft.mail_text(BID.encode(), b'Das Original\r'))
        self.assertEqual([r[:2] for r in self.rows()], [(copy_id, 'H')])

    def test_replace_never_deletes_the_only_text(self):
        copy_id = self.heard()
        self.assertFalse(self.box.replace_passive_copy(BID, copy_id))
        self.assertEqual([r[0] for r in self.rows()], [copy_id])


class TestStillRefused(World):
    def test_a_passive_copy_that_went_on(self):
        self.heard()
        self.db.bbs_unhold_msg_by_BID([BID])                                   # released by the sysop: '$'
        self.assertEqual(self.offer(), '-')

    def test_a_discarded_copy(self):
        self.heard()
        self.db._commit_query_bin("UPDATE pms_in_msg SET flag = 'DL' WHERE BID = %s;", (BID,))
        self.assertEqual(self.offer(), '-')

    def test_a_held_mail_of_the_regular_forward(self):
        self.heard()
        self.db._commit_query_bin("DELETE FROM pms_in_mark;", ())             # no PF_HEARD: mark
        self.assertEqual(self.box.passive_held_copy(BID), 0)
        self.assertEqual(self.offer(), '-')

    def test_only_the_bid_table(self):
        self.box.note_rx_bid(BID)
        self.assertEqual(self.offer(), '-')

    def test_the_passive_forward_takes_no_second_copy(self):
        self.heard()
        fake = pft.FakeBBS()
        fake._db = self.db
        fake.is_bid_in_db = self.box.is_bid_in_db
        air = self.session([PROP.format(bid=BID).replace('FB', 'FA').encode()], b'+',
                           [pft.bin_mail(pft.mail_text(BID.encode(), b'Noch einmal\r'))])
        self.run_air(air, fake)
        self.assertEqual(len(self.rows()), 1)

    def test_no_db(self):
        self.box._db = None
        self.assertEqual(self.box.passive_held_copy(BID), 0)


if __name__ == '__main__':
    unittest.main()
