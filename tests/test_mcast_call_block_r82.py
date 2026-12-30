"""
KOORDINATION>SECURITY-229 (idea.txt 'Suspended filter: MCast'): the MCast server checks the call block list of its
port, as the port's own RX path does (AX25Port._block_match, levels 1 ignore / 2 reject, exact entries and
patterns). A blocked call is neither learned as a member (mcast_update_member_ip) nor sent on to the members
(mcast_rx); each hit goes to the security, one log line per call and level (throttled); an unblocked call goes
through unchanged. Counter-check: without the check the blocked member's frame
reaches both other members. Example values: RFC 5737, UDP ports 10093+n, calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from ax25.ax25_ports.ax25Port import AX25Port
from tests.mcast_fake import IP_A, IP_B, IP_C, IP_D, McastEnv, make_frame, mcast_cfg


def members():
    return mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094), 'MD3CCC': (IP_C, 10095)})


class TestMcastCallBlock(McastEnv):
    def setUp(self):
        self.make_server(members())
        self.block = {}
        p = mock.patch.object(POPT_CFG, 'get_block_list_by_id', lambda port_id: dict(self.block))
        p.start()
        self.addCleanup(p.stop)
        self.hits = []
        p = mock.patch.object(AX25Port, '_report_block_hit',
                              lambda port, frame, state, entry: self.hits.append((frame.from_call.call, state)))
        p.start()
        self.addCleanup(p.stop)

    def test_unblocked_member_is_forwarded(self):
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(sorted(self.port.tx_targets()), [(IP_B, 10094), (IP_C, 10095)])
        self.assertEqual(self.hits, [])

    def test_blocked_member_is_not_forwarded_both_levels(self):
        for level in (1, 2):
            with self.subTest(level=level):
                self.port.tx.clear()
                self.hits.clear()
                self.block = {'MD1AAA': level}
                self.rx(make_frame('MD1AAA', IP_A, 10093))
                self.assertEqual(self.port.tx, [])
                self.assertEqual(self.hits, [('MD1AAA', level)])        # one hit, from mcast_rx only

    def test_blocked_call_never_moves_its_address(self):
        self.block = {'MD1AAA': 2}
        self.rx(make_frame('MD1AAA', IP_D, 10096))                      # a new address of the blocked call
        self.assertEqual(tuple(self.srv._mcast_member_add_list.get('MD1AAA')), (IP_A, 10093))

    def test_the_block_hit_is_logged_throttled(self):
        self.block = {'MD1AAA': 2}
        with self.assertLogs('PoPT', level='INFO') as cap:
            for _ in range(20):
                self.rx(make_frame('MD1AAA', IP_A, 10093))
        lines = [m for m in cap.output if 'not forwarded (block list' in m]
        self.assertEqual(len(lines), 1, cap.output)
        self.assertEqual(self.port.tx, [])
        self.assertEqual(len(self.hits), 20)        # the security counts every hit (its own aggregation)

    def test_pattern_from_the_security(self):
        sec = mock.Mock(call_match=mock.Mock(return_value=(1, 'MD1*')))
        with mock.patch('ax25.ax25_ports.ax25Port.get_security', return_value=sec):
            self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(self.port.tx, [])

    def test_a_broken_check_does_not_stop_the_mcast(self):
        with mock.patch.object(AX25Port, '_block_match', side_effect=RuntimeError('x')):
            self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(len(self.port.tx), 2)

    def test_a_failed_report_still_blocks(self):
        self.block = {'MD1AAA': 2}
        with mock.patch.object(AX25Port, '_report_block_hit', side_effect=RuntimeError('report')):
            self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(self.port.tx, [])

    def test_counter_check_without_the_check(self):
        self.block = {'MD1AAA': 2}
        with mock.patch.object(type(self.srv), '_call_blocked', lambda *a, **k: False):
            self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(len(self.port.tx), 2)


if __name__ == '__main__':
    unittest.main()
