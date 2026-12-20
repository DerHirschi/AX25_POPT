""" B0 bug fixes in bbs/ (F3, F4, F10, O1, F15, B0.7, B0.12, B5) – no port handler, no GUI, no DB file. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest

import unittest.mock
from unittest.mock import MagicMock

from bbs.bbs_fnc import build_fwd_proposal, parse_path_line, parse_forward_header, fs_answer, parse_fs_line
from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_main import BBS


class _FakeDB:
    def __init__(self):
        self.acked = []

    def bbs_ack_outMsg_by_BID(self, bid, flag):
        self.acked.append((bid, flag))


def _bbs():
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'test> '
    return bbs


class TestAckFwdQ(unittest.TestCase):
    """ F3: the flag of the queue entry must be written, not the value found before. """

    def _ack(self, queues):
        bbs = _bbs()
        bbs._db = _FakeDB()
        bbs._fwd_BBS_q = {call: {'bbs_fwd_q': q} for call, q in queues.items()}
        bbs.ack_fwd_q()
        return dict(bbs._db.acked)

    def test_flag_is_written(self):
        acked = self._ack({'MD1BBS': {'1_MD9BBS': {'flag': 'S-'}, '2_MD9BBS': {'flag': 'R'}}})
        self.assertEqual({'1_MD9BBS': 'S-', '2_MD9BBS': 'R'}, acked)

    def test_delivered_wins_over_other_partners(self):
        acked = self._ack({
            'MD1BBS': {'1_MD9BBS': {'flag': 'S+'}},
            'MD2BBS': {'1_MD9BBS': {'flag': 'S-'}},
        })
        self.assertEqual({'1_MD9BBS': 'S+'}, acked)

    def test_unfinished_entries_are_not_acked(self):
        acked = self._ack({'MD1BBS': {'1_MD9BBS': {'flag': 'F'}, '2_MD9BBS': {'flag': '$'}}})
        self.assertEqual({}, acked)


class TestPnRegioBlock(unittest.TestCase):
    """ F4 / B0.15: a hit in pn_fwd_not_h_out must skip the partner. """

    def _route(self, fwd_cfg):
        bbs = _bbs()
        bbs._pms_cfg = {'pn_auto_path': 0}
        bbs._fwd_cfg = fwd_cfg
        msg = dict(mid=1, path=[], receiver='MD2XYZ',
                   recipient_bbs='MD2BBS.#SAW.SAA.DEU.EU', recipient_bbs_call='MD2BBS')
        return bbs._get_fwd_bbs_pn(msg)

    def test_blocked_regio_is_skipped(self):
        cfg = {'MD1BBS': {'pn_fwd_h_out': ['DEU'], 'pn_fwd_not_h_out': ['SAA']}}
        self.assertEqual('', self._route(cfg))

    def test_blocked_with_hash(self):
        cfg = {'MD1BBS': {'pn_fwd_h_out': ['EU'], 'pn_fwd_not_h_out': ['#SAW']}}
        self.assertEqual('', self._route(cfg))

    def test_next_partner_after_block(self):
        cfg = {
            'MD1BBS': {'pn_fwd_h_out': ['DEU'], 'pn_fwd_not_h_out': ['SAA']},
            'MD3BBS': {'pn_fwd_h_out': ['DEU']},
        }
        self.assertEqual('MD3BBS', self._route(cfg))

    def test_not_blocked(self):
        cfg = {'MD1BBS': {'pn_fwd_h_out': ['DEU'], 'pn_fwd_not_h_out': ['NRW']}}
        self.assertEqual('MD1BBS', self._route(cfg))


class TestGlobalBlBlock(unittest.TestCase):
    """ F10/B0.9: the global bulletin block uses the keys the GUI writes. """

    def _route(self, pms_cfg, topic='TEST', dist='EU'):
        bbs = _bbs()
        bbs._pms_cfg = pms_cfg
        bbs._fwd_cfg = {'MD1BBS': {'bl_dist_out': ['EU'], 'bl_top_out': []}}
        msg = dict(mid=1, subject='x', path=[], receiver=topic, recipient_bbs=dist)
        return bbs._get_fwd_bbs_bl(msg)

    def test_not_blocked(self):
        self.assertEqual(['MD1BBS'], self._route({}))

    def test_block_dist(self):
        self.assertEqual([], self._route({'block_bbs': ['EU']}))

    def test_block_topic(self):
        self.assertEqual([], self._route({'block_call': ['TEST']}))

    def test_no_substring_match(self):
        self.assertEqual(['MD1BBS'], self._route({'block_call': 'TESTS', 'block_bbs': ''}))

    def test_legacy_key(self):
        self.assertEqual([], self._route({'reject_bbs': ['EU']}))


class TestFwdProposal(unittest.TestCase):
    """ O1 / B0.14: proposal carries the full address. """

    def test_full_address(self):
        self.assertEqual('P MD1ABC MD2BBS.#SAW.SAA.DEU.EU MD2XYZ 12_MD1BBS 345',
                         build_fwd_proposal('P', 'MD1ABC', 'MD2BBS.#SAW.SAA.DEU.EU', 'MD2BBS', 'MD2XYZ',
                                            '12_MD1BBS', 345))

    def test_fallback_to_call(self):
        self.assertEqual('P MD1ABC MD2BBS MD2XYZ 12_MD1BBS 345',
                         build_fwd_proposal('P', 'MD1ABC', ' ', 'MD2BBS', 'MD2XYZ', '12_MD1BBS', 345))

    def test_bulletin(self):
        self.assertEqual('B MD1ABC WW TEST 13_MD1BBS 9',
                         build_fwd_proposal('B', 'MD1ABC', 'WW', 'WW', 'TEST', '13_MD1BBS', 9))


class TestPathLineLogLevel(unittest.TestCase):
    """ B0.10: common stamps without BID (FBB 7) are no warnings any more. """

    def test_no_bid_stamp_is_quiet(self):
        line = b'R:230303/1323Z @:MD5BBS.ZL.NLD.EU #:328 [Test] FBB7.01.35 alpha'
        with self.assertNoLogs(level=logging.WARNING) if hasattr(self, 'assertNoLogs') else _NoCheck():
            data = parse_path_line(line)
        self.assertEqual('328_MD5BBS', data.get('bid'))


class TestFsAnswer(unittest.TestCase):
    """ B5/O2: only + - = without B1, hold is received ('+') and held locally. """

    def test_without_b1(self):
        self.assertEqual('++--=-', fs_answer('+H-R=E', b1=False))

    def test_with_b1(self):
        self.assertEqual('+H-R=E', fs_answer('+H-R=E', b1=True))


class TestProposals(unittest.TestCase):
    """ B0.12: proposals are read lossless, a short line gives one '-' and no shift. """

    def test_short_line_is_none(self):
        self.assertIsNone(parse_forward_header('FB P MD7ABC MD8BBS'))

    def test_double_blank(self):
        msg = parse_forward_header('FB B MD7ABC  WW TEST 614_MD9BBS 100')
        self.assertEqual(('WW', 'TEST'), (msg['recipient_bbs'], msg['receiver']))

    def _conn(self):
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = 'MD7BOX'
        c._bbs = MagicMock()
        c._bbs.check_reject_tab.return_value = ''
        c._bbs.is_bid_in_db.return_value = '+'
        c._bbs.insert_incoming_fwd_bid.return_value = True
        return c

    def test_high_byte_bid_kept_and_answers_aligned(self):
        c = self._conn()
        lines = [b'FB P MD7ABC MD8BBS MD8XYZ 61\xd7MD7BOX00W 100',
                 b'FB P MD7ABC',
                 b'FB B MD7ABC WW TEST 614_MD9BBS 100',
                 b'F> 52']
        answers, trigger = c._parse_header(lines)
        self.assertEqual('+R+', answers)
        self.assertEqual('+-+', fs_answer(answers, b1=False))
        self.assertIn('61\xd7MD7BOX00W', c._rx_msg_header)
        self.assertIn('614_MD9BBS', c._rx_msg_header)
        self.assertTrue(trigger)


class TestFsOffset(unittest.TestCase):
    """ B0.7/F5: '!offset' is one answer, an offset > 0 ends the session without sending. """

    def test_tokens(self):
        self.assertEqual([('+', 0), ('!', 1234), ('-', 0), ('!', 0), ('=', 0)], parse_fs_line('FS +!1234-A='))

    def _conn(self, fs):
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = 'MD7BOX'
        c._bbs = MagicMock()
        c._db = MagicMock()
        c._rx_buff = fs + b'\r'
        c._tx_msg_BIDs = ['1_MD1BBS', '2_MD1BBS', '3_MD1BBS']
        c._tx_msg_header = b'x'
        c._send_next_time = []
        c._get_fwd_id = lambda bid: bid + '-MD7BOX'
        c._tx_out_msg_by_bid = MagicMock()
        c.end_conn = MagicMock()
        c._state = 5
        return c

    def test_offset_sends_nothing(self):
        c = self._conn(b'FS +!1234-')
        c._wait_f_accept_msg()
        c._tx_out_msg_by_bid.assert_not_called()
        self.assertEqual(3, c._bbs.ack_next_fwd_q.call_count)
        self.assertEqual(21, c._state)
        c.end_conn.assert_called_once()

    def test_offset_zero_is_accept(self):
        c = self._conn(b'FS !0-+')
        c._wait_f_accept_msg()
        self.assertEqual([unittest.mock.call('1_MD1BBS'), unittest.mock.call('3_MD1BBS')],
                         c._tx_out_msg_by_bid.call_args_list)
        self.assertEqual(3, c._state)

    def test_missing_answers_are_retried_later(self):
        # review BBS-23: fewer FS answers than proposals, the rest is handled like '='
        c = self._conn(b'FS +')
        c._wait_f_accept_msg()
        c._tx_out_msg_by_bid.assert_called_once_with('1_MD1BBS')
        self.assertEqual(['2_MD1BBS-MD7BOX', '3_MD1BBS-MD7BOX'], c._send_next_time)
        self.assertEqual([unittest.mock.call('2_MD1BBS-MD7BOX', 'SW'), unittest.mock.call('3_MD1BBS-MD7BOX', 'SW')],
                         c._bbs.ack_next_fwd_q.call_args_list)
        self.assertEqual(3, c._state)


class TestCloseOnce(unittest.TestCase):
    """ review BBS-23: force_end() (other thread) and end_conn() (port loop) clean up only once """

    def _conn(self):
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = 'MD7BOX'
        c._closed = False
        c._state = 3
        c._bbs = MagicMock()
        c._cleanup_and_disco = MagicMock()
        c._connection_tx = MagicMock()
        return c

    def test_threads_race(self):
        import threading
        for _ in range(50):
            c = self._conn()
            start = threading.Barrier(3)

            def run(fnc):
                start.wait()
                fnc()
            ts = [threading.Thread(target=run, args=(f,)) for f in (c.force_end, c.end_conn, c.force_end)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            self.assertEqual(1, c._cleanup_and_disco.call_count)

    def test_end_conn_after_force_end_sends_nothing(self):
        c = self._conn()
        c.force_end()
        c.end_conn()
        c._connection_tx.assert_not_called()
        c._bbs.set_error.assert_not_called()
        self.assertEqual(1, c._cleanup_and_disco.call_count)


class _NoCheck:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


if __name__ == '__main__':
    unittest.main()
