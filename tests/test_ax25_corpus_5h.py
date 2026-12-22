"""
TNN capture, 5.3 h (DEV-Koordination, addendum 22.12., anonymised; AGENTS/testdaten/tnn_frmr_und_md0012_anon.json).
Only minimal excerpts are fixtures here (calls as anonymised there). PoPT in the node's place:
* MD0012 ends its link with DM every few minutes (37 DM, no DISC). PoPT ends without a DISC of its own (AX.25 2.2;
  before: DISC, which the peer answered with one more DM).
* MD004R: after the node sent an I frame twice, the peer acknowledges one frame more than the node sent
  (RR response F, N(R) = V(S)+1). The node sent FRMR Z and the link was reset (3 times). PoPT keeps the link: a
  single N(R) error is a late copy for it (B3, NR_ERROR_IN_ROW over NR_ERROR_HOLD_S).
* MD0012 sends the same I frame 4-5 times within 0.03 s; the node answered each copy with REJ. PoPT sends one REJ
  and takes the data once.
"""
import logging
import unittest

import cli  # noqa: F401  (import order)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from test_ax25_l2_two_station_sim import Sim, SimConn, _data

PEER = 'MD0012'
NODE = 'MD001Q'

# MD0012 -> node, the end of a link (t 6777.87..6777.90): the same I frame five times, then DM
DUP_BURST = [('I', 2, 5, 12)] * 5 + [('DM', None, None, 0)]
NODE_VR_BEFORE = 3                                   # the node's REJ right after: N(R) 3

# node -> MD004R FRMR info fields: (rejected control byte, V(R)/C-R/V(S), W X Y Z)
FRMR_MD004R = ('313008', '717408', '513208')


def _frame(kind, nr=0, ns=0, pf=False, cmd=False, data=b''):
    f = AX25Frame(dict(from_call_str=PEER, to_call_str=NODE, via_calls=[]))
    getattr(f.ctl_byte, kind + 'cByte')()
    f.ctl_byte.pf, f.ctl_byte.cmd = pf, cmd
    if kind in ('RR', 'REJ', 'I'):
        f.ctl_byte.nr = nr
    if kind == 'I':
        f.ctl_byte.ns = ns
        f.pid_byte.text()
        f.payload = bytearray(data)
    f.encode_ax25frame()
    back = AX25Frame()
    back.decode_ax25frame(bytes(f.data_bytes))
    return back


def _established(state=5, sent=2, first_ns=0):
    conn = SimConn(NODE, PEER, incoming=True)
    conn.change_l3_state(5)
    conn.vs = first_ns
    conn.tx_raw += _data(128 * sent)
    for _i in range(sent):
        conn.build_I_fm_raw_buf()
    conn.tx_buf_2send = []
    conn.change_l3_state(state)
    return conn


def _sent(conn):
    return [f.ctl_byte.flag for f in conn.tx_buf_ctl + conn.tx_buf_2send]


class TestDmWhileConnected(unittest.TestCase):
    """ every connected state that takes the DM of DefaultStat: disconnected, no DISC """

    def test_no_disc_in_any_connected_state(self):
        with Sim(with_b=False):
            logging.disable(logging.CRITICAL)
            self.addCleanup(logging.disable, logging.NOTSET)
            for state in range(5, 17):
                for pf in (False, True):
                    for cmd in (False, True):
                        with self.subTest(state=state, pf=pf, cmd=cmd):
                            conn = _established(state)
                            conn.handle_rx(_frame('DM', pf=pf, cmd=cmd))
                            self.assertNotIn('DISC', _sent(conn))
                            self.assertEqual(conn.l3_state_id, 1)      # disconnected (end_connection)

    def test_corpus_burst_then_dm(self):
        """ the end of an MD0012 link as captured: five copies, then DM - one REJ, data once, no DISC """
        with Sim(with_b=False):
            conn = _established(5, sent=0)
            conn.vr = NODE_VR_BEFORE
            sent = []
            for kind, ns, nr, length in DUP_BURST:
                conn.handle_rx(_frame(kind, ns=ns or 0, nr=nr or 0, data=b'x' * length))
                sent += _sent(conn)
                conn.tx_buf_ctl, conn.tx_buf_2send = [], []
            self.assertEqual(sent.count('REJ'), 1)
            self.assertNotIn('DISC', sent)
            self.assertEqual(conn.rx_data, bytearray())        # ns 2 was had before (V(R) 3)
            self.assertEqual(conn.l3_state_id, 1)


class TestDuplicateBurst(unittest.TestCase):
    def test_new_frame_five_times_taken_once(self):
        """ the same burst when the copies carry the next frame: taken once, one REJ for the rest at most """
        with Sim(with_b=False):
            conn = _established(5, sent=0)
            conn.vr = 2
            for _i in range(5):
                conn.handle_rx(_frame('I', ns=2, nr=0, data=b'y' * 12))
            self.assertEqual(conn.rx_data, bytearray(b'y' * 12))
            self.assertEqual(conn.vr, 3)
            self.assertLessEqual(_sent(conn).count('REJ'), 1)


class TestMd004rNrOneAhead(unittest.TestCase):
    def test_fixture_is_rr_final_one_ahead(self):
        """ what the node rejected: RR response with F, N(R) = V(S)+1, Z (invalid N(R)) - in all three """
        for info in FRMR_MD004R:
            with self.subTest(info=info):
                ctl, vrs, flags = bytes.fromhex(info)
                self.assertEqual(ctl & 0x0F, 0x01)                  # RR
                self.assertTrue(ctl & 0x10)                         # P/F
                self.assertTrue(vrs & 0x10)                         # the rejected frame was a response
                self.assertEqual(ctl >> 5, (((vrs >> 1) & 7) + 1) % 8)
                self.assertEqual(flags, 0x08)                       # Z

    def test_link_kept_no_frmr(self):
        """ PoPT in the node's place with the V(S) of each case: link stays, nothing sent, a valid RR acks """
        with Sim(with_b=False):
            logging.disable(logging.CRITICAL)
            self.addCleanup(logging.disable, logging.NOTSET)
            for info in FRMR_MD004R:
                ctl, vrs, _flags = bytes.fromhex(info)
                vs = (vrs >> 1) & 7
                with self.subTest(info=info, vs=vs):
                    conn = _established(5, sent=2, first_ns=(vs - 2) % 8)   # two frames out, V(S) as captured
                    self.assertEqual(conn.vs, vs)
                    unack = list(conn.tx_buf_unACK)
                    conn.handle_rx(_frame('RR', nr=ctl >> 5, pf=True, cmd=False))
                    self.assertEqual(_sent(conn), [])
                    self.assertEqual((conn.l3_state_id, list(conn.tx_buf_unACK)), (5, unack))


if __name__ == '__main__':
    unittest.main()
