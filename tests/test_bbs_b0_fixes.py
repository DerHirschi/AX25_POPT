""" B0 bug fixes in bbs/ (F3, F4, O1, F15) – no port handler, no GUI, no DB file. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest

from bbs.bbs_fnc import build_fwd_proposal, parse_path_line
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


class _NoCheck:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


if __name__ == '__main__':
    unittest.main()
