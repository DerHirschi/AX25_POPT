"""L5 (decision KOORDINATION R43, way (a)): catch up a date missed while PoPT was down, with the history file.
catchup 'once' (off by default): at most one catchup per entry, only within catchup_max_min, spread (burst_spread_s,
at least 30 s), radio entries through the send brake; a monitor line per run. Simulated outage: the planner
starts at 10:05 with the history of the run before (09:00); the 10:00 date passed while PoPT was down."""
import unittest
from datetime import datetime

from schedule import planner as P
from schedule import plan_view as m
from tests.test_planner_core import Clock, Provider, new_cfg

DOWN_START = datetime(2027, 3, 1, 10, 5, 0).timestamp()      # PoPT starts again at 10:05
HOURLY = dict(minutes={0: True})                              # every hour at :00 (date 10:00 missed)


def at(h, mi, s=1):
    return datetime(2027, 3, 1, h, mi, s).timestamp()


class CatchupTest(unittest.TestCase):
    def start(self, catchup='once', history_file=True, max_min=10, history=(), t=DOWN_START, eids=('b1',),
              spread=0):
        self.clock = Clock(t)
        cfg = dict(catchup=catchup, history_file=history_file, catchup_max_min=max_min, burst_spread_s=spread)
        self.pl = P.Planner(cfg=cfg, clock=self.clock)
        self.pl.load_history(list(history))                    # the tasker loads the history file first
        self.notes = []
        self.pl.on_catchup = lambda title, missed: self.notes.append((title, missed))
        self.prov = Provider(self.clock)
        for eid in eids:
            self.prov.add(eid, plan=new_cfg(**HOURLY))
        self.pl.register(self.prov)

    def run_until(self, t, step=1.5):
        while self.clock.t < t:
            self.clock.t = min(t, self.clock.t + step)
            self.pl.tick()

    def ran(self, trigger=None):
        return [(round(t), e, tr) for t, e, tr in self.prov.calls if trigger is None or tr == trigger]

    def test_ca01_missed_date_caught_up_once(self):
        self.start(history=[dict(ts=at(9, 0), eid='b1', result='ok')])
        self.run_until(DOWN_START + 120)
        self.assertEqual(self.ran(), [(round(DOWN_START + 1.5), 'b1', P.TRIGGER_CATCHUP)])
        rec = self.pl.history(eid='b1')[0]
        self.assertEqual((rec['trigger'], rec['result']), (P.TRIGGER_CATCHUP, P.OK))
        self.assertEqual(self.notes, [('b1', at(10, 0))])
        self.run_until(at(11, 0, 5))                           # the plan keeps its dates: 11:00 as usual
        sched = self.ran(P.REASON_SCHEDULE)
        self.assertEqual(len(sched), 1)
        self.assertLess(abs(sched[0][0] - at(11, 0)), 3)
        self.assertEqual(len(self.ran(P.TRIGGER_CATCHUP)), 1)  # once per entry

    def test_ca02_counter_checks(self):
        """ nothing is caught up: off (default), without the history file, run already in the history, date
        older than catchup_max_min, plan without a minute raster """
        cases = [dict(catchup='none'), dict(history_file=False),
                 dict(history=[dict(ts=at(10, 0), eid='b1', result='ok')]),
                 dict(t=at(10, 20, 0), max_min=10)]
        for kw in cases:
            self.start(**kw)
            self.run_until(self.clock.t + 120)
            self.assertEqual(self.ran(P.TRIGGER_CATCHUP), [], kw)
        self.assertEqual(P.getNew_planner_cfg()['catchup'], 'none')
        self.start()
        self.prov.specs.clear()
        self.prov.add('w1', plan=new_cfg(intervall=60, hours={10: True}))       # hours only: no single date
        self.pl.refresh(self.prov.source)
        self.run_until(self.clock.t + 60)
        self.assertEqual(self.ran(P.TRIGGER_CATCHUP), [])

    def test_ca03_several_spread_and_braked(self):
        self.start(eids=('b1', 'b2', 'b3'))
        self.run_until(DOWN_START + 100)
        times = [t for t, _e, _tr in self.ran(P.TRIGGER_CATCHUP)]
        self.assertEqual(len(times), 3)
        self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), P.CATCHUP_SPREAD_MIN_S - 2)
        self.start(eids=('b1', 'b2'), spread=60)
        self.run_until(DOWN_START + 100)
        times = [t for t, _e, _tr in self.ran(P.TRIGGER_CATCHUP)]
        self.assertGreaterEqual(times[1] - times[0], 58)
        self.start()                                            # the send brake refuses: skipped, no run
        self.pl._remote_brake = P.make_brake(lambda eid, by: (False, 'send_brake: test', 60), self.clock)
        self.run_until(DOWN_START + 30)
        self.assertEqual(self.ran(), [])
        rec = self.pl.history(eid='b1')[0]
        self.assertEqual((rec['trigger'], rec['result'], rec['reason']),
                         (P.TRIGGER_CATCHUP, P.SKIPPED, 'send_brake: test'))
        self.assertEqual(self.notes, [])

    def test_ca04_paused_not_caught_up_later(self):
        self.start()
        with self.assertLogs('PoPT', 'WARNING'):
            self.pl.pause_all('gui')
        self.run_until(DOWN_START + 60)
        self.assertEqual(self.ran(), [])
        self.assertEqual(self.pl.history(eid='b1')[0]['reason'], P.REASON_PAUSED)

    def test_ca05_options_dialog_model(self):
        """ the options: catchup only with the history file; the minutes are bounded """
        cfg = P.getNew_planner_cfg()
        opts = m.options_from_cfg(cfg)
        self.assertEqual((opts['catchup'], opts['catchup_max_min']), (False, 10))
        out = m.cfg_with_options(cfg, dict(opts, catchup=True, history_file=True, catchup_max_min='5000'))
        self.assertEqual((out['catchup'], out['catchup_max_min']), ('once', 1440))
        out = m.cfg_with_options(cfg, dict(opts, catchup=True, history_file=False))
        self.assertEqual(out['catchup'], 'none')                                   # counter-check
        self.assertEqual(m.trigger_text('catchup', lambda k: k), 'pl_tr_catchup')


if __name__ == '__main__':
    unittest.main()
