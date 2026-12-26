"""PRIO 54 (DEV-Plan-Headless): local system bulletin, fixed BID per station and month, never twice.

Real SQLite memory DB (db_fixtures); invented calls MD<n>xxx.
"""
import logging
import threading
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from db_fixtures import make_memory_db

BID = 'PS2611MD1BBS'


def make_bbs():
    box = object.__new__(BBS)
    box._db = make_memory_db(with_data=False)
    box._pms_cfg = dict(user='MD1BBS')
    box._own_bbs_address = 'MD1BBS.#TST.DEU.EU'
    box._sys_pn_lock = threading.Lock()
    box._sys_pn_q = []
    box._sys_bl_q = []
    box._logTag = 'test: '
    return box


def in_rows(db):
    return db._send_query_bin("SELECT BID, typ, to_call, to_bbs, subject FROM pms_in_msg;", ()) or []


def txt(val):
    return val.decode() if isinstance(val, bytes) else val


class TestSystemBulletin(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.box = make_bbs()

    def test_stored_local_as_bulletin_with_the_given_bid(self):
        t = threading.Thread(target=lambda: self.box.queue_system_bulletin('poptst', 'Monatsbericht 2026-11',
                                                                           'Zeile 1\nZeile 2', BID.lower()))
        t.start()
        t.join()
        self.assertEqual(in_rows(self.box._db), [])          # nothing written in the caller's thread
        self.box._sys_pn_task()
        rows = [tuple(txt(v) for v in r) for r in in_rows(self.box._db)]
        self.assertEqual(rows, [(BID, 'B', 'POPTST', '', 'Monatsbericht 2026-11')])
        fwd = self.box._db._send_query_bin("SELECT COUNT(*) FROM pms_fwd_q;", ())
        self.assertEqual(fwd[0][0], 0)                                   # never forwarded

    def test_second_run_and_after_delete_no_double(self):
        self.box.queue_system_bulletin('POPTST', 'Monatsbericht', 'a', BID)
        self.box._sys_pn_task()
        self.box.queue_system_bulletin('POPTST', 'Monatsbericht', 'a', BID)
        self.box._sys_pn_task()
        self.assertEqual(len(in_rows(self.box._db)), 1)
        self.box._db._commit_query_bin("DELETE FROM pms_in_msg;", ())      # sysop deleted it
        self.box.queue_system_bulletin('POPTST', 'Monatsbericht', 'a', BID)
        self.box._sys_pn_task()
        self.assertEqual(in_rows(self.box._db), [])

    def test_invalid_or_full_is_false_never_raises(self):
        for args in (('POP TST', 's', 't', BID), ('POPTSTX', 's', 't', BID), ('POPTST', '', 't', BID),
                     ('POPTST', 's', 't', 'PS2611MD1BBSX'), ('POPTST', 's', 't', 'PS-26'), (None, None, None, None)):
            self.assertFalse(self.box.queue_system_bulletin(*args), args)
        for i in range(BBS.SYS_BL_Q_MAX):
            self.assertTrue(self.box.queue_system_bulletin('POPTST', 's', 't', f'PS{i}'))
        self.assertFalse(self.box.queue_system_bulletin('POPTST', 's', 't', 'PSX'))
        del self.box._sys_pn_lock
        self.assertFalse(self.box.queue_system_bulletin('POPTST', 's', 't', 'PSY'))


    def test_dist_goes_the_forward_way_with_the_fixed_bid(self):
        """ PLAN-HEADLESS>BBS-5: dist set -> topic@dist on the normal bulletin forward, BID unchanged """
        seen = {}

        def fwd(mid, fwd_bbs_call='', bid=''):
            seen.update(mid=mid, bid=bid)
            return True
        self.box.add_local_msg_to_fwd_by_id = fwd
        self.assertTrue(self.box.queue_system_bulletin('POPTST', 'Monatsbericht', 'a', BID, dist='dl'))
        self.box._sys_pn_task()
        self.assertEqual(seen['bid'], BID)
        out = self.box._db.bbs_get_msg_fm_outTab_by_mid(seen['mid'])
        self.assertEqual(txt(out['recipient_bbs']), 'DL')
        self.assertTrue(self.box._bids().known(BID))                    # second run: no double
        self.box.queue_system_bulletin('POPTST', 'Monatsbericht', 'a', BID, dist='DL')
        seen.clear()
        self.box._sys_pn_task()
        self.assertEqual(seen, {})

    def test_dist_without_route_stays_local(self):
        self.box.add_local_msg_to_fwd_by_id = lambda mid, fwd_bbs_call='', bid='': False
        self.box.queue_system_bulletin('POPTST', 'Monatsbericht', 'a', BID, dist='EU')
        self.box._sys_pn_task()
        self.assertEqual([txt(r[0]) for r in in_rows(self.box._db)], [BID])

    def test_dist_invalid(self):
        for dist in ('TOOLONG', 'D L', 'D-L'):
            self.assertFalse(self.box.queue_system_bulletin('POPTST', 's', 't', BID, dist=dist), dist)
        self.assertTrue(self.box.queue_system_bulletin('POPTST', 's', 't', BID, dist='#HH'))

    def test_fwd_path_uses_the_given_bid(self):
        """ add_local_msg_to_fwd_by_id(bid=...) builds the header with that BID instead of a new own one """
        self.box._db = mock.Mock()
        # the row as the real DB gives it (db_main.bbs_get_msg_fm_outTab_by_mid: a dict); a tuple was no real row
        self.box._db.bbs_get_msg_fm_outTab_by_mid.return_value = {'mid': 5, 'bid_mid': None, 'header': None,
                                                                 'subject': 's', 'msg': b't'}
        with mock.patch('bbs.bbs_main.build_msg_header', return_value={}) as hdr:
            self.box.add_local_msg_to_fwd_by_id(5, bid=BID)
        self.assertEqual(hdr.call_args[0][2](5), BID)


if __name__ == '__main__':
    unittest.main()
