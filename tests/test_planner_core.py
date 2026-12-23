import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 69 S1: planner core (schedule/planner.py), no callers yet. Matrix DEV-Scheduler/berichte/
TESTMATRIX_S0_S2.md P-01..P-38 (without the history file, S1b), F-18. Example data: MD<n>XXX calls.
"""
import os
import re
import threading
import time
import unittest
from datetime import datetime

from schedule import planner as P
from schedule.plan_rules import CalendarRule, DailyRule, WindowRule
from schedule.popt_sched import getNew_schedule_config as new_cfg

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
T0 = datetime(2027, 3, 1, 10, 0, 0).timestamp()


class Clock:
    def __init__(self, t=T0):
        self.t = float(t)

    def __call__(self):
        return self.t


class Provider:
    """ fake provider: entries with a CalendarRule on the planner's clock; counts actions """

    def __init__(self, clock, source='beacon', specs=None):
        self.source = source
        self.clock = clock
        self.calls = []
        self.gate_open = {}
        self.result = {}
        self.specs = specs if specs is not None else []

    def add(self, eid, kind=P.KIND_BEACON, plan=None, **kw):
        spec = dict(eid=eid, kind=kind, title=eid, target='BEACON', port_ids=(1,),
                    rule=CalendarRule(plan or new_cfg(intervall=10), self.clock),
                    action=self.action, gate=self.gate)
        spec.update(kw)
        self.specs.append(spec)
        return spec

    def entries(self):
        return list(self.specs)

    def action(self, spec, trigger):
        self.calls.append((self.clock.t, spec['eid'], trigger))
        res = self.result.get(spec['eid'])
        if isinstance(res, Exception):
            raise res
        return res

    def gate(self, spec):
        return self.gate_open.get(spec['eid'], (True, ''))


class _Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.ticking = True
        self.pl = P.Planner(clock=self.clock, is_ticking=lambda: self.ticking)
        self.prov = Provider(self.clock)

    def run_until(self, t, step=1.5):
        while self.clock.t < t:
            self.clock.t = min(t, self.clock.t + step)
            self.pl.tick()


class CfgTest(unittest.TestCase):
    def test_p06_limits(self):
        with self.assertLogs('PoPT', 'WARNING'):
            cfg = P.normalize_planner_cfg({'history_max': 49, 'burst_spread_s': 999, 'gui_refresh_s': 'x'})
        self.assertEqual((cfg['history_max'], cfg['burst_spread_s'], cfg['gui_refresh_s']), (50, 300, 1))
        self.assertNotIn('max_search_years', cfg)                       # R43: removed (no reader)
        self.assertEqual(P.normalize_planner_cfg({'history_max': 5001})['history_max'], 5000)
        self.assertEqual(P.normalize_planner_cfg(None), P.getNew_planner_cfg())
        self.assertFalse(P.getNew_planner_cfg()['gate_advances'])
        self.assertFalse(P.getNew_planner_cfg()['cmd_enabled'])
        self.assertFalse(P.getNew_planner_cfg()['history_file'])

    def test_is_remote(self):
        self.assertTrue(P.is_remote('prp:MD1XXX'))
        self.assertTrue(P.is_remote('mqtt:x'))
        self.assertTrue(P.is_remote('rule:7', 'cli:MD1XXX'))
        self.assertTrue(P.is_remote('rule:7', 'somewhere'))              # unknown origin: fail closed
        self.assertFalse(P.is_remote('rule:7', 'local'))
        self.assertFalse(P.is_remote('gui'))


class TickErrorTest(_Base):
    def test_lasting_tick_error_logged_once(self):
        """ CLEANUP>R39: an entry that fails in every tick (1.5 s) logs once, not a traceback per tick """
        from unittest.mock import patch
        self.prov.add('broken:r39')
        self.pl.register(self.prov)
        with patch.object(self.pl, '_tick_run', side_effect=RuntimeError('lasting')), \
                self.assertLogs('PoPT', 'ERROR') as logs:
            self.run_until(T0 + 30)
        self.assertEqual(len([o for o in logs.output if 'tick broken:r39' in o]), 1)


class RegisterTest(_Base):
    def test_p34_kinds(self):
        self.prov.add('a')
        self.prov.add('p', kind='PIPE')
        self.prov.add('r', kind='RUN')
        self.prov.add('c', kind=P.KIND_CMD)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(self.pl.register(self.prov))
        self.assertEqual([r['eid'] for r in self.pl.upcoming()], ['a'])

    def test_cmd_only_when_enabled(self):
        self.pl.set_cfg({'cmd_enabled': True})
        self.prov.add('cmd:1', kind=P.KIND_CMD)
        self.pl.register(self.prov)
        self.assertEqual([r['eid'] for r in self.pl.upcoming()], ['cmd:1'])

    def test_p28_same_source_twice(self):
        self.pl.register(self.prov)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(self.pl.register(Provider(self.clock)))

    def test_duplicate_eid(self):
        self.prov.add('a')
        self.prov.add('a')
        with self.assertLogs('PoPT', 'ERROR'):
            self.pl.register(self.prov)
        self.assertEqual(len(self.pl.upcoming()), 1)

    def test_p26_refresh_keeps_timing_of_unchanged(self):
        self.prov.add('a')
        self.prov.add('b')
        self.pl.register(self.prov)
        self.pl.tick()
        self.run_until(T0 + 400)
        due = {r['eid']: r['next_due'] for r in self.pl.upcoming()}
        # a new rule object with the same plan for 'a', another plan for 'b'
        self.prov.specs = []
        self.prov.add('a')
        self.prov.add('b', plan=new_cfg(intervall=30))
        self.pl.refresh('beacon')
        after = {r['eid']: r['next_due'] for r in self.pl.upcoming()}
        self.assertEqual(after['a'], due['a'])
        self.assertNotEqual(after['b'], due['b'])

    def test_p27_entry_gone_history_stays(self):
        self.prov.add('a')
        self.pl.register(self.prov)
        self.run_until(T0 + 610)
        self.prov.specs = []
        self.pl.refresh('beacon')
        self.assertEqual(self.pl.upcoming(), [])
        self.assertEqual(self.pl.history()[0]['title'], 'a')

    def test_unregister(self):
        self.prov.add('a')
        self.pl.register(self.prov)
        self.pl.tick()
        self.pl.unregister('beacon')
        self.assertEqual(self.pl.upcoming(), [])
        self.assertTrue(self.pl.register(Provider(self.clock)))


class TickTest(_Base):
    def test_p10_run(self):
        self.prov.add('a')
        self.pl.register(self.prov)
        self.run_until(T0 + 1300)
        self.assertEqual([c[1] for c in self.prov.calls], ['a', 'a'])
        rec = self.pl.history()[0]
        self.assertEqual((rec['eid'], rec['result'], rec['trigger'], rec['port_ids']), ('a', P.OK, 'schedule', (1,)))
        self.assertEqual(self.pl.entry('a')['run_count'], 2)

    def test_p11_gate_waits_like_before(self):
        """ F10 default: a closed gate holds the plan, one skipped record, one catch-up run after opening """
        self.prov.add('a')
        self.prov.gate_open['a'] = (False, 'beacon_switch_off')
        self.pl.register(self.prov)
        self.run_until(T0 + 3600)
        self.assertEqual(self.prov.calls, [])
        skipped = self.pl.history(results=[P.SKIPPED])
        self.assertEqual([(r['reason']) for r in skipped], ['beacon_switch_off'])
        self.prov.gate_open['a'] = (True, '')
        self.run_until(T0 + 3600 + 3)
        self.assertEqual(len(self.prov.calls), 1)
        self.assertEqual(self.pl.upcoming()[0]['next_due'], self.prov.calls[0][0] + 600)

    def test_p11_gate_advances_option(self):
        self.pl.set_cfg({'gate_advances': True})
        self.prov.add('a')
        self.prov.gate_open['a'] = (False, 'nocall')
        self.pl.register(self.prov)
        self.run_until(T0 + 1900)
        self.assertEqual(len(self.pl.history(results=[P.SKIPPED])), 3)
        self.prov.gate_open['a'] = (True, '')
        self.run_until(T0 + 1903)
        self.assertEqual(self.prov.calls, [])                  # no catch-up: the plan moved on

    def test_p12_log_skips_off(self):
        self.pl.set_cfg({'log_skips': False})
        self.prov.add('a')
        self.prov.gate_open['a'] = (False, 'x')
        self.pl.register(self.prov)
        self.run_until(T0 + 700)
        self.assertEqual(self.pl.history(), [])
        self.assertEqual(self.pl.entry('a')['skip_count'], 1)

    def test_p13_action_error_does_not_stop_others(self):
        self.prov.add('a')
        self.prov.add('b')
        self.prov.result['a'] = RuntimeError('boom')
        self.pl.register(self.prov)
        with self.assertLogs('PoPT', 'ERROR'):
            self.run_until(T0 + 610)
        res = {r['eid']: (r['result'], r['reason']) for r in self.pl.history()}
        self.assertEqual(res['a'][0], P.ERROR)
        self.assertEqual(res['a'][1], 'exception: RuntimeError')   # S3: type only, the text is in the log
        self.assertEqual(res['b'], (P.OK, ''))

    def test_action_result_tuple_and_no_action(self):
        self.prov.add('a')
        self.prov.add('n', action=None)
        self.prov.result['a'] = (P.SKIPPED, 'no_text')
        self.pl.register(self.prov)
        self.run_until(T0 + 610)
        res = {r['eid']: (r['result'], r['reason']) for r in self.pl.history()}
        self.assertEqual(res, {'a': (P.SKIPPED, 'no_text'), 'n': (P.SKIPPED, P.REASON_NO_ACTION)})

    def test_p14_late(self):
        self.prov.add('a')
        self.pl.register(self.prov)
        self.pl.tick()
        self.clock.t = T0 + 605
        self.pl.tick()
        self.assertAlmostEqual(self.pl.history()[0]['late_s'], 4.0, places=2)     # due at :01 (offset 0)
        self.assertAlmostEqual(self.pl.stats()['late_max_s'], 4.0, places=2)

    def test_p15_two_ticks_same_second(self):
        self.prov.add('a')
        self.pl.register(self.prov)
        self.pl.tick()
        self.clock.t = T0 + 601
        self.pl.tick()
        self.pl.tick()
        self.assertEqual(len(self.prov.calls), 1)

    def test_p16_jump_no_catchup_storm(self):
        self.prov.add('a')
        self.pl.register(self.prov)
        self.pl.tick()
        self.clock.t = T0 + 7200
        self.pl.tick()
        self.pl.tick()
        self.assertEqual(len(self.prov.calls), 1)

    def test_window_skip(self):
        self.prov.add('a', plan=dict(new_cfg(intervall=10), window_from='22:00', window_to='02:00'))
        self.pl.register(self.prov)
        self.run_until(T0 + 610)
        self.assertEqual(self.prov.calls, [])
        self.assertEqual(self.pl.history()[0]['reason'], P.REASON_WINDOW)

    def test_disabled_entry(self):
        self.prov.add('a', enabled=False)
        self.pl.register(self.prov)
        self.run_until(T0 + 700)
        self.assertEqual(self.prov.calls, [])
        self.assertEqual(self.pl.upcoming(), [])
        self.assertEqual(self.pl.upcoming(include_disabled=True)[0]['next_kind'], P.KIND_NONE)


class CommandTest(_Base):
    def setUp(self):
        super().setUp()
        self.prov.add('a')
        self.prov.add('rule:1', kind=P.KIND_RULE, rule=DailyRule('07:00', None, self.clock), action=None, gate=None)
        self.pl.register(self.prov)
        self.pl.tick()

    def test_p21_trigger_from_owner_runs_at_once(self):
        self.clock.t = T0 + 100
        self.assertEqual(self.pl.trigger_now('a', by='gui'), (True, ''))
        self.assertEqual(self.prov.calls, [(T0 + 100, 'a', 'manual:gui')])
        self.assertEqual(self.pl.upcoming(kinds=[P.KIND_BEACON])[0]['next_due'], T0 + 100 + 600)

    def test_p21_trigger_from_other_thread_is_queued(self):
        out = []
        th = threading.Thread(target=lambda: out.append(self.pl.trigger_now('a', by='gui')))
        th.start()
        th.join(5)
        self.assertEqual(out, [(True, P.REASON_QUEUED)])
        self.assertEqual(self.prov.calls, [])
        self.pl.tick()
        self.assertEqual([c[2] for c in self.prov.calls], ['manual:gui'])

    def test_trigger_goes_through_gate_not_window(self):
        self.prov.gate_open['a'] = (False, 'port_down')
        self.assertEqual(self.pl.trigger_now('a'), (False, 'port_down'))
        self.assertEqual(self.pl.history()[0]['reason'], 'port_down')

    def test_p22_trigger_refused(self):
        self.assertEqual(self.pl.trigger_now('rule:1'), (False, P.REASON_OBSERVE))
        self.assertEqual(self.pl.trigger_now('nope'), (False, P.REASON_UNKNOWN))

    def test_p23_suspend_and_resume(self):
        self.pl.suspend('a', until=T0 + 1300)
        self.run_until(T0 + 1250)
        self.assertEqual(self.prov.calls, [])
        self.assertEqual([r['reason'] for r in self.pl.history()], [P.REASON_SUSPENDED])   # once per row (R42)
        self.assertEqual(self.pl.entry('a')['skip_count'], 2)
        self.assertEqual(self.pl.upcoming(kinds=[P.KIND_BEACON]), [])
        self.run_until(T0 + 1900)
        self.assertEqual(len(self.prov.calls), 1)                 # runs on its plan again, no catch-up

    def test_p23_suspend_until_resume(self):
        self.pl.suspend('a')
        self.run_until(T0 + 700)
        self.assertEqual(self.prov.calls, [])
        self.pl.resume('a')
        self.run_until(T0 + 1300)
        self.assertEqual(len(self.prov.calls), 1)

    def test_p24_resume_without_suspend(self):
        self.assertEqual(self.pl.resume('a'), (True, ''))
        self.assertEqual(self.pl.suspend('rule:1'), (False, P.REASON_OBSERVE))

    def test_p25_suspend_survives_refresh(self):
        self.pl.suspend('a')
        self.pl.refresh('beacon')
        self.assertIsNotNone(self.pl.entry('a')['suspended_until'])

    def test_p29_report_observe(self):
        self.clock.t = datetime(2027, 3, 1, 7, 0, 5).timestamp() + 86400
        self.assertEqual(self.pl.report('rule:1', P.OK, 'fired'), (True, ''))
        rec = self.pl.history(eid='rule:1')[0]
        self.assertEqual((rec['result'], rec['reason'], rec['kind']), (P.OK, 'fired', P.KIND_RULE))
        self.assertEqual(self.pl.entry('rule:1')['next_due'], datetime(2027, 3, 3, 7, 0).timestamp())
        self.assertEqual(self.pl.report('nope', P.OK), (False, P.REASON_UNKNOWN))
        self.assertEqual(self.pl.report('rule:1', 'weird')[0], True)
        self.assertEqual(self.pl.history(eid='rule:1')[0]['result'], P.ERROR)

    def test_p37_not_running(self):
        """ core does not tick: commands from other threads are refused, the queue stays empty """
        self.ticking = False
        out = []

        def other():
            out.append(self.pl.trigger_now('a'))
            out.append(self.pl.suspend('a'))
            out.append(self.pl.check_remote_trigger('a', 'prp:MD1XXX'))
        th = threading.Thread(target=other)
        th.start()
        th.join(5)
        self.assertEqual(out, [(False, P.REASON_NOT_RUNNING), (False, P.REASON_NOT_RUNNING),
                               (False, P.REASON_NOT_RUNNING, None)])
        self.assertEqual(self.pl.stats()['queued'], 0)
        self.assertEqual(self.pl.trigger_now('a')[0], True)          # the owner thread itself: as before

    def test_before_first_tick(self):
        pl = P.Planner(clock=self.clock)
        prov = Provider(self.clock)
        prov.add('a')
        self.assertTrue(pl.register(prov))                           # start: runs at once
        self.assertEqual(len(pl.upcoming()), 1)
        self.assertEqual(pl.trigger_now('a'), (False, P.REASON_NOT_RUNNING))

    def test_q5_check_remote_trigger(self):
        self.assertEqual(self.pl.check_remote_trigger('a', 'prp:MD1XXX'), (True, '', None))
        self.pl.suspend('a')
        self.assertEqual(self.pl.check_remote_trigger('a', 'prp:MD1XXX')[:2], (False, P.REASON_SUSPENDED))
        self.pl.resume('a')
        self.prov.gate_open['a'] = (False, 'nocall')
        self.assertEqual(self.pl.check_remote_trigger('a', 'prp:MD1XXX')[:2], (False, 'nocall'))
        self.prov.gate_open['a'] = (True, '')
        pl2 = P.Planner(clock=self.clock, remote_brake=lambda eid, by: (False, 'brake: 60 s', 42))
        pl2.register(self.prov.__class__(self.clock, specs=list(self.prov.specs)))
        pl2.tick()
        self.assertEqual(pl2.check_remote_trigger('a', 'prp:MD1XXX'), (False, 'brake: 60 s', 42))
        self.assertEqual(self.prov.calls, [])                       # nothing used up, nothing sent


class CmdTest(_Base):
    def setUp(self):
        super().setUp()
        self.pl.set_cfg({'cmd_enabled': True})
        self.prov.add('cmd:7', kind=P.KIND_CMD)
        self.pl.register(self.prov)
        self.pl.tick()

    def test_p35_remote_forbidden(self):
        for by, origin in (('prp:MD1XXX', None), ('mqtt:x', None), ('cli:MD1XXX', None),
                           ('rule:7', 'mqtt:x'), ('rule:7', 'cli:MD1XXX'), ('rule:7', 'odd')):
            self.assertEqual(self.pl.trigger_now('cmd:7', by=by, origin=origin), (False, P.REASON_REMOTE_FORBIDDEN))
        self.assertEqual(self.pl.check_remote_trigger('cmd:7', 'gui')[:2], (False, P.REASON_REMOTE_FORBIDDEN))
        self.assertEqual(self.prov.calls, [])
        self.assertEqual(self.pl.trigger_now('cmd:7', by='rule:7', origin='local'), (True, ''))
        self.assertEqual(self.pl.trigger_now('cmd:7', by='gui'), (True, ''))
        self.assertEqual(len(self.prov.calls), 2)

    def test_p35_switched_off_again(self):
        self.pl.set_cfg({'cmd_enabled': False})
        self.assertEqual(self.pl.trigger_now('cmd:7', by='gui'), (False, P.REASON_CMD_DISABLED))


class ReadTest(_Base):
    def test_p01_p02_upcoming(self):
        self.prov.add('b', plan=new_cfg(intervall=20))
        self.prov.add('a', plan=new_cfg(intervall=10))
        with self.assertLogs('PoPT', 'WARNING'):
            self.prov.add('x', plan=new_cfg(month={2: True}, month_day={30: True}))
        self.prov.add('m', kind=P.KIND_MAIL, plan=new_cfg(intervall=5))
        self.prov.add('rule:9', kind=P.KIND_RULE, rule=None, action=None)
        self.pl.register(self.prov)
        rows = self.pl.upcoming(now=T0)
        self.assertEqual([r['eid'] for r in rows], ['m', 'a', 'b', 'rule:9', 'x'])
        self.assertEqual([r['next_kind'] for r in rows], ['due', 'due', 'due', 'event', 'impossible'])
        self.assertEqual(rows[0]['in_s'], 301.0)                            # offset 0 = second 1
        self.assertEqual([r['eid'] for r in self.pl.upcoming(2, kinds=[P.KIND_BEACON])], ['a', 'b'])
        self.assertEqual(rows[1]['rule_text'], 'alle 10 min')

    def test_p03_copies(self):
        self.prov.add('a')
        self.pl.register(self.prov)
        row = self.pl.upcoming()[0]
        row['title'] = 'changed'
        self.assertEqual(self.pl.upcoming()[0]['title'], 'a')

    def test_p04_p05_history_ring(self):
        self.pl.set_cfg({'history_max': 50})
        self.prov.add('a', plan=new_cfg(intervall=1))
        self.pl.register(self.prov)
        self.run_until(T0 + 61 * 60)
        hist = self.pl.history(1000)
        self.assertEqual(len(hist), 50)
        self.assertGreater(hist[0]['ts'], hist[-1]['ts'])                    # newest first
        self.assertEqual(len(self.pl.history(5, kinds=[P.KIND_BEACON], results=[P.OK])), 5)
        self.assertEqual(self.pl.history(kinds=[P.KIND_MAIL]), [])
        self.assertTrue(all(r['ts'] >= T0 + 3000 for r in self.pl.history(since=T0 + 3000)))
        self.pl.set_cfg({'history_max': 500})
        self.assertEqual(len(self.pl.history(1000)), 50)
        self.assertEqual(self.pl.stats()['history_max'], 500)
        self.pl.clear_history()
        self.assertEqual(self.pl.history(), [])

    def test_p30_generation(self):
        self.prov.add('a')
        g0 = self.pl.generation()
        self.pl.register(self.prov)
        g1 = self.pl.generation()
        self.assertGreater(g1, g0)
        self.pl.upcoming()
        self.pl.history()
        self.pl.stats()
        self.assertEqual(self.pl.generation(), g1)
        self.run_until(T0 + 610)
        self.assertGreater(self.pl.generation(), g1)

    def test_p31_listener_error(self):
        seen = []

        def bad(rec):
            raise ValueError('x')
        self.pl.add_listener(bad)
        self.pl.add_listener(seen.append)
        self.prov.add('a')
        self.pl.register(self.prov)
        with self.assertLogs('PoPT', 'ERROR'):
            self.run_until(T0 + 1300)
        self.assertEqual(len(seen), 2)
        self.pl.remove_listener(bad)

    def test_entry_and_stats(self):
        self.prov.add('a')
        self.pl.register(self.prov)
        self.run_until(T0 + 610)
        e = self.pl.entry('a')
        self.assertEqual((e['run_count'], len(e['recent'])), (1, 1))
        self.assertIsNone(self.pl.entry('nope'))
        st = self.pl.stats()
        self.assertEqual((st['entries'], st['results'][P.KIND_BEACON][P.OK]), ({P.KIND_BEACON: 1}, 1))


class ThreadTest(_Base):
    def test_p32_readers_and_commands(self):
        for i in range(5):
            self.prov.add(f'b{i}', plan=new_cfg(intervall=1))
        self.pl.register(self.prov)
        self.pl.tick()
        stop, errors = threading.Event(), []

        def reader():
            try:
                while not stop.is_set():
                    self.pl.upcoming()
                    self.pl.history()
                    self.pl.stats()
                    time.sleep(0.001)
            except Exception as ex:             # pragma: no cover - the failure we test for
                errors.append(ex)

        def commander():
            try:
                for _ in range(300):
                    if stop.is_set():
                        break
                    self.pl.suspend('b0', until=self.clock.t + 30)
                    self.pl.resume('b0')
                    self.pl.refresh('beacon')
                    time.sleep(0.002)
            except Exception as ex:             # pragma: no cover
                errors.append(ex)
        threads = [threading.Thread(target=reader) for _ in range(4)] + \
                  [threading.Thread(target=commander) for _ in range(2)]
        for th in threads:
            th.start()
        try:
            for _ in range(1500):
                self.clock.t += 1.5
                self.pl.tick()
        finally:
            stop.set()
            for th in threads:
                th.join(5)
        self.pl.tick()
        self.assertEqual(errors, [])
        st = self.pl.stats()
        self.assertEqual(sum(st['results'][P.KIND_BEACON].values()),
                         sum(self.pl.entry(f'b{i}')['run_count'] + self.pl.entry(f'b{i}')['skip_count']
                             + self.pl.entry(f'b{i}')['error_count'] for i in range(5)))
        times = [c[0] for c in self.prov.calls if c[1] == 'b1']
        self.assertEqual(len(times), len(set(times)))                          # never twice in one tick


class BoundaryTest(unittest.TestCase):
    def test_f18_no_pipe_prp_process(self):
        """ the planner knows nothing about pipes, processes, PRP or the CLI (sketch §9) """
        pat = re.compile(r'\b(pipe|ext_process|subprocess|RUN_COMMAND|exec_cli|os\.system|popen)\b', re.I)
        for rel in ('schedule/planner.py', 'schedule/plan_rules.py', 'schedule/plan_ids.py'):
            with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
                code = [ln for ln in fh.read().splitlines() if not ln.lstrip().startswith('#')]
            hits = [ln for ln in code if pat.search(ln) and 'pipes, processes' not in ln]
            self.assertEqual(hits, [], rel)

    def test_tk_free(self):
        for rel in ('schedule/planner.py', 'schedule/plan_rules.py', 'schedule/plan_ids.py', 'schedule/tnb_beacons.py'):
            with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
                self.assertNotRegex(fh.read(), r'^\s*(import tkinter|from tkinter)', rel)


if __name__ == '__main__':
    unittest.main()


class ObserveWindowTest(_Base):
    def test_open_window_does_not_change_every_round(self):
        """ PLAN-AUTOMATION>SCHEDULER-11: an open window kept the generation counting every tick """
        self.clock.t = datetime(2027, 3, 2, 9, 0).timestamp()
        self.prov.add('rule:w', kind=P.KIND_RULE, rule=WindowRule('08:00', '10:00', None, self.clock),
                      mode=P.MODE_OBSERVE, action=None, gate=None)
        self.pl.register(self.prov)
        self.pl.tick()
        gen = self.pl.generation()
        self.run_until(self.clock.t + 60)
        self.assertEqual(self.pl.generation(), gen)
        self.assertEqual(self.pl.entry('rule:w')['next_due'], datetime(2027, 3, 2, 8, 0).timestamp())
        self.run_until(datetime(2027, 3, 2, 10, 0, 3).timestamp())               # closed: next window
        self.assertEqual(self.pl.entry('rule:w')['next_due'], datetime(2027, 3, 3, 8, 0).timestamp())
        self.assertGreater(self.pl.generation(), gen)
