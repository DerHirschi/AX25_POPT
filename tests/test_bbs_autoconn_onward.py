"""
AutoConnTask and the onward connect of DEV-AX25 (KOORDINATION>BBS-48, AX25-34): a connect script step with a
dest_call announces the expected onward connect before its command goes out, so a node command without 'C'
(a bare alias) still lets the node's 'connected to' line count. Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import MagicMock, patch

from ax25.ax25_l3.fwd_connect import fwd_state
from cfg.constant import TASK_TYP_FWD
from schedule.tasks.AutoConnTask import AutoConnTask


class Conn:
    """ the parts of AX25Conn the task uses, with the real expectation of fwd_connect """
    is_incoming_conn = False

    def __init__(self):
        self.l3_state_id = 5
        self.to_call_str = 'MD5NOD'
        self.sent = []          # (data, expected target at send time)

    def expect_onward_connect(self, target):
        if not self.is_incoming_conn and target:
            fwd_state(self).expect_target(target, 0.0)

    def send_data(self, data):
        exp = fwd_state(self).expect
        self.sent.append((data, exp['target'] if exp else None))


class TestOnward(unittest.TestCase):

    def task(self, script):
        conn = Conn()
        ph = MagicMock()
        ph.connection_manager.new_outgoing_connection.return_value = (conn, 'ok')
        conf = {'task_typ': TASK_TYP_FWD, 'port_id': 1, 'own_call': 'MD1BBS', 'dest_call': 'MD2BBS',
                'via_calls': ['MD5NOD'], 'conn_script': script}
        with patch('schedule.tasks.AutoConnTask.POPT_CFG') as cfg, patch('schedule.tasks.AutoConnTask.ScriptCLI'):
            cfg.get_BBS_FWD_cfg.return_value = {}
            AutoConnTask(ph, conf)
        return conn

    def test_alias_step_announces_its_target(self):
        conn = self.task([{'cmd': 'BOX', 'dest_call': 'MD2BBS', 'wait': 0}])
        self.assertEqual(conn.sent, [(b'BOX\r', 'MD2BBS')])

    def test_step_without_dest_call_announces_nothing(self):
        conn = self.task([{'cmd': 'BOX', 'dest_call': '', 'wait': 5}])
        self.assertEqual(conn.sent, [(b'BOX\r', None)])

    def test_connection_without_the_method(self):
        """ an older connection object (or a fake) without expect_onward_connect: the step still goes out """
        conn = Conn()
        conn.expect_onward_connect = None
        ph = MagicMock()
        ph.connection_manager.new_outgoing_connection.return_value = (conn, 'ok')
        with patch('schedule.tasks.AutoConnTask.POPT_CFG') as cfg, patch('schedule.tasks.AutoConnTask.ScriptCLI'):
            cfg.get_BBS_FWD_cfg.return_value = {}
            AutoConnTask(ph, {'task_typ': TASK_TYP_FWD, 'dest_call': 'MD2BBS', 'via_calls': ['MD5NOD'],
                              'conn_script': [{'cmd': 'BOX', 'dest_call': 'MD2BBS', 'wait': 0}]})
        self.assertEqual(conn.sent, [(b'BOX\r', None)])


if __name__ == '__main__':
    unittest.main()
