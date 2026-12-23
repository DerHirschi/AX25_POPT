"""
Bug hunt R42 (automation): a 'time' rule runs once per day, also over a restart of PoPT or a change
of the rule inside the 2 minutes of catch-up; rules over midnight. Fakes only, no PoPT start.
"""
import json
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime

from automation.manager import TIME_STATE_FILE, AutomationManager
from automation.rules import Facts, RuleEngine, in_window
from automation.sensors import SensorStore


def time_rule(rid='t', at='08:00', **kw):
    out = {'id': rid, 'trigger': dict({'type': 'time', 'at': at}, **kw),
           'actions': [{'type': 'var', 'name': 'tv', 'on': 'ja'}]}
    return out


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 22, 8, 0, 10)
        self.calls = []

    def engine(self, *rules):
        return RuleEngine(list(rules), facts=Facts(now=lambda: self.now),
                          executors={'var': lambda a, e, r: self.calls.append((r['id'], e))})

    def ons(self):
        return [c for c in self.calls if c[1] == 'on']

    def test_once_per_day(self):
        eng = self.engine(time_rule())
        for sec in (10, 40):
            self.now = self.now.replace(second=sec)
            eng.tick()
        self.assertEqual(self.ons(), [('t', 'on')])
        self.now = datetime(2026, 12, 23, 8, 0, 5)
        eng.tick()
        self.assertEqual(len(self.ons()), 2)

    def test_restart_inside_catch_up_runs_once(self):
        eng = self.engine(time_rule())
        eng.tick()
        saved = json.loads(json.dumps(eng.time_done()))         # as through the file
        self.now = datetime(2026, 12, 22, 8, 1, 30)
        new = self.engine(time_rule())
        new.load_time_done(saved)
        new.tick()
        self.assertEqual(self.ons(), [('t', 'on')])

    def test_restart_without_state_catches_up(self):
        self.now = datetime(2026, 12, 22, 8, 1, 30)            # PoPT was off at 08:00
        self.engine(time_rule()).tick()
        self.assertEqual(self.ons(), [('t', 'on')])

    def test_changed_rule_does_not_run_again(self):
        eng = self.engine(time_rule())
        eng.tick()
        changed = dict(time_rule(), name='Morgens')
        eng.set_rules([changed])
        eng.tick()
        self.assertEqual(self.ons(), [('t', 'on')])

    def test_new_time_same_day_runs(self):
        eng = self.engine(time_rule())
        eng.tick()
        eng.set_rules([time_rule(at='08:01')])
        self.now = datetime(2026, 12, 22, 8, 1, 5)
        eng.tick()
        self.assertEqual(len(self.ons()), 2)

    def test_bad_state_is_left_out(self):
        eng = self.engine(time_rule())
        eng.load_time_done({'t': ['2026-12-22'], 'u': 'x', 3: [1, 2], 'v': ['2026-12-22', True]})
        self.assertEqual(eng.time_done(), {})
        eng.load_time_done(None)
        eng.tick()
        self.assertEqual(self.ons(), [('t', 'on')])

    def test_removed_rules_are_pruned(self):
        eng = self.engine(time_rule(), time_rule('u', at='07:00'))
        eng.load_time_done({'gone': ['2026-12-21', 480]})
        eng.tick()
        self.assertEqual(set(eng.time_done()), {'t', 'u'})

    def test_days_at_midnight(self):
        # 00:00 on Wednesday 23.12. (weekday 2): runs only on the day of the rule
        eng = self.engine(time_rule(at='00:00', days=[2]))
        self.now = datetime(2026, 12, 22, 23, 59, 50)
        eng.tick()
        self.now = datetime(2026, 12, 23, 0, 0, 1)
        eng.tick()
        self.assertEqual(self.ons(), [('t', 'on')])
        self.now = datetime(2026, 12, 24, 0, 0, 1)
        eng.tick()
        self.assertEqual(len(self.ons()), 1)

    def test_window_over_midnight_belongs_to_the_start_day(self):
        # Tuesday 22.12. = weekday 1
        self.assertTrue(in_window(datetime(2026, 12, 22, 23, 0), '22:00', '02:00', [1]))
        self.assertTrue(in_window(datetime(2026, 12, 23, 1, 59), '22:00', '02:00', [1]))
        self.assertFalse(in_window(datetime(2026, 12, 23, 2, 0), '22:00', '02:00', [1]))
        self.assertFalse(in_window(datetime(2026, 12, 22, 1, 0), '22:00', '02:00', [1]))

    def test_window_rule_stays_on_over_midnight(self):
        rule = {'id': 'w', 'trigger': {'type': 'window', 'from': '22:00', 'to': '02:00', 'days': [1]},
                'actions': [{'type': 'var', 'name': 'tv', 'on': 'ja', 'off': 'nein'}]}
        eng = self.engine(rule)
        for when in (datetime(2026, 12, 22, 23, 59, 59), datetime(2026, 12, 23, 0, 0, 0),
                     datetime(2026, 12, 23, 1, 59, 59)):
            self.now = when
            eng.tick()
        self.assertEqual(self.calls, [('w', 'on')])
        self.now = datetime(2026, 12, 23, 2, 0, 0)
        eng.tick()
        self.assertEqual(self.calls, [('w', 'on'), ('w', 'off')])


class TestSummerTime(unittest.TestCase):
    """ decision Koordination 22.12. (a): a time that summer time skips runs at the first valid time after
    the gap (03:00), once that day, like cron """
    DAY = datetime(2027, 3, 28).date()          # last Sunday of March: 02:00 -> 03:00 in central Europe

    def setUp(self):
        self.calls = []

    def engine(self, at):
        eng = RuleEngine([time_rule(at=at)], facts=Facts(now=lambda: self.now),
                         executors={'var': lambda a, e, r: self.calls.append(e)})
        eng.time_exists = lambda day, minute: not (day == self.DAY and 120 <= minute < 180)
        return eng

    def run_at(self, eng, *times):
        for when in times:
            self.now = when
            eng.tick()
        return self.calls.count('on')

    def test_skipped_time_runs_at_three(self):
        eng = self.engine('02:30')
        self.assertEqual(self.run_at(eng, datetime(2027, 3, 28, 1, 59, 50), datetime(2027, 3, 28, 3, 0, 0),
                                     datetime(2027, 3, 28, 3, 0, 30), datetime(2027, 3, 28, 3, 1, 0)), 1)

    def test_catch_up_window_from_three(self):
        eng = self.engine('02:30')               # PoPT started 03:03: more than 2 min late, as on any day
        self.assertEqual(self.run_at(eng, datetime(2027, 3, 28, 3, 3, 0)), 0)

    def test_counter_check_normal_day(self):
        eng = self.engine('02:30')
        self.assertEqual(self.run_at(eng, datetime(2027, 3, 21, 3, 0, 0)), 0)      # 30 min late: skipped
        self.assertEqual(self.run_at(eng, datetime(2027, 3, 22, 2, 30, 5)), 1)

    def test_broken_check_falls_back(self):
        eng = self.engine('02:30')

        def boom(day, minute):
            raise RuntimeError('clock')
        eng.time_exists = boom
        with self.assertLogs(level='ERROR'):
            self.assertEqual(self.run_at(eng, datetime(2027, 3, 28, 3, 0, 0)), 0)

    @unittest.skipUnless(hasattr(time, 'tzset'), 'needs time.tzset (POSIX)')
    def test_real_time_zone(self):
        from automation.rules import local_time_exists
        old = os.environ.get('TZ')
        os.environ['TZ'] = 'Europe/Berlin'
        time.tzset()
        try:
            self.assertFalse(local_time_exists(self.DAY, 150))
            self.assertTrue(local_time_exists(self.DAY, 180))
            self.assertTrue(local_time_exists(self.DAY, 119))
            self.assertTrue(local_time_exists(datetime(2027, 10, 31).date(), 150))     # back to winter time
        finally:
            if old is None:
                os.environ.pop('TZ', None)
            else:
                os.environ['TZ'] = old
            time.tzset()


class TestManagerRestart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='auto_time_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.now = datetime(2026, 12, 22, 8, 0, 10)
        self.store = SensorStore()

    def manager(self):
        man = AutomationManager(get_port_handler=lambda: None, now=lambda: self.now, cfg={},
                                store=self.store, data_dir=self.tmp)
        man.set_user_rules([time_rule()])
        return man

    def runs(self, man):
        self.store.set('tv', 'nein', 'text', 'rules')
        man.tick()
        return self.store.value('tv') == 'ja'

    def test_restart_inside_catch_up(self):
        self.assertTrue(self.runs(self.manager()))
        path = os.path.join(self.tmp, TIME_STATE_FILE)
        with open(path, encoding='utf-8') as f:
            self.assertEqual(json.load(f), {'t': ['2026-12-22', 480]})
        self.now = datetime(2026, 12, 22, 8, 1, 30)
        self.assertFalse(self.runs(self.manager()))             # PoPT started again: not twice
        self.now = datetime(2026, 12, 23, 8, 0, 3)
        self.assertTrue(self.runs(self.manager()))              # next day as usual

    def test_broken_file(self):
        path = os.path.join(self.tmp, TIME_STATE_FILE)
        os.makedirs(os.path.dirname(path))
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{kaputt')
        with self.assertLogs(level='WARNING') as logs:
            self.assertTrue(self.runs(self.manager()))
        self.assertIn('time state not read', '\n'.join(logs.output))
        with open(path, encoding='utf-8') as f:
            self.assertEqual(json.load(f), {'t': ['2026-12-22', 480]})

    def test_not_writable_keeps_running(self):
        blocker = os.path.join(self.tmp, 'automation')
        with open(blocker, 'w', encoding='utf-8') as f:
            f.write('')                                         # a file where the folder should be
        with self.assertLogs(level='WARNING') as logs:
            self.assertTrue(self.runs(self.manager()))
        self.assertIn('time state not written', '\n'.join(logs.output))
        self.assertEqual(os.listdir(self.tmp), ['automation'])  # no temp file left


if __name__ == '__main__':
    unittest.main()
