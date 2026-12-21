"""PRIO 58a: own BIDs from the BID table (bbs/bbs_bid.py, user decision C3).

The DB side (table, transaction) is DEV-DB's and tested there; here a stand-in with the agreed interface
(DB>BBS-8). Invented calls MD<n>xxx.
"""
import re
import unittest
from unittest import mock

from bbs import bbs_bid
from bbs.bbs_bid import OwnBids, make_fmt, bid_width, first_value, range_size, is_new_format
from bbs.bbs_fnc import build_msg_header

CALL = 'MD4BBS'
OLD_RE = re.compile(r'^\d{6}[A-Z0-9]+$')


class FakeBidDB:
    """ Agreed interface (DB>BBS-8); allocate is all or nothing like the real transaction. """
    def __init__(self, known=(), counter=0, fail_after=None):
        self.rows = {b: ('F', None, 'S') for b in known}
        self.counter = counter
        self.backfills = 0
        self.fail_after = fail_after
        self.refs = {}

    def bbs_bid_allocate(self, fmt, first_value=1):
        v = max(self.counter, first_value - 1) + 1
        for _ in range(10000):
            bid = fmt(v)
            if bid.upper() not in self.rows:
                break
            v += 1
        else:
            return None
        if self.fail_after is not None:
            raise RuntimeError('abort in the middle')      # nothing written (transaction rolled back)
        self.rows[bid] = ('O', None, 'S')
        self.counter = v
        return bid

    def bbs_bid_set_ref(self, bid, msg_ref, status='S'):
        self.refs[bid] = msg_ref
        return bid in self.rows

    def bbs_bid_add_foreign(self, bid, msg_ref=None, status='S'):
        if bid.upper() in self.rows:
            return False
        self.rows[bid.upper()] = ('F', msg_ref, status)
        return True

    def bbs_bid_exists(self, bid):
        return str(bid).upper() in self.rows

    def bbs_bid_backfill(self):
        self.backfills += 1
        return 0, 0


class TestFormat(unittest.TestCase):
    def test_first_and_length(self):
        fmt = make_fmt(CALL + '-3')
        self.assertEqual(bid_width(CALL), 6)
        self.assertEqual(fmt(first_value(6)), 'A00000MD4BBS')
        self.assertEqual(fmt(first_value(6) + 35), 'A0000ZMD4BBS')
        self.assertEqual(fmt(first_value(6) + 36), 'A00010MD4BBS')
        self.assertEqual(len(make_fmt('MD4B')(first_value(8))), 12)
        self.assertEqual(make_fmt('MD4B')(first_value(8)), 'A0000000MD4B')

    def test_never_like_an_old_decimal_bid(self):
        """ Coordinator: the first character A-Z separates new from old BIDs """
        fmt = make_fmt(CALL)
        first, size = first_value(6), range_size(6)
        for value in (first, first + 1, first + size // 2, first + size - 1, first + size, first + 7 * size + 3):
            bid = fmt(value)
            self.assertTrue(bid[0].isalpha(), bid)
            self.assertIsNone(OLD_RE.match(bid), bid)
            self.assertEqual(len(bid), 12)
            self.assertTrue(re.fullmatch(r'[A-Z0-9]{12}', bid))
            self.assertTrue(is_new_format(bid, CALL))
        self.assertEqual(fmt(first + size - 1), 'ZZZZZZMD4BBS')
        self.assertEqual(fmt(first + size), 'A00000MD4BBS')          # range used up: starts again (skips known)
        self.assertFalse(is_new_format('000123MD4BBS', CALL))


class TestOwnBids(unittest.TestCase):
    def test_sequence_skip_known_and_backfill_first(self):
        fmt = make_fmt(CALL)
        db = FakeBidDB(known=[fmt(first_value(6) + 1)])
        bids = OwnBids(db, CALL)
        a, b = bids.new_bid(1), bids.new_bid(2)
        self.assertEqual(a, 'A00000MD4BBS')
        self.assertEqual(b, 'A00002MD4BBS')                          # A00001 is known: skipped
        self.assertEqual(db.backfills, 1)
        self.assertEqual(db.refs, {a: 1, b: 2})

    def test_restart_continues_never_twice(self):
        db = FakeBidDB()
        first = [OwnBids(db, CALL).new_bid(i) for i in range(5)]
        again = [OwnBids(db, CALL).new_bid(i) for i in range(5)]     # new process, same DB
        self.assertEqual(len(set(first + again)), 10)

    def test_abort_gives_nothing_and_counts_nothing(self):
        db = FakeBidDB(fail_after=0)
        with mock.patch.object(bbs_bid, 'logger'):
            self.assertEqual(OwnBids(db, CALL).new_bid(1), '')
        self.assertEqual(db.counter, 0)
        db.fail_after = None
        self.assertEqual(OwnBids(db, CALL).new_bid(1), 'A00000MD4BBS')

    def test_without_table_old_form(self):
        bids = OwnBids(mock.Mock(), CALL)        # a stand-in without the class methods: not available
        self.assertFalse(bids.available())
        self.assertEqual(bids.new_bid(7), '')
        self.assertFalse(bids.known('X'))

    def test_foreign_noted_and_known(self):
        db = FakeBidDB()
        bids = OwnBids(db, CALL)
        bids.note_foreign('4CWDBO527004', 12)
        self.assertTrue(bids.known('4cwdbo527004'))
        self.assertFalse(bids.known('OTHER1MD5XX'))


class TestHeader(unittest.TestCase):
    def _msg(self, bid=''):
        return dict(mid=42, bid_mid=bid, subject='T', sender='MD6USR', sender_bbs='MD4BBS.#TST.DEU.EU',
                    receiver='MD7USR', recipient_bbs='MD5BBS.#TST.DEU.EU', path=[], header=b'', msg=b'x')

    def test_new_bid_used_and_mid_stays_in_stamp(self):
        msg = build_msg_header(self._msg(), 'MD4BBS.#TST.DEU.EU', lambda mid: 'A00000MD4BBS')
        self.assertEqual(msg['bid_mid'], 'A00000MD4BBS')
        self.assertIn(b'#:000042 $:A00000MD4BBS', msg['header'])

    def test_existing_bid_unchanged_and_fallback(self):
        called = []
        msg = build_msg_header(self._msg('000041MD4BBS'), 'MD4BBS.#TST.DEU.EU',
                               lambda mid: called.append(mid) or 'A00000MD4BBS')
        self.assertEqual(msg['bid_mid'], '000041MD4BBS')
        self.assertEqual(called, [])
        self.assertEqual(build_msg_header(self._msg(), 'MD4BBS.#TST.DEU.EU', lambda mid: '')['bid_mid'],
                         '000042MD4BBS')
        self.assertEqual(build_msg_header(self._msg(), 'MD4BBS.#TST.DEU.EU')['bid_mid'], '000042MD4BBS')


class TestBBS(unittest.TestCase):
    def _box(self, db):
        from bbs.bbs_main import BBS
        box = object.__new__(BBS)
        box._db = db
        box._pms_cfg = dict(user=CALL)
        return box

    def test_is_bid_in_db_knows_gone_mails(self):
        class DB(FakeBidDB):
            def bbs_check_mid_exists(self, bid):
                return False
        db = DB(known=['GONE01MD5XX'])
        box = self._box(db)
        from bbs.bbs_constant import FWD_RESP_N_OK, FWD_RESP_OK
        self.assertEqual(box.is_bid_in_db('GONE01MD5XX'), FWD_RESP_N_OK)
        self.assertEqual(box.is_bid_in_db('NEW001MD5XX'), FWD_RESP_OK)
        box.note_rx_bid('NEW001MD5XX')
        self.assertEqual(box.is_bid_in_db('NEW001MD5XX'), FWD_RESP_N_OK)
        self.assertEqual(box._new_own_bid(5), 'A00000MD4BBS')


if __name__ == '__main__':
    unittest.main()
