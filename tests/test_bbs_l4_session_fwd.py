"""
BBS side of the forward over a NET/ROM L4 circuit (NETROM>BBS-3): a real BBSConnection on a
NetRomL4Session with SID, proposal and FS, and the J3 stop (FQ, then circuit disconnect).
Invented calls only (MD2BBS partner, MD1NOD node, MD7ABC/MD8XYZ users).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from bbs.bbs_fwd_connection import BBSConnection
from test_routing_l4_bbs_fwd import _session


def _bbs_obj():
    bbs = mock.MagicMock()
    bbs.get_fwdCfg = lambda call: {'dest_call': call, 'port_id': 0, 'bin_mode': False}
    bbs.get_pms_cfg.return_value = {'bin_mode': False}
    bbs.features_flag = ['F', 'M', 'H']
    bbs.check_reject_tab.return_value = ''
    bbs.is_bid_in_db.return_value = '+'
    bbs.insert_incoming_fwd_bid.return_value = True
    bbs.end_fwd_conn.return_value = True
    return bbs


def _incoming():
    eng, s = _session()
    bbs = _bbs_obj()
    conn = BBSConnection(bbs, s, tx=False)
    s.bbs_connection = conn
    return eng, s, bbs, conn


class TestBbsForwardOverL4(unittest.TestCase):
    def test_sid_and_proposal_get_fs_over_circuit(self):
        eng, s, _bbs, conn = _incoming()
        s.receive_netrom_data(b'[FBB-7.0.15-AB1FHM$]\r')
        s.cron()
        self.assertEqual(3, conn._state)
        s.receive_netrom_data(b'FB P MD7ABC MD1NOD.#TST.DEU.EU MD8XYZ 12_MD2BBS 100\rF> 52\r')
        s.cron()
        self.assertEqual(b'FS +\r', eng.sent[-1])
        self.assertEqual(4, conn._state)
        self.assertIn('12_MD2BBS', conn.get_fwd_header())

    def test_no_b1_with_fbb_so_hold_is_plus(self):
        """ PoPT announces no '1': FBB's 'B1' is not negotiated, FS stays + - = (B5) """
        _eng, s, _bbs, conn = _incoming()
        s.receive_netrom_data(b'[FBB-7.0.15-AB1FHM$]\r')
        s.cron()
        # features are the intersection of both SIDs: no '1' from PoPT -> no B1
        self.assertNotIn('1', conn._feat_flag)
        self.assertFalse(conn._is_b1_mode())

    def test_j3_stop_sends_fq_and_closes_circuit(self):
        eng, s, bbs, conn = _incoming()
        s.receive_netrom_data(b'[FBB-7.0.15-AB1FHM$]\r')
        s.cron()
        conn.request_stop()
        s.receive_netrom_data(b'FF\r')
        s.cron()
        self.assertEqual(b'FQ\r', eng.sent[-1])
        self.assertEqual([s.circuit], eng.disc)
        self.assertIsNone(s.bbs_connection)
        bbs.set_error.assert_not_called()


if __name__ == '__main__':
    unittest.main()
