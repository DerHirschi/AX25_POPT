"""Hunt R42: skips by the time window, a pause or a suspension go into the history once per row (counted every
time); a 1-min beacon outside its window used to push every real record out of the history."""
import unittest

from schedule import planner as P
from schedule.popt_sched import getNew_schedule_config as new_cfg
from tests.test_planner_core import T0, _Base


class SkipRowTest(_Base):
    def test_sr01_window_skips_once_per_row(self):
        conf = new_cfg(intervall=1)
        conf['window_from'], conf['window_to'] = '10:30', '10:40'      # T0 = 10:00
        self.prov.add('w', plan=conf)
        self.prov.add('a')
        self.pl.register(self.prov)
        self.run_until(T0 + 45 * 60, step=1.5)
        recs = [(r['result'], r['reason']) for r in reversed(self.pl.history(eid='w', limit=500))]
        ok = sum(1 for r in recs if r[0] == P.OK)
        self.assertGreaterEqual(ok, 9)
        self.assertEqual(recs[0], (P.SKIPPED, P.REASON_WINDOW))
        self.assertEqual([r for r in recs if r[0] == P.SKIPPED], [(P.SKIPPED, P.REASON_WINDOW)] * 2)  # before, after
        self.assertGreater(self.pl.entry('w')['skip_count'], 30)            # counted every time
        self.assertTrue(self.pl.history(eid='a'))                            # the other entry is still there

    def test_sr02_pause_once_then_new_row_after_a_run(self):
        self.prov.add('a', plan=new_cfg(intervall=1))
        self.pl.register(self.prov)
        with self.assertLogs('PoPT', 'WARNING'):
            self.pl.pause_all('gui')
        self.run_until(T0 + 5 * 60)
        self.assertEqual(len(self.pl.history(eid='a')), 1)
        with self.assertLogs('PoPT', 'WARNING'):
            self.pl.resume_all('gui')
            self.run_until(T0 + 7 * 60)
            self.pl.pause_all('gui')
        self.run_until(T0 + 10 * 60)
        res = [r['reason'] for r in self.pl.history(eid='a')]
        self.assertEqual(res.count(P.REASON_PAUSED), 2)

    def test_sr03_other_skips_unchanged(self):
        self.prov.add('a', plan=new_cfg(intervall=1))
        self.prov.gate_open['a'] = (False, 'nocall')
        self.pl.set_cfg({'gate_advances': True})
        self.pl.register(self.prov)
        self.run_until(T0 + 5 * 60)
        self.assertGreaterEqual([r['reason'] for r in self.pl.history(eid='a')].count('nocall'), 4)

    def test_sr04_listener_gets_what_the_history_keeps(self):
        """ the history file (listener) must not get the repeats either: they came back after a restart """
        got = []
        self.pl.add_listener(got.append)
        self.prov.add('a', plan=new_cfg(intervall=1))
        self.pl.register(self.prov)
        self.pl.tick()
        self.assertEqual(self.pl.suspend('a'), (True, ''))
        self.run_until(T0 + 5 * 60)
        self.assertEqual([r['reason'] for r in got], [P.REASON_SUSPENDED])
        self.assertGreaterEqual(self.pl.entry('a')['skip_count'], 4)             # counted every time


if __name__ == '__main__':
    unittest.main()
