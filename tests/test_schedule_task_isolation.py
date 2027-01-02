import cli  # noqa: F401  (import order: avoids circular imports)
"""
H3 (DEV-Cleanup, BERICHT_DAUERBETRIEB_THREADS_R38 part 2): one broken scheduler task or auto connection
must not stop the others. Each task and each auto connection is guarded alone, the error goes to the log
with the task's name (throttled), an auto connection whose crone() raises is dropped, the 1-s timer is set
before the run (no error in every tick). Example calls MD<n>XXX.
"""
import time
import unittest
from unittest import mock

from cfg.constant import TASK_TYP_BEACON, TASK_TYP_FWD
from cfg.logger_config import logger
from schedule import popt_sched_tasker as pst


class Sched:
    def __init__(self, due=True):
        self.due = due

    def is_schedule(self):
        return self.due


class Conn:
    def __init__(self, fail=False, alive=True):
        self.fail, self.alive, self.calls = fail, alive, 0

    def crone(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError('crone broken')
        return self.alive


def make_tasker():
    with mock.patch.object(pst.PoPTSchedule_Tasker, '_init_beacon_tasks'), \
            mock.patch.object(pst.PoPTSchedule_Tasker, '_init_aprs_beacon_tasks'):
        return pst.PoPTSchedule_Tasker(port_handler=None)


def beacon(own):
    # R83-1 C18: switched on, as every beacon of the settings (an entry 'off' is not run by the planner)
    return {'task_typ': TASK_TYP_BEACON, 'own_call': own, 'dest_call': 'BEACON', 'port_id': 1, 'is_enabled': True}


class TaskIsolationTest(unittest.TestCase):
    def test_one_task_raises_the_others_run(self):
        tk = make_tasker()
        sent = []

        def start(conf, sched=None):
            if conf['own_call'] == 'MD1XXX':
                raise ValueError('broken beacon')
            sent.append(conf['own_call'])
        tk._scheduled_tasks[TASK_TYP_BEACON] = start
        tk._scheduled_tasks_q = [(Sched(), beacon('MD1XXX')), (Sched(), beacon('MD2XXX'))]
        with self.assertLogs(logger, 'ERROR') as logs:
            tk._scheduler_task()
        self.assertEqual(sent, ['MD2XXX'])
        self.assertTrue(any('MD1XXX' in line and TASK_TYP_BEACON in line for line in logs.output))

    def test_error_log_is_throttled(self):
        tk = make_tasker()
        tk._scheduled_tasks[TASK_TYP_BEACON] = mock.Mock(side_effect=ValueError('x'))
        tk._scheduled_tasks_q = [(Sched(), beacon('MD6XXX'))]
        with self.assertLogs(logger, 'ERROR') as logs:
            for _ in range(5):
                tk._scheduler_task()
        self.assertEqual(len(logs.output), 1)

    def test_auto_connection_raises_scheduler_still_runs(self):
        tk = make_tasker()
        bad, good = Conn(fail=True), Conn()
        tk.auto_connections = {'MD7XXX': bad, 'MD2XXX': good}
        started = []
        tk._scheduled_tasks[TASK_TYP_BEACON] = lambda conf, sched=None: started.append(conf['own_call'])
        tk._scheduled_tasks_q = [(Sched(), beacon('MD3XXX'))]
        tk._task_timer_1sec = 0
        with self.assertLogs(logger, 'ERROR') as logs:
            tk.tasker()
        self.assertEqual(started, ['MD3XXX'])
        self.assertEqual(good.calls, 1)
        self.assertNotIn('MD7XXX', tk.auto_connections)          # dropped, not raised again every tick
        self.assertIn('MD2XXX', tk.auto_connections)
        self.assertTrue(any('MD7XXX' in line for line in logs.output))

    def test_finished_auto_connection_removed(self):
        tk = make_tasker()
        tk.auto_connections = {'MD1XXX': Conn(alive=False)}
        tk._AutoConn_tasker()
        self.assertEqual(tk.auto_connections, {})

    def test_timer_set_before_run(self):
        tk = make_tasker()
        tk._task_timer_1sec = 0
        with mock.patch.object(tk, '_scheduler_task', side_effect=RuntimeError('boom')):
            with self.assertLogs(logger, 'ERROR'):
                tk._1_sec_tasker()
        self.assertGreater(tk._task_timer_1sec, time.time())

    def test_fwd_task_raises_beacon_runs(self):
        tk = make_tasker()
        sent = []
        tk._scheduled_tasks[TASK_TYP_FWD] = mock.Mock(side_effect=KeyError('port'))
        tk._scheduled_tasks[TASK_TYP_BEACON] = lambda conf, sched=None: sent.append(conf['own_call'])
        tk._scheduled_tasks_q = [(Sched(), {'task_typ': TASK_TYP_FWD, 'dest_call': 'MD5XXX'}),
                                 (Sched(), beacon('MD2XXX'))]
        with self.assertLogs(logger, 'ERROR') as logs:
            tk._scheduler_task()
        self.assertEqual(sent, ['MD2XXX'])
        self.assertTrue(any('MD5XXX' in line for line in logs.output))


if __name__ == '__main__':
    unittest.main()
