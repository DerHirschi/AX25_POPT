import cli  # noqa: F401  (import order: avoids circular imports)
"""
Log audit R39 (DEV-Logs): a planner run that answers ERROR without an exception gets one throttled WARNING
(before it was only in the history); an exception is logged once by the action path, not twice.
Example data: MD<n>XXX calls.
"""
import logging
import unittest
from datetime import datetime

from schedule import planner as P
from schedule.plan_rules import CalendarRule
from schedule.popt_sched import getNew_schedule_config as new_cfg

T0 = datetime(2027, 3, 1, 10, 0, 0).timestamp()


class Clock:
    def __init__(self, t=T0):
        self.t = float(t)

    def __call__(self):
        return self.t


class ResultLogTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.pl = P.Planner(clock=self.clock, is_ticking=lambda: True)
        self.answer = {}

    def _provider(self, eid):
        planner_test = self

        class Prov:
            source = eid            # one provider per entry

            @staticmethod
            def entries():
                return [dict(eid=eid, kind=P.KIND_BEACON, title=f'Beacon MD1XXX>{eid}', target='MD2XXX',
                             port_ids=(1,), rule=CalendarRule(new_cfg(intervall=10), planner_test.clock),
                             action=planner_test._action, gate=lambda spec: (True, ''))]
        return Prov()

    def _action(self, spec, trigger):
        res = self.answer.get(spec['eid'])
        if isinstance(res, Exception):
            raise res
        return res

    def _run(self, eid, seconds=1300):
        self.pl.register(self._provider(eid))
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t += 1.5
            self.pl.tick()

    def test_error_answer_is_logged_once(self):
        eid = 'logaudit:err-answer'
        self.answer[eid] = (P.ERROR, 'store')
        with self.assertLogs('PoPT', logging.WARNING) as cm:
            self._run(eid)
        recs = [r for r in cm.records if 'run failed' in r.getMessage()]
        self.assertEqual(len(recs), 1, cm.output)           # throttled: several failed runs, one line
        self.assertEqual(recs[0].levelno, logging.WARNING)
        self.assertIn('Planner: Beacon MD1XXX>logaudit:err-answer: schedule run failed (store)', recs[0].getMessage())
        self.assertGreater(len(self.pl.history(eid=eid)), 1)

    def test_exception_not_logged_twice(self):
        eid = 'logaudit:err-exc'
        self.answer[eid] = RuntimeError('boom')
        with self.assertLogs('PoPT', logging.WARNING) as cm:
            self._run(eid, seconds=610)
        self.assertFalse([o for o in cm.output if 'run failed' in o], cm.output)
        self.assertTrue([o for o in cm.output if 'action failed' in o], cm.output)

    def test_observe_entry_error_report_stays_quiet(self):
        # SCHEDULER>LOGS-1: observe entries (night job, rules ...) log their errors at the source
        eid = 'logaudit:observe'
        planner_test = self

        class Prov:
            source = eid

            @staticmethod
            def entries():
                return [dict(eid=eid, kind=P.KIND_BEACON, title='Night job', target='', port_ids=(),
                             mode=P.MODE_OBSERVE, rule=CalendarRule(new_cfg(intervall=10), planner_test.clock))]
        self.assertTrue(self.pl.register(Prov()))
        self.pl.tick()                  # the core thread owns the planner: report() runs at once
        seen = []
        handler = logging.Handler(logging.WARNING)
        handler.emit = seen.append
        logger = logging.getLogger('PoPT')
        logger.addHandler(handler)
        try:
            res = self.pl.report(eid, P.ERROR, 'db locked')
        finally:
            logger.removeHandler(handler)
        self.assertEqual(res, (True, ''))
        self.assertEqual([r.getMessage() for r in seen], [])
        self.assertEqual(self.pl.history(eid=eid)[0]['result'], P.ERROR)

    def test_ok_and_skipped_stay_quiet(self):
        for eid, ans in (('logaudit:ok', None), ('logaudit:skip', (P.SKIPPED, 'gate'))):
            self.answer[eid] = ans
        logger = logging.getLogger('PoPT')
        with self.assertRaises(AssertionError):
            with self.assertLogs(logger, logging.WARNING):
                self._run('logaudit:ok')
                self._run('logaudit:skip')


if __name__ == '__main__':
    unittest.main()
