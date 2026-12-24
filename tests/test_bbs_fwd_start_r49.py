"""KOORDINATION>BBS-83 (R49, live 2.127.65): 'FWD Starten' did nothing. While the AutoConnTask of a partner still runs
(connect script over the own node, up to t_o_dead_conn), the scheduler refuses each new start without a word; the
forward queue logged 'fwd_conn Error' and counted a connect failure each round. Now BBS.fwd_start tells why, and a
running connect is no error. Invented calls (MD<n>xxx)."""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs.bbs_main import BBS
from cfg.string_tab_bbs import STR_TABLE_BBS
from tests import test_bbs_status as ts
from tests.log_assert import assert_no_logs

A = ts.A


def box_with_tasker(running=()):
    box = ts.bare_bbs()
    tasker = SimpleNamespace(auto_connections={k: object() for k in running})
    box._port_handler = SimpleNamespace(get_scheduled_tasker=lambda: tasker)
    box.start_autoFwd = mock.Mock(return_value=object())
    box.set_bbs_timeout = mock.Mock()
    box._check_msg2fwd = mock.Mock()
    box.note_fwd_error = mock.Mock()
    box.count_opt_statistic = mock.Mock()
    return box


class TestFwdStartReason(unittest.TestCase):
    def setUp(self):
        p = mock.patch('bbs.bbs_main.BBS_LOG')
        p.start()
        self.addCleanup(p.stop)

    def test_running_connect_is_told(self):
        box = box_with_tasker(running=[A])
        self.assertEqual(box.fwd_start(A), (False, BBS.FWD_START_RUNNING))
        box.start_autoFwd.assert_not_called()
        self.assertFalse(box.fwd_now(A))

    def test_running_with_ssid_dest(self):
        box = box_with_tasker(running=[A + '-3'])
        box._fwd_cfg[A]['dest_call'] = A + '-3'
        self.assertEqual(box.fwd_start(A), (False, BBS.FWD_START_RUNNING))

    def test_starts_when_nothing_speaks_against(self):
        box = box_with_tasker(running=['MD7OTH'])
        box._fwd_BBS_q[A]['bbs_fwd_timeout'] = time.time() + 999
        self.assertEqual(box.fwd_start(A.lower()), (True, BBS.FWD_START_OK))
        box.start_autoFwd.assert_called_once_with(A, force=True)
        self.assertLessEqual(box._fwd_BBS_q[A]['bbs_fwd_timeout'], time.time())

    def test_other_reasons(self):
        box = box_with_tasker()
        self.assertEqual(box.fwd_start('MD9ZZZ'), (False, BBS.FWD_START_NO_CFG))
        box._fwd_connections.append(ts.FakeConn(A, 1, created=time.time()))
        self.assertEqual(box.fwd_start(A), (False, BBS.FWD_START_CONNECTED))
        box._fwd_connections.clear()
        box.start_autoFwd.return_value = None
        self.assertEqual(box.fwd_start(A), (False, BBS.FWD_START_FAILED))
        box._fwd_cfg[A]['noConnect'] = True
        self.assertEqual(box.fwd_start(A), (False, BBS.FWD_START_NO_CONNECT))
        self.assertEqual(box.fwd_start_all(), {})

    def test_reasons_are_texts_in_all_languages(self):
        for key in (BBS.FWD_START_OK, BBS.FWD_START_NO_CFG, BBS.FWD_START_NO_CONNECT, BBS.FWD_START_CONNECTED,
                    BBS.FWD_START_RUNNING, BBS.FWD_START_FAILED):
            row = STR_TABLE_BBS[key]
            self.assertEqual(len(row), 11)
            self.assertNotIn(row[1], row[2:5], key)          # translated, not the English fallback


class TestQueueNoErrorWhileRunning(unittest.TestCase):
    def test_no_error_and_no_count(self):
        box = box_with_tasker(running=[A])
        with assert_no_logs(self, 'PoPT', 'ERROR'), mock.patch('bbs.bbs_main.BBS_LOG') as log:
            box._exec_fwdQ_task()
        box.start_autoFwd.assert_not_called()
        box.note_fwd_error.assert_not_called()
        box.count_opt_statistic.assert_not_called()
        log.error.assert_not_called()

    def test_queue_starts_after_the_connect_ended(self):
        box = box_with_tasker()
        with mock.patch('bbs.bbs_main.BBS_LOG'):
            box._exec_fwdQ_task()
        box.start_autoFwd.assert_called_once_with(A)

    def test_beacon_blocker_names_the_running_connect(self):
        box = box_with_tasker(running=[A])
        box._fwd_cfg[A]['fwd_on_beacon'] = True
        box.is_fwd_enabled = lambda: True
        box.is_fwd_stopping = lambda port_id: False
        box._is_block_limit = lambda port_id: False
        box.outgoing_calls_on = lambda: True
        box._port_cfg = lambda port_id: {}
        with mock.patch('bbs.bbs_main.fwd_window.conn_open', return_value=True):
            self.assertEqual(box._beacon_fwd_blocker(A), 'connect still running')


class TestCenterSendNow(unittest.TestCase):
    def test_reason_reaches_the_center(self):
        from bbs.bbs_center_write import BbsCenterWrite
        bbs = SimpleNamespace(fwd_start=lambda call: (False, BBS.FWD_START_RUNNING))
        wr = BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1HST'])
        self.assertEqual(wr.send_now(A), (False, BBS.FWD_START_RUNNING))


if __name__ == '__main__':
    unittest.main()
