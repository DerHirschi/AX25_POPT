""" J3: clean stop of the BBS forward at port reinit / PoPT exit – no port handler, no GUI, no DB file. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest
from unittest.mock import MagicMock

from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_main import BBS
from bbs.bbs_shutdown import BBSFwdShutdownStep, FWD_STOP_GRACE
from cfg.string_tab import STR_TABLE


class _Ax25:
    def __init__(self, port_id=0, call='MD7BOX'):
        self.port_id = port_id
        self.to_call_str = call
        self.sent = []
        self.disco = 0
        self.bbs_connection = None

    def send_data(self, data=b''):
        self.sent.append(bytes(data))

    def conn_disco(self):
        self.disco += 1


def _bbs_obj():
    bbs = MagicMock()
    bbs.get_fwdCfg.return_value = {'port_id': 0, 'bin_mode': False}
    bbs.get_pms_cfg.return_value = {'bin_mode': False}
    bbs.features_flag = ['F', 'M', 'H']
    bbs.end_fwd_conn.return_value = True
    return bbs


def _conn(state=2, port_id=0, call='MD7BOX'):
    ax = _Ax25(port_id, call)
    bbs = _bbs_obj()
    c = BBSConnection(bbs, ax, tx=True)
    c._handshake = True
    c._feat_flag = ['F', 'M', 'H']
    c._state = state
    ax.sent.clear()
    return c, ax, bbs


class TestConnectionStop(unittest.TestCase):
    def test_our_turn_sends_fq_not_abort(self):
        c, ax, bbs = _conn(state=2)
        c.request_stop()
        c.connection_cron()
        self.assertEqual([b'FQ\r'], ax.sent)
        self.assertEqual(1, ax.disco)
        bbs.end_fwd_conn.assert_called_once_with(c)
        bbs.set_error.assert_not_called()
        self.assertTrue(c.is_closed())

    def test_no_new_proposals_while_stopping(self):
        c, _ax, bbs = _conn(state=2)
        c.request_stop()
        self.assertFalse(c._is_fwd_q())
        bbs.get_bbs_next_fwd_header_fm_next_q.assert_not_called()

    def test_partner_ff_acks_then_fq(self):
        c, ax, bbs = _conn(state=3)
        c._tx_msg_BIDs = ['1_MD1BBS']
        c._tx_fs_list = '+'
        c._get_fwd_id = lambda bid: bid + '-MD7BOX'
        c._rx_buff = b'FF\r'
        c.request_stop()
        c.connection_cron()
        bbs.ack_next_fwd_q.assert_called_once_with('1_MD1BBS-MD7BOX', 'S+')
        self.assertEqual([b'FQ\r'], ax.sent)
        bbs.set_error.assert_not_called()

    def test_partner_proposals_are_still_answered(self):
        """ a block in flight is finished: FS goes out, the session stays open """
        c, ax, bbs = _conn(state=3)
        bbs.check_reject_tab.return_value = ''
        bbs.is_bid_in_db.return_value = '+'
        bbs.insert_incoming_fwd_bid.return_value = True
        c._rx_buff = b'FB P MD7ABC MD8BBS MD8XYZ 61_MD7BOX 100\rF> 52\r'
        c.request_stop()
        c.connection_cron()
        self.assertEqual(1, len(ax.sent))
        self.assertTrue(ax.sent[0].startswith(b'FS '))
        self.assertFalse(c.is_closed())
        self.assertEqual(4, c._state)
        self.assertTrue(c.is_busy_with_msg())

    def test_stop_during_handshake_just_leaves(self):
        c, ax, bbs = _conn(state=20)
        c.request_stop()
        c.connection_cron()
        self.assertEqual([], ax.sent)
        self.assertEqual(1, ax.disco)
        bbs.set_error.assert_not_called()

    def test_force_end_is_quiet_and_once(self):
        c, ax, bbs = _conn(state=4)
        c.force_end()
        c.force_end()
        c.end_conn()
        c.connection_cron()
        self.assertEqual([], ax.sent)
        self.assertEqual(1, ax.disco)
        bbs.end_fwd_conn.assert_called_once_with(c)
        bbs.set_error.assert_not_called()

    def test_without_stop_ff_as_before(self):
        c, ax, _bbs = _conn(state=3)
        c._send_ff_or_quit(11)
        self.assertEqual([b'FF\r'], ax.sent)
        self.assertEqual(11, c._state)
        self.assertFalse(c.is_closed())


class _FakeConn:
    def __init__(self, call, port_id, busy=False):
        self.call, self.port_id, self.busy = call, port_id, busy
        self.stop = 0
        self.forced = 0

    def get_port_id(self):
        return self.port_id

    def get_dest_bbs_call(self):
        return self.call

    def request_stop(self):
        self.stop += 1

    def is_busy_with_msg(self):
        return self.busy

    def force_end(self):
        self.forced += 1


def _bbs(conns=()):
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'test> '
    bbs._fwd_connections = list(conns)
    bbs._fwd_stop = {}
    return bbs


class TestBbsStop(unittest.TestCase):
    def test_stop_port_only(self):
        a, b = _FakeConn('MD1BBS', 0), _FakeConn('MD2BBS', 1)
        bbs = _bbs([a, b])
        self.assertEqual(1, bbs.stop_fwd(0))
        self.assertEqual((1, 0), (a.stop, b.stop))
        self.assertTrue(bbs.is_fwd_stopping(0))
        self.assertFalse(bbs.is_fwd_stopping(1))
        self.assertTrue(bbs.fwd_active(1))

    def test_stop_all_blocks_every_port_for_good(self):
        bbs = _bbs([_FakeConn('MD1BBS', 0)])
        bbs.stop_fwd(None)
        self.assertTrue(bbs.is_fwd_stopping(5))
        self.assertTrue(bbs.is_fwd_stopping(None))

    def test_port_stop_expires(self):
        bbs = _bbs()
        bbs.stop_fwd(0, deadline_s=5)
        self.assertGreater(bbs._fwd_stop[0], time.time() + FWD_STOP_GRACE)
        bbs._fwd_stop[0] = time.time() - 1
        self.assertFalse(bbs.is_fwd_stopping(0))

    def test_stop_one_call_does_not_block_port(self):
        a, b = _FakeConn('MD1BBS', 0), _FakeConn('MD2BBS', 0)
        bbs = _bbs([a, b])
        bbs.stop_fwd(0, call='md2bbs-3')
        self.assertEqual((0, 1), (a.stop, b.stop))
        self.assertFalse(bbs.is_fwd_stopping(0))

    def test_no_new_session_while_stopping(self):
        bbs = _bbs()
        bbs.stop_fwd(0)
        ax = _Ax25(port_id=0)
        self.assertIsNone(bbs.init_tx_fwd(ax))
        self.assertIsNone(bbs.init_fwd_conn(ax))
        self.assertIsNone(bbs.init_rev_fwd_conn(ax))

    def test_pending_texts_and_force(self):
        a, b = _FakeConn('MD1BBS', 0, busy=True), _FakeConn('MD2BBS', 1)
        bbs = _bbs([a, b])
        texts = bbs.fwd_pending_texts(None)
        self.assertEqual(2, len(texts))
        self.assertIn('MD1BBS', texts[0])
        self.assertIn('MD2BBS', texts[1])
        self.assertEqual([texts[1]], bbs.fwd_pending_texts(1))
        bbs.force_end_fwd(0)
        self.assertEqual((1, 0), (a.forced, b.forced))

    def test_step_interface(self):
        a = _FakeConn('MD1BBS', 0)
        bbs = _bbs([a])
        step = BBSFwdShutdownStep(bbs)
        self.assertEqual('bbs_fwd', step.name)
        step.begin(None)
        self.assertEqual(1, a.stop)
        self.assertEqual(1, len(step.pending(None)))
        step.force(None)
        self.assertEqual(1, a.forced)
        bbs._fwd_connections.clear()
        self.assertEqual([], step.pending(None))

    def test_register_only_if_core_offers_it(self):
        bbs = _bbs()
        bbs._port_handler = object()
        self.assertFalse(bbs._register_shutdown_step())
        coord = MagicMock()
        bbs._port_handler = MagicMock()
        bbs._port_handler.get_shutdown_coordinator.return_value = coord
        self.assertTrue(bbs._register_shutdown_step())
        step = coord.register.call_args[0][0]
        self.assertIsInstance(step, BBSFwdShutdownStep)


class TestTexts(unittest.TestCase):
    def test_keys_complete(self):
        for key in ('bbs_fwd_sd_msg', 'bbs_fwd_sd_wait'):
            row = STR_TABLE[key]
            self.assertEqual(11, len(row), key)
            for txt in row:
                self.assertEqual(1, txt.count('{}'), (key, txt))


if __name__ == '__main__':
    unittest.main()
