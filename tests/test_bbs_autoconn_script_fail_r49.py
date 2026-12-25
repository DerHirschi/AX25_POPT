"""KOORDINATION>BBS-84 (R49, live): the connect script over the own node hung. The node answered '*** Failed to
connect to <partner> > Port 1' after 10 min, the box waited its t_o_dead_conn minutes (28 min) and blocked every
manual start meanwhile. Now a node failure answer ends the step at once (disconnect, connect_fail, error note), and
a step waits t_o_script (default 5 min) instead of t_o_dead_conn. Invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import MagicMock, patch

from ax25.ax25_l3.fwd_connect import fwd_state
from bbs import bbs_cfg_check as chk
from cfg.constant import TASK_TYP_FWD
from schedule.tasks import AutoConnTask as act
from tests import test_bbs_fwd_via_node as vn
from tests.log_assert import assert_no_logs

FAILS = (b'*** Failed to connect to MD2BBS > Port 1', b'*** Failed to connect to MD2BBS - (Otto) > Port 0',
         b'*** Link Busy: MD2BBS', b'*** Busy from MD2BBS', b'NOD:MD5NOD} Failure with MD2BBS',
         b'Link failure with MD2BBS', b'*** DISCONNECTED', b'NOD:MD5NOD} Disconnected fm MD2BBS',
         b'No route to MD2BBS')
NOT_FAILS = (b'*** Link Setup to MD2BBS > Port 1', b'*** connected to MD2BBS', b'MD2BBS>MD1BBS: failed to connect',
             b'fm MD7XY to MD2BBS ctl I00 *** Busy from', b'LOOP DETECTED', b'Welcome to the node', b'')


class Conn:
    is_incoming_conn = False

    def __init__(self):
        self.l3_state_id = 5
        self.to_call_str = 'MD5NOD'
        self.sent = []
        self.disco = 0
        self.bbs_connection = None
        self.get_tx_buff_len = 0
        self.is_tx_buff_empty = True
        self.cli = None

    def expect_onward_connect(self, target):
        fwd_state(self).expect_target(target, 0.0)

    def send_data(self, data):
        self.sent.append(data)

    def conn_disco(self):
        self.disco += 1


def make_task(fwd_cfg=None):
    conn = Conn()
    ph = MagicMock()
    ph.connection_manager.new_outgoing_connection.return_value = (conn, 'ok')
    ph.get_bbs.return_value.get_fwd_connections.return_value = []
    conf = {'task_typ': TASK_TYP_FWD, 'port_id': 1, 'own_call': 'MD1BBS', 'dest_call': 'MD2BBS',
            'via_calls': ['MD5NOD'], 'conn_script': [{'cmd': 'C MD2BBS', 'dest_call': 'MD2BBS', 'wait': 0}]}
    with patch.object(act, 'POPT_CFG') as cfg:
        cfg.get_BBS_FWD_cfg.return_value = dict(fwd_cfg or {})
        task = act.AutoConnTask(ph, conf)
    return task, conn, ph.get_bbs.return_value


class TestFailLines(unittest.TestCase):
    def test_failure_answers(self):
        for line in FAILS:
            self.assertTrue(act.is_script_fail(line), line)

    def test_no_failure(self):
        for line in NOT_FAILS:
            self.assertFalse(act.is_script_fail(line), line)


def _light_init(cli_self, connection):
    """ the real DefaultCLI needs a whole AX25Conn; the task only needs init() and cli_exec() """
    cli_self._connection = connection
    cli_self.init()


class TestScriptStep(unittest.TestCase):
    def setUp(self):
        from bbs import bbs_fwd_backoff as bo
        p = patch.object(bo, 'BACKOFF', bo.FwdBackoff())     # R63 b: a fresh book, no failures of other tests
        p.start()
        self.addCleanup(p.stop)
        for name in ('BBS_LOG', 'logger'):
            p = patch.object(act, name)
            p.start()
            self.addCleanup(p.stop)
        for target, new in ((act.NoneCLI, '__init__'), (act.NoneCLI, 'cli_exec')):
            p = patch.object(target, new, _light_init if new == '__init__' else (lambda cli_self, inp=b'': None))
            p.start()
            self.addCleanup(p.stop)

    def test_node_failure_ends_the_step_at_once(self):
        task, conn, bbs = make_task({'t_o_dead_conn': 30})
        self.assertEqual(conn.sent, [b'C MD2BBS\r'])
        self.assertIsInstance(conn.cli, act.ScriptCLI)
        conn.cli.cli_exec(b'*** Link Setup to MD2BBS > Port 1\r')
        self.assertTrue(task.crone())
        self.assertEqual(conn.disco, 0)
        conn.cli.cli_exec(b'*** Failed to connect to MD2BBS > Po')
        conn.cli.cli_exec(b'rt 1\r')
        task.crone()
        self.assertEqual(conn.disco, 1)
        bbs.count_opt_statistic.assert_called_once_with('MD2BBS', 'connect_fail')
        self.assertIn('Failed to connect', bbs.note_fwd_error.call_args[0][1])
        conn.l3_state_id = 0
        self.assertFalse(task.crone())          # the scheduler drops the task: a new start is free

    def test_success_still_moves_on(self):
        task, conn, bbs = make_task()
        conn.cli.cli_exec(b'*** connected to MD2BBS\r')
        conn.to_call_str = 'MD2BBS'
        conn.bbsFwd_init = MagicMock(return_value=False)
        task.crone()
        self.assertEqual(task.state_id, 2)
        self.assertFalse(conn.cli.watch)
        bbs.count_opt_statistic.assert_not_called()

    def test_lines_before_the_step_do_not_count(self):
        task, conn, bbs = make_task()
        conn.cli.stop_watch()
        conn.cli.cli_exec(b'*** Busy from MD9OLD\r')
        conn.cli.start_watch()
        task.crone()
        self.assertEqual(conn.disco, 0)

    def test_step_timeout_is_t_o_script(self):
        task, conn, bbs = make_task({'t_o_dead_conn': 30})
        self.assertEqual(task._conn_script_to_param, chk.SCRIPT_STEP_DEFAULT * 60)
        task._conn_script_to = 0
        task.crone()
        self.assertEqual(conn.disco, 1)
        bbs.count_opt_statistic.assert_called_once_with('MD2BBS', 'connect_fail')
        task2, _c, _b = make_task({'t_o_script': 2, 't_o_dead_conn': 30})
        self.assertEqual(task2._conn_script_to_param, 120)


class TestViaNodePort(unittest.TestCase):
    """ KOORDINATION>BBS-84 a): the node gets the partner's port, it no longer picks it by MH/route """
    def test_script_with_port(self):
        self.assertEqual(act.via_node_script('md2bbs', 0),
                         [{'cmd': 'C MD2BBS 0', 'dest_call': 'MD2BBS', 'wait': 0, 'expect': 'MD2BBS'}])
        self.assertEqual(act.via_node_script('MD2BBS-3', 1, ['md5nod'])[0]['cmd'], 'C MD2BBS-3 MD5NOD 1')

    def test_without_port_as_before(self):
        for port in (-1, None, 'x'):
            self.assertEqual(act.via_node_script('MD2BBS', port, ['MD5NOD'])[0]['cmd'], 'C MD2BBS', port)
        self.assertEqual(act.via_node_script('', 0), [])

    def test_expectation_with_the_port(self):
        """ fwd_connect.command_target does not read a trailing port ('C MD2BBS 0' -> None, DEV-AX25); the script
            step announces its exact destination (SSID) itself before the command goes out """
        seen = []
        conn = Conn()
        conn.send_data = lambda data: seen.append((data, (fwd_state(conn).expect or {}).get('target')))
        ph = MagicMock()
        ph.connection_manager.new_outgoing_connection.return_value = (conn, 'ok')
        conf = {'task_typ': TASK_TYP_FWD, 'port_id': 0, 'own_call': 'MD1BBS', 'dest_call': 'MD2BBS',
                'via_calls': ['MD5NOD'], 'conn_script': act.via_node_script('MD2BBS-8', 0)}
        with patch.object(act, 'POPT_CFG') as cfg, patch.object(act, 'ScriptCLI'):
            cfg.get_BBS_FWD_cfg.return_value = {}
            act.AutoConnTask(ph, conf)
        self.assertEqual(seen, [(b'C MD2BBS-8 0\r', 'MD2BBS-8')])     # the exact call, not the base call


class TestNodePortSwitch(vn.Base):
    """ KOORDINATION>BBS-84: the partner's port goes to the own node only with fwd_node_port (default off, also for
        old entries): off, the node routes itself and may take NET/ROM L4 """
    def setUp(self):
        vn.Base.setUp(self)
        self.ph = MagicMock()
        self.ph.get_routing_engine = lambda: self.eng
        self.popt.get_bbs = lambda: MagicMock()

    def task(self, **kw):
        conf = dict(task_typ=TASK_TYP_FWD, own_call=vn.BOX, dest_call=vn.PARTNER, port_id=3, via_calls=[],
                    axip_add=('', 0), conn_script=[], via_node=True)
        conf.update(kw)
        return act.AutoConnTask(self.ph, conf)

    def test_off_the_node_routes(self):
        for kw in ({}, {'node_port': False}):
            task = self.task(**kw)
            self.run_core()
            self.assertEqual(task._connection._wire.cli.inp, b'C MD6BOX\r', kw)

    def test_on_with_ssid_moves_the_uplink(self):
        task = self.task(dest_call='MD6BOX-8', node_port=True)
        uplink = task._connection
        self.run_core()
        self.assertEqual(uplink._wire.cli.inp, b'C MD6BOX-8 3\r')
        self.link_partner(uplink, 'MD6BOX-8')
        self.answer(uplink, b'*** connected to MD6BOX-8\r')
        self.assertEqual(uplink.to_call_str, 'MD6BOX-8')      # the exact call counts (step key 'expect')

    def test_bbs_conf(self):
        from bbs.bbs_main import BBS
        from cfg.default_config import getNew_BBS_FWD_cfg
        b = object.__new__(BBS)
        b._pms_cfg = {'user': vn.BOX}
        old = dict(dest_call=vn.PARTNER, port_id=3, fwd_via_node=True)          # entry before R49
        self.assertIs(b._autoconn_cfg(old)['node_port'], False)
        self.assertIs(b._autoconn_cfg(dict(getNew_BBS_FWD_cfg(), **old))['node_port'], False)
        self.assertIs(b._autoconn_cfg(dict(old, fwd_node_port=True))['node_port'], True)

    def test_field_and_texts(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        from cfg.string_tab_bbs import STR_TABLE_BBS
        self.assertIn('fwd_node_port', pm.BOOL_FIELDS)
        for key in ('bbs_fwd_node_port', 'bbs_tip_fwd_node_port', 'bbs_lbl_t_o_script', 'bbs_tip_t_o_script'):
            row = STR_TABLE_BBS[key]
            self.assertEqual(len(row), 11, key)
            self.assertNotIn(row[1], row[2:], key)          # translated, not the English fallback


class TestCfg(unittest.TestCase):
    def test_minutes(self):
        self.assertEqual([chk.script_step_minutes(v) for v in (None, 'x', 0, -3, 1, 7, 61, 999)],
                         [5, 5, 5, 5, 1, 7, 60, 60])

    def test_check_partner_range(self):
        base = dict(dest_call='MD2BBS', port_id=0, axip_add=('', 0), via_calls=['MD5NOD'])
        with assert_no_logs(self, 'PoPT'):
            self.assertEqual(chk.check_partner('MD2BBS', dict(base, t_o_script=5), {0: 'KISS'})[0], [])
            errs = chk.check_partner('MD2BBS', dict(base, t_o_script=0), {0: 'KISS'})[0]
        self.assertEqual([e[0] for e in errs], ['t_o_script'])

    def test_partner_form(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        self.assertIn('t_o_script', pm.TEXT_FIELDS)


if __name__ == '__main__':
    unittest.main()
