"""Bug hunt R48 (DEV-Testwache, H48-BBS-1, KOORDINATION: forward start from the queue).

The forward queue (_exec_fwdQ_task) starts each waiting partner through start_autoFwd, which asks the real
scheduler (PoPTSchedule_Tasker) for the partner's task. On a7bf76955 no task matched (conf without 'via_node'):
every queued partner got 'connect failed'. Here the queue runs once for an L2 partner and a partner over the own
node; both must start, over the right way, and leave the queue. Bare BBS; invented calls MD<n>xxx."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main
from test_proto_hunt48_bbs_sched_conf import TestStartMatchesScheduledTask


class TestQueueStartsTheForward(TestStartMatchesScheduledTask):
    def setUp(self):
        super().setUp()
        b = self.bbs
        b._fwd_ports = {0: dict(block_fwd_tasks=['MD2BBS']), 3: dict(block_fwd_tasks=['MD6BOX'])}
        b._fwd_BBS_q = {'MD2BBS': {}, 'MD6BOX': {}}
        b._fwd_connections = []
        self.errors = []
        for name, value in (('is_fwd_enabled', True), ('outgoing_calls_on', True), ('is_fwd_stopping', False)):
            setattr(b, name, mock.Mock(return_value=value))
        b._port_cfg = mock.Mock(return_value=dict(conn_limit=2))
        b._st = mock.Mock(return_value=mock.Mock(is_blocked=mock.Mock(return_value=False)))
        b.set_bbs_timeout = mock.Mock()
        b.note_fwd_error = lambda call, why: self.errors.append((call, why))
        b.count_opt_statistic = mock.Mock()
        p = mock.patch.object(bbs_main.fwd_window, 'conn_open', return_value=True)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(bbs_main, 'BBS_LOG')
        p.start()
        self.addCleanup(p.stop)

    def test_queue_starts_every_partner_over_its_way(self):
        self.bbs._exec_fwdQ_task()
        self.assertEqual(self.errors, [], 'queue start: connect failed')
        by_call = {c['dest_call'].split('-')[0]: c for c in self.started}
        self.assertEqual(set(by_call), {'MD2BBS', 'MD6BOX'})
        self.assertFalse(by_call['MD2BBS'].get('via_node'))
        self.assertTrue(by_call['MD6BOX'].get('via_node'), 'partner over the own node started the L2 way')
        self.assertEqual([p['block_fwd_tasks'] for p in self.bbs._fwd_ports.values()], [[], []])


if __name__ == '__main__':
    unittest.main()
