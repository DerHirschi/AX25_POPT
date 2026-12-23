"""R31: the forward timeout line tells 'the L2 link never came up' from 'link up, but no SID' and from a
stall after the SID (before: always 'Dead Connection?'). Invented calls only (MD1BBS, MD2BBS)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from test_bbs_fwd_w0rli_flow import Box, FlowEnv, take

SID_FBB = '[FBB-7.0.10-AB1FHMRX$]'


class TimeoutLine(FlowEnv):
    def run_to_timeout(self, l2_state, *rx):
        fwd, conn = self.master(Box('MD2BBS'))
        conn.l3_state_id = l2_state
        for data in rx:
            self.feed(fwd, data)
        fwd._conn_to_timer -= 3600
        with self.assertLogs('BBS', 'WARNING') as logs:
            fwd.connection_cron()
        self.assertTrue(fwd.is_closed())
        return '\n'.join(logs.output)

    def test_no_l2_link(self):
        line = self.run_to_timeout(2)
        self.assertIn('Connection Timeout for MD2BBS after 5 min: no L2 link (connect not answered)', line)

    def test_link_up_nothing_received(self):
        self.assertIn('link up, but nothing received (no SID)', self.run_to_timeout(5))

    def test_link_up_text_but_no_sid(self):
        line = self.run_to_timeout(5, b'Welcome to the box\r')
        self.assertIn('link up, no SID (19 bytes received', line)

    def test_stall_after_the_sid(self):
        """ We sent FF (nothing to send), the partner never answered. """
        line = self.run_to_timeout(5, f'{SID_FBB}\rMD2BBS BBS>\r'.encode())
        self.assertIn('after the SID, waiting for proposals or FF (state 3', line)

    def sent_one_mail(self, pending):
        box = Box('MD2BBS', {'fwd_mode': 'FBB'}, mails=[('P', 'MD3A', 'MD2BBS', 'MD4ABC', '71_MD1BBS')])
        fwd, conn = self.master(box)
        conn.l3_state_id = 5
        self.feed(fwd, f'{SID_FBB}\rMD2BBS BBS>\r'.encode())
        self.assertIn(b'FB P ', take(conn))
        conn.get_tx_buff_len = pending          # attribute of the AX.25 link, see _link_tx_pending
        self.feed(fwd, b'FS +\r')
        self.assertEqual(fwd._state, 3)
        fwd._conn_to_timer -= 3600
        with self.assertLogs('BBS', 'WARNING') as logs:
            fwd.connection_cron()
        return '\n'.join(logs.output)

    def test_link_breaks_while_sending(self):
        """ TESTBBS>BBS-50 (T3a): before 'waiting for proposals or FF' while our mail was still in the link """
        line = self.sent_one_mail(pending=900)
        self.assertIn('after the SID, sending our 1 mail(s), 900 bytes still in the link (state 3', line)

    def test_sent_waiting_for_the_partner(self):
        line = self.sent_one_mail(pending=0)
        self.assertIn('after the SID, sent our 1 mail(s), waiting for proposals or FF (state 3', line)

    def test_stall_waiting_for_the_prompt(self):
        """ Shown, not fixed (R31 V3): more text behind the prompt in the buffer keeps us in state 1. """
        line = self.run_to_timeout(5, f'{SID_FBB}\rMD2BBS BBS>\r\n'.encode())
        self.assertIn('after the SID, waiting for the prompt (state 1', line)


if __name__ == '__main__':
    unittest.main()
