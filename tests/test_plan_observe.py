import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 69 S3: observe providers (schedule/plan_observe.py). Jobs with their own time logic are shown in the
planner with their next date and results; nothing is run from here (O-xx in DEV-Scheduler/berichte).
"""
import unittest
from datetime import datetime
from unittest import mock

try:
    from test_schedule_golden import BerlinTZ, FakeCfg, Recorder, beacon, new_cfg
except ImportError:
    from tests.test_schedule_golden import BerlinTZ, FakeCfg, Recorder, beacon, new_cfg
from schedule import plan_observe as O
from schedule import planner as P


class FakeSource:
    def __init__(self, items=None):
        self.items = items if items is not None else []
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.items


class FakeJob:
    """ core/db_nightjob.DbNightJob as far as get_status() goes """

    def __init__(self):
        self.status = {'running': False, 'disabled': '', 'last': {}}

    def get_status(self):
        return {'running': self.status['running'], 'disabled': self.status['disabled'],
                'last': {k: dict(v) for k, v in self.status['last'].items()}}


def item(eid='job:autosave', **kw):
    out = dict(eid=eid, title='Autosave', next_due=1000.0, rule_text='alle 60 min', last=[])
    out.update(kw)
    return out


class StatusRuleTest(unittest.TestCase):
    def test_o01_next_due_only_a_real_time(self):
        rule = O.StatusRule('job:x')
        for bad in (None, 0, -5, True, 'x', float('nan')):
            rule.update({'next_due': bad})
            self.assertIsNone(rule.next_due(), bad)
            self.assertEqual(rule.next_kind(), 'impossible')
        rule.update({'next_due': 1234})
        self.assertEqual((rule.next_due(), rule.next_kind()), (1234.0, 'due'))
        self.assertIsNone(rule.poll(5))

    def test_o02_describe(self):
        rule = O.StatusRule('job:x')
        rule.update({'rule_text': 'täglich 03:30', 'note': 'MySQL'})
        self.assertEqual(rule.describe(), 'täglich 03:30 (MySQL)')
        rule.update({'note': 'aus'})
        self.assertEqual(rule.describe(), 'aus')


class CleanItemsTest(unittest.TestCase):
    def test_o03_only_known_prefixes_once(self):
        raw = [item('job:a'), item('mailbeacon:1'), item('beacon:1:MD1XXX>BEACON'), item('rule:7'), item('job:'),
               item('job:a'), 'x', None]
        out = O.clean_items(raw, 'test')
        self.assertEqual([(i['eid'], i['kind']) for i in out], [('job:a', P.KIND_JOB),
                                                               ('mailbeacon:1', P.KIND_MAILBEACON)])
        self.assertEqual(O.clean_items(mock.Mock(), 'test'), [])
        self.assertEqual(O.clean_items(None, 'test'), [])


class ProviderTest(unittest.TestCase):
    def setUp(self):
        self.t = 500.0
        self.planner = P.Planner(clock=lambda: self.t)
        self.src = FakeSource([item()])
        self.prov = O.ObserveProvider('job_core', self.src, poll_s=5)
        self.planner.register(self.prov)
        self.planner.tick(self.t)

    def poll(self, dt=10):
        self.t += dt
        self.planner.tick(self.t)
        self.prov.poll(self.planner, self.t)

    def test_o04_entry_with_next_date_observe_only(self):
        self.poll()
        e = self.planner.entry('job:autosave')
        self.assertEqual((e['mode'], e['kind'], e['next_due'], e['rule_text']),
                         ('observe', P.KIND_JOB, 1000.0, 'alle 60 min'))
        self.assertEqual(self.planner.trigger_now('job:autosave')[1], P.REASON_OBSERVE)
        self.assertEqual(self.planner.history(10), [])          # trigger_now refused, nothing ran

    def test_o05_result_reported_once_in_order(self):
        self.src.items = [item(last=[dict(ts=520.0, result='error', reason='disk'), dict(ts=510.0, result='ok')])]
        self.poll()
        self.poll()
        hist = self.planner.history(10)
        self.assertEqual(sorted((h['ts'], h['result']) for h in hist), [(510.0, 'ok'), (520.0, 'error')])
        self.src.items = [item(last=[dict(ts=530.0, result='bogus')])]
        self.poll()
        self.assertEqual(len(self.planner.history(10)), 3)
        self.assertEqual(self.planner.history(1, eid='job:autosave')[0]['result'], P.ERROR)

    def test_o06_next_date_follows_source_without_refresh(self):
        self.poll()
        gen = self.planner.generation()
        self.src.items = [item(next_due=4600.0)]
        self.poll()
        self.assertEqual(self.planner.entry('job:autosave')['next_due'], 4600.0)
        self.src.items = [item(title='Autosave (Parameter)', next_due=4600.0)]
        self.poll()
        self.assertEqual(self.planner.entry('job:autosave')['title'], 'Autosave (Parameter)')
        self.assertGreater(self.planner.generation(), gen)

    def test_o07_poll_interval(self):
        self.poll(10)
        calls = self.src.calls
        self.poll(1)
        self.poll(1)
        self.assertEqual(self.src.calls, calls)
        self.poll(5)
        self.assertEqual(self.src.calls, calls + 1)

    def test_o08_broken_source_is_logged(self):
        self.poll()
        self.src.items = None
        with mock.patch.object(O, 'clean_items', side_effect=RuntimeError('boom')), \
                mock.patch.object(O, 'log_throttled') as log:
            self.poll()
        log.assert_called_once()
        self.assertIsNotNone(self.planner.entry('job:autosave'))   # the last list stays

    def test_o09_entry_gone(self):
        self.poll()
        self.src.items = []
        self.poll()
        self.assertIsNone(self.planner.entry('job:autosave'))


class NightJobTest(BerlinTZ):
    def test_o10_nightjob_status(self):
        job = FakeJob()
        clock = lambda: self.ts(2026, 12, 22, 10, 0, 0)
        out = O.nightjob_status(job, lambda: {'time': '03:30'}, clock)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]['eid'], out[0]['next_due']), ('job:db_nightjob', self.ts(2026, 12, 23, 3, 30, 0)))
        job.status['disabled'] = 'MySQL (no online backup, plan S7)'
        job.status['last'] = {
            'backup': dict(action='backup', ok=True, level='info', reason='', line='ok', time=datetime(2026, 12, 22, 3, 31)),
            'quick_check': dict(action='quick_check', ok=False, level='warn', reason='busy', line='x',
                                time=datetime(2026, 12, 22, 3, 32)),
            'wx_purge': dict(action='wx_purge', ok=False, level='alarm', reason='', line='DB wx_purge: FAILED',
                             time=datetime(2026, 12, 22, 3, 33))}
        out = O.nightjob_status(job, lambda: {'time': '03:30'}, clock)[0]
        self.assertEqual(out['note'], 'MySQL (no online backup, plan S7)')
        got = sorted((r['ts'], r['result'], r['reason']) for r in out['last'])
        self.assertEqual(got, [(datetime(2026, 12, 22, 3, 31).timestamp(), 'ok', 'backup'),
                               (datetime(2026, 12, 22, 3, 32).timestamp(), 'skipped', 'quick_check: busy'),
                               (datetime(2026, 12, 22, 3, 33).timestamp(), 'error', 'wx_purge: DB wx_purge: FAILED')])

    def test_o11_no_job(self):
        self.assertEqual(O.nightjob_status(None, dict, lambda: 0), [])
        self.assertEqual(O.nightjob_status(mock.Mock(), dict, lambda: 0), [])

    def test_o12_source_status(self):
        self.assertEqual(O.source_status(None), [])
        self.assertEqual(O.source_status(mock.Mock()), [])          # Mock port handler in tests
        obj = mock.Mock()
        obj.plan_status.return_value = (item(),)
        self.assertEqual(O.source_status(obj), [item()])


class TaskerObserveTest(BerlinTZ):
    START = (2026, 12, 22, 10, 0, 0)

    def test_o13_tasker_shows_nightjob_and_source(self):
        cfg = FakeCfg(beacons=[beacon('BEACON', new_cfg(intervall=10))])
        cfg.get_db_maint_cfg = lambda: {'time': '03:30'}
        rec = Recorder(cfg, self.ts(*self.START))
        self.addCleanup(rec.stop)
        job = FakeJob()
        ph = rec.tasker._port_handler
        ph.get_db_nightjob.return_value = job
        ph.get_core_tasker.return_value.plan_status.return_value = [
            item(next_due=self.ts(2026, 12, 22, 11, 0, 0), last=[dict(ts=self.ts(*self.START) + 1, result='ok')])]
        rec.run(30)
        planner = rec.tasker.get_planner()
        self.assertEqual(planner.entry('job:db_nightjob')['next_due'], self.ts(2026, 12, 23, 3, 30, 0))
        self.assertEqual(planner.entry('job:autosave')['next_due'], self.ts(2026, 12, 22, 11, 0, 0))
        self.assertEqual(planner.history(5, eid='job:autosave')[0]['result'], 'ok')
        job.status['last'] = {'backup': dict(action='backup', ok=True, level='info', reason='', line='',
                                             time=datetime.fromtimestamp(rec.clock.t + 5))}
        rec.run(30)
        self.assertEqual(planner.history(5, eid='job:db_nightjob')[0]['reason'], 'backup')
        self.assertIsNotNone(planner.entry(next(e for e in rec.tasker._eids.values() if e.startswith('beacon:'))))

    def test_o14_mock_port_handler_adds_nothing(self):
        rec = Recorder(FakeCfg(beacons=[beacon('BEACON', new_cfg(intervall=10))]), self.ts(*self.START))
        self.addCleanup(rec.stop)
        rec.run(20)
        eids = [e['eid'] for e in rec.tasker.get_planner().upcoming(50, include_disabled=True)]
        self.assertFalse([e for e in eids if e.startswith(('job:', 'mailbeacon:'))], eids)


if __name__ == '__main__':
    unittest.main()
