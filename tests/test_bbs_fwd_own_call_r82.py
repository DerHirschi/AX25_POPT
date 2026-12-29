"""KOORDINATION>BBS-242/243 (live 2.127.97): a forward over the own node whose connect script ended at the own node
(a step with 'wait' moves on without the partner's 'connected to') went on into the forward start with the own node
call as partner: 'No fwd_cfg found', 'End-Conn > Error', 'Set BBS-TO> ... not in _fwd_BBS_q', '_PMS_fwd_init >
bbsFwd_init' in one millisecond.
c) the script ending at another station than the partner is a failed try like a node failure answer (disconnect,
   connect_fail, error note), no forward start;
b) a forward session to one of our own stations is refused with one line, without the error chain.
Invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_main
from schedule.tasks import AutoConnTask as act
from tests import test_bbs_autoconn_script_fail_r49 as r49


class TestScriptEndsElsewhere(unittest.TestCase):
    setUp = r49.TestScriptStep.setUp       # fresh backoff book, quiet logs, light CLI

    def wait_task(self, conn_call='MD5NOD'):
        conn = r49.Conn()
        conn.to_call_str = conn_call
        conn.bbsFwd_init = MagicMock(return_value=True)
        conn.rx_buf_rawData = b''
        ph = MagicMock()
        ph.connection_manager.new_outgoing_connection.return_value = (conn, 'ok')
        bbs = ph.get_bbs.return_value
        conf = {'task_typ': act.TASK_TYP_FWD, 'port_id': 1, 'own_call': 'MD1BBS', 'dest_call': 'MD2BBS',
                'via_calls': ['MD5NOD'], 'conn_script': [{'cmd': 'BOX', 'dest_call': 'MD2BBS', 'wait': 1}]}
        with patch.object(act, 'POPT_CFG') as cfg:
            cfg.get_BBS_FWD_cfg.return_value = {}
            task = act.AutoConnTask(ph, conf)
        task._conn_script_w_timer = 0           # the step's wait is over
        return task, conn, bbs

    def test_script_ended_at_the_own_node_is_a_failed_try(self):
        task, conn, bbs = self.wait_task('MD5NOD')
        task.crone()
        conn.bbsFwd_init.assert_not_called()
        self.assertEqual(conn.disco, 1)
        bbs.count_opt_statistic.assert_called_once_with('MD2BBS', 'connect_fail')
        self.assertIn('MD5NOD', bbs.note_fwd_error.call_args[0][1])

    def test_script_at_the_partner_starts_the_forward_as_before(self):
        task, conn, bbs = self.wait_task('MD2BBS')
        conn.bbs_connection = MagicMock()       # what bbsFwd_init sets: the session runs
        task.crone()
        self.assertEqual(task.state_id, 2)
        task.crone()
        conn.bbsFwd_init.assert_called_once_with()
        self.assertEqual(conn.disco, 0)
        bbs.count_opt_statistic.assert_not_called()


class _Conn:
    port_id = 0

    def __init__(self, to_call):
        self.to_call_str = to_call


class TestInitTxFwdOwnStation(unittest.TestCase):
    def make(self):
        bbs = bbs_main.BBS.__new__(bbs_main.BBS)
        bbs._fwd_cfg = {'MD2BBS': {}}
        bbs._logTag = 'T: '
        bbs.is_fwd_stopping = lambda _port: False
        bbs.is_fwd_enabled = lambda: True
        bbs._fwd_connections = []
        bbs._update_fwd_alarm = lambda: None
        return bbs

    def own(self, calls=('MD1BBS', 'MD5NOD-7'), node='MD5NOD'):
        return [patch('core.routing.config.get_own_calls', lambda _cfg: list(calls)),
                patch('core.routing.config.resolve_node_call', lambda _cfg, _r: node),
                patch('core.routing.local_link.node_routing_cfg', lambda _cfg: {})]

    def run_init(self, bbs, call):
        ps = self.own()
        for p in ps:
            p.start()
            self.addCleanup(p.stop)
        with patch.object(bbs_main, 'BBSConnection') as conn_cls, patch.object(bbs_main, 'BBS_LOG') as log:
            conn_cls.return_value.e = False
            out = bbs.init_tx_fwd(_Conn(call))
        return out, conn_cls, log

    def test_own_node_refused_with_one_line(self):
        bbs = self.make()
        for call in ('MD5NOD', 'MD5NOD-7', 'MD1BBS-2'):
            with self.subTest(call=call):
                out, conn_cls, log = self.run_init(bbs, call)
                self.assertIsNone(out)
                conn_cls.assert_not_called()
                self.assertEqual(log.error.call_count, 0)
                self.assertEqual(log.warning.call_count, 1)
                self.assertIn('own station', log.warning.call_args[0][0])
        self.assertEqual(bbs._fwd_connections, [])

    def test_partner_as_before(self):
        bbs = self.make()
        out, conn_cls, log = self.run_init(bbs, 'MD2BBS')
        conn_cls.assert_called_once()
        self.assertIs(out, conn_cls.return_value)
        log.warning.assert_not_called()

    def test_configured_partner_wins_over_own(self):
        """ a partner entry with an own call (odd, but configured) is not refused here """
        bbs = self.make()
        bbs._fwd_cfg['MD5NOD'] = {}
        out, conn_cls, _log = self.run_init(bbs, 'MD5NOD')
        conn_cls.assert_called_once()

    def test_own_calls_not_readable_as_before(self):
        bbs = self.make()

        def boom(_cfg):
            raise RuntimeError('x')
        with patch('core.routing.config.get_own_calls', boom), \
                patch.object(bbs_main, 'BBSConnection') as conn_cls, patch.object(bbs_main, 'BBS_LOG'):
            conn_cls.return_value.e = False
            bbs.init_tx_fwd(_Conn('MD5NOD'))
        conn_cls.assert_called_once()


if __name__ == '__main__':
    unittest.main()
