"""R72 hunt (DEV-BBS), KOORDINATION F7: a mail coming in may grow only as far as the passive forward allows.

The receive buffer of the session had no limit: a partner sending a mail without its end filled memory, every
frame reset the timeout. Now as bbs_passive_fwd: proposal size * 2 + 4096, a text without a size (W0RLI SEND)
250 000. Past it the session ends (the mail stays at the partner), one WARNING without the partner's bytes, a sysop
PN gated per partner and cause (gated_sysop_msg 'rx_big'). Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from unittest import mock

from bbs.bbs_fwd_connection import RX_ABS_MAX, BBSConnection
from bbs.bbs_passive_fwd import MAIL_SLACK, PLAIN_MAX
from cfg.logger_config import BBS_LOG
from log_assert import assert_no_logs

PARTNER = 'MD2BBS'
SECRET = b'GEHEIM-INHALT-DES-PARTNERS '


def conn(size=1000, bin_mode=False):
    from cfg import log_helpers
    log_helpers._THROTTLE.reset()       # the WARNING is throttled per partner and cause: each case its own
    c = BBSConnection.__new__(BBSConnection)
    c._ax25_conn, c._bbs, c._dest_bbs_call = mock.Mock(), mock.Mock(), PARTNER
    c._logTag = 'T '
    c._rx_buff = b''
    c._rx_msg_header = {'12345_MD2BBS': {'message_size': size, 'bin_mode': bin_mode}}
    c.end_conn = mock.Mock()
    return c


def fill(c, total, chunk=256):
    """ frames without a mail end, the state 4 turn after each """
    sent = 0
    while sent < total and not c.end_conn.called:
        c._rx_buff += (SECRET * (chunk // len(SECRET) + 1))[:chunk]
        sent += chunk
        c._get_msg()


class TestLimit(unittest.TestCase):
    def test_same_numbers_as_the_passive_forward(self):
        self.assertEqual((BBSConnection.RX_SLACK, BBSConnection.RX_PLAIN_MAX), (MAIL_SLACK, PLAIN_MAX))
        self.assertEqual(conn(1000)._rx_limit('12345_MD2BBS'), 2000 + MAIL_SLACK)
        self.assertEqual(conn(0)._rx_limit('12345_MD2BBS'), PLAIN_MAX)
        self.assertEqual(conn()._rx_limit(), PLAIN_MAX)

    def test_past_the_limit_the_session_ends_with_warning_and_gated_pn(self):
        for bin_mode in (False, True):
            with self.subTest(bin_mode=bin_mode):
                c = conn(1000, bin_mode)
                with self.assertLogs(BBS_LOG, logging.WARNING) as logs:
                    fill(c, 20_000)
                c.end_conn.assert_called_once_with()
                self.assertEqual(c._rx_buff, b'')
                text = ''.join(logs.output)
                self.assertIn('past 6096 bytes', text)
                self.assertNotIn('GEHEIM', text)                    # no bytes of the partner in the log
                (partner, cause, _topic, msg), _kw = c._bbs.gated_sysop_msg.call_args
                self.assertEqual((partner, cause), (PARTNER, 'rx_big'))
                self.assertIn('12345_MD2BBS', msg)
                self.assertNotIn('GEHEIM', msg)
                c._bbs.set_bbs_statistic.assert_any_call(PARTNER, 'mail_rx_error', 1)

    def test_within_the_limit_nothing_happens(self):
        c = conn(1000)
        with assert_no_logs(self, BBS_LOG, logging.WARNING):
            fill(c, 2000 + MAIL_SLACK - 256)
        c.end_conn.assert_not_called()
        c._bbs.gated_sysop_msg.assert_not_called()

    def test_a_mail_bigger_than_its_proposal_but_in_the_slack_still_comes(self):
        c = conn(1000)
        c._parse_msg_safe = mock.Mock(side_effect=lambda m: c._rx_msg_header.clear())
        c._is_fwd_q = mock.Mock(return_value=False)
        c._send_ff_or_quit = mock.Mock()
        c._rx_buff = b'x' * (2000 + MAIL_SLACK - 10) + b'\x1a\r'
        c._get_msg()
        c._parse_msg_safe.assert_called_once()
        c.end_conn.assert_not_called()

    def test_w0rli_text_without_size(self):
        c = conn(0)                                             # a SEND line: size 0
        c._w_cr_end = False
        c._rx_buff = b'y' * (PLAIN_MAX + 1)
        with self.assertLogs(BBS_LOG, logging.WARNING):
            c._w_rx_msg()
        c.end_conn.assert_called_once_with()


class TestProposedSize(unittest.TestCase):
    """ SECURITY>BBS-82: the proposed size is the partner's word - a fixed bound, and a proposal past it refused """

    def proposal(self, size):
        from bbs.bbs_constant import FWD_RESP_OK
        c = conn()
        c._rx_msg_header = {}
        c._bbs.check_reject_tab.return_value = None
        c._bbs.is_bid_in_db.return_value = FWD_RESP_OK
        c._bbs.insert_incoming_fwd_bid.return_value = True
        msg = {'bid_mid': '12345_MD2BBS', 'message_type': 'P', 'message_size': size, 'sender': 'MD5USR'}
        return c, c._check_rx_proposal(msg, 'T ', 'FA P MD5USR MD2BBS MD6USR 12345_MD2BBS ' + str(size))

    def test_a_huge_proposal_is_refused_before_anything_comes(self):
        from bbs.bbs_constant import FWD_RESP_REJ
        for size in ('999999999', str(RX_ABS_MAX + 1), 'zwei', '-5'):
            with self.subTest(size=size):
                with self.assertLogs(BBS_LOG, logging.WARNING) as logs:
                    c, code = self.proposal(size)
                self.assertEqual(code, FWD_RESP_REJ)
                c._bbs.insert_incoming_fwd_bid.assert_not_called()
                self.assertEqual(c._rx_msg_header, {})
                self.assertIn('past', ''.join(logs.output))

    def test_up_to_the_bound_taken(self):
        from bbs.bbs_constant import FWD_RESP_OK
        for size in (str(RX_ABS_MAX), '1000', '0'):
            with self.subTest(size=size):
                c, code = self.proposal(size)
                self.assertEqual(code, FWD_RESP_OK)
                c._bbs.insert_incoming_fwd_bid.assert_called_once()

    def test_limit_bounded_whatever_the_header_says(self):
        self.assertEqual(conn(999999999)._rx_limit('12345_MD2BBS'), RX_ABS_MAX * 2 + MAIL_SLACK)
        c = conn(999999999)
        fill(c, RX_ABS_MAX * 2 + MAIL_SLACK + 4096, chunk=65536)
        c.end_conn.assert_called_once_with()

    def test_passive_forward_does_not_take_it(self):
        from bbs.bbs_constant import FWD_RESP_OK
        from bbs.bbs_passive_fwd import PassiveForward
        pf = PassiveForward.__new__(PassiveForward)
        pf._bbs = mock.Mock(_pms_cfg={'user': 'MD4BBS'})
        pf._bbs.is_bid_in_db.return_value = FWD_RESP_OK
        pf._bbs.check_reject_tab.return_value = None
        prop = {'bid_mid': '12345_MD2BBS', 'message_type': 'B', 'recipient_bbs': 'WW'}
        self.assertEqual(pf._wanted(dict(prop, message_size='999999999')), (False, False))
        self.assertEqual(pf._wanted(dict(prop, message_size='1000'))[0], True)


class TestTexts(unittest.TestCase):
    def test_pn_texts_and_gate_cause(self):
        from bbs.bbs_main import BBS
        from bbs.bbs_sysop_text import spn
        self.assertIn('rx_big', BBS._GATE_CAUSES)
        self.assertIn('12345_MD2BBS', spn('bbs_spn_rx_big', PARTNER, '12345_MD2BBS', 6096, 1000))
        spn('bbs_spn_t_rx_big').encode('latin-1')


if __name__ == '__main__':
    unittest.main()
