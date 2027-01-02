"""R83-1 B2 (KOORDINATION>CORE-346): a connect script step whose destination has an SSID ('dest_call': 'MD5BBS-7')
never ended - the task compared the link's base call with the step's call as written, waited t_o_script and
failed. Now: with an SSID the call exactly, without one the base call; the end check of the script the same.
C4 part: a step that runs out logs the text received last (short, printable only). Invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import MagicMock, patch

from cfg.constant import TASK_TYP_FWD
from schedule.tasks import AutoConnTask as act
from tests import test_bbs_autoconn_script_fail_r49 as r49


def make_task(dest='MD5BBS-7', step_dest='MD5BBS-7'):
    conn = r49.Conn()
    ph = MagicMock()
    ph.connection_manager.new_outgoing_connection.return_value = (conn, 'ok')
    ph.get_bbs.return_value.get_fwd_connections.return_value = []
    conf = {'task_typ': TASK_TYP_FWD, 'port_id': 1, 'own_call': 'MD1BBS', 'dest_call': dest,
            'via_calls': ['MD5NOD'], 'conn_script': [{'cmd': 'C ' + step_dest, 'dest_call': step_dest, 'wait': 0}]}
    with patch.object(act, 'POPT_CFG') as cfg:
        cfg.get_BBS_FWD_cfg.return_value = {}
        task = act.AutoConnTask(ph, conf)
    conn.bbsFwd_init = MagicMock(return_value=False)
    return task, conn, ph.get_bbs.return_value


class TestStepDestWithSsid(unittest.TestCase):
    setUp = r49.TestScriptStep.setUp

    def test_step_with_ssid_ends_at_that_ssid(self):
        task, conn, bbs = make_task()
        conn.to_call_str = 'MD5BBS-7'
        task.crone()
        self.assertEqual(task.state_id, 2)
        self.assertEqual(conn.disco, 0)
        bbs.count_opt_statistic.assert_not_called()

    def test_step_with_ssid_not_at_another_ssid(self):
        task, conn, bbs = make_task()
        conn.to_call_str = 'MD5BBS-3'
        task.crone()
        self.assertNotEqual(task.state_id, 2)
        self.assertEqual(conn.disco, 0)

    def test_step_without_ssid_any_ssid_as_before(self):
        task, conn, bbs = make_task(dest='MD5BBS', step_dest='MD5BBS')
        conn.to_call_str = 'MD5BBS-4'
        task.crone()
        self.assertEqual(task.state_id, 2)

    def test_ssid_0_is_no_ssid(self):
        task, conn, bbs = make_task(dest='MD5BBS', step_dest='MD5BBS-0')
        conn.to_call_str = 'MD5BBS'
        task.crone()
        self.assertEqual(task.state_id, 2)

    def test_script_ending_elsewhere_still_fails(self):
        task, conn, bbs = make_task(dest='MD5BBS-7', step_dest='MD5NOD')
        conn.to_call_str = 'MD5NOD'
        task.crone()
        self.assertEqual(conn.disco, 1)
        bbs.count_opt_statistic.assert_called_once_with('MD5BBS', 'connect_fail')


class TestStepTimeoutText(unittest.TestCase):
    setUp = r49.TestScriptStep.setUp

    def test_last_text_in_the_log(self):
        task, conn, bbs = make_task()
        conn.cli.cli_exec(b'Welcome\r\x07[MD5NOD] ' + b'x' * 200 + b' Select> ')
        task._conn_script_to = 0
        task.crone()
        self.assertEqual(conn.disco, 1)
        note = bbs.note_fwd_error.call_args[0][1]
        self.assertIn("last received: '", note)
        self.assertIn('Select>', note)
        self.assertLessEqual(len(note.split("last received: '")[1]), act.SCRIPT_NOTE_MAX + 1)
        self.assertNotIn('\x07', note)

    def test_nothing_received(self):
        task, conn, bbs = make_task()
        task._conn_script_to = 0
        task.crone()
        self.assertIn('nothing received', bbs.note_fwd_error.call_args[0][1])


if __name__ == '__main__':
    unittest.main()
