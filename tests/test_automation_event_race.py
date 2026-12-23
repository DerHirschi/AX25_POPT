"""
Bug hunt R42 (automation): triggers at the same time. fire()/fire_dx() come from other threads (CLI, MQTT,
DX mode listener, GUI) while the core thread runs tick(). An event that came in while a tick worked on the
rules was seen by the later rules only and then dropped. Fakes only, no PoPT start.
"""
import threading
import unittest

from automation.rules import EVENTS_MAX, RuleEngine


def cli_rule(rid, command='X', name='v'):
    return {'id': rid, 'trigger': {'type': 'cli', 'command': command},
            'actions': [{'type': 'var', 'name': name, 'on': 'x'}]}


class RaceTest(unittest.TestCase):
    def test_event_during_tick_reaches_all_rules(self):
        """ an event that comes in while the tick is between rule 'a' and rule 'b' goes to the next tick """
        seen = []
        rules = [cli_rule('a'), cli_rule('starter', command='GO', name='s'), cli_rule('b')]
        eng = RuleEngine(rules)

        def run(act, event, rule):
            if event != 'on':
                return
            seen.append(rule['id'])
            if rule['id'] == 'starter':
                eng.fire('cli', 'X')            # like a CLI thread at just this moment
        eng.executors['var'] = run
        eng.fire('cli', 'GO')
        eng.tick()
        self.assertEqual(seen, ['starter'])     # no rule saw half of it
        eng.tick()
        self.assertEqual(sorted(seen), ['a', 'b', 'starter'])      # next tick: every rule

    def test_fire_waits_while_the_tick_takes_the_list(self):
        """ the old race: a thread had read the list, the tick swapped it, then the thread appended to the list
        the tick already worked on. Now taking the list and appending are under one lock. """
        eng = RuleEngine([cli_rule('a')])
        done = threading.Event()

        def other_thread():
            eng.fire('cli', 'X')
            done.set()
        with eng._ev_lock:                      # the tick is just taking the list
            t = threading.Thread(target=other_thread)
            t.start()
            self.assertFalse(done.wait(0.2))   # fire waits
            self.assertEqual(eng._events, [])
        t.join(2)
        self.assertTrue(done.is_set())
        self.assertEqual(eng._events, [('cli', 'X')])

    def test_counter_check_event_before_tick(self):
        seen = []
        eng = RuleEngine([cli_rule('a'), cli_rule('b')],
                         executors={'var': lambda a, e, r: e == 'on' and seen.append(r['id'])})
        eng.fire('cli', 'x')
        eng.tick()
        self.assertEqual(seen, ['a', 'b'])

    def test_many_threads_no_event_lost(self):
        eng = RuleEngine([])
        n_threads, per = 8, EVENTS_MAX // 8
        start = threading.Barrier(n_threads)

        def worker(i):
            start.wait()
            for k in range(per):
                eng.fire('cli', f'C{i}x{k}')
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(eng._events), n_threads * per)

    def test_flood_is_bounded(self):
        eng = RuleEngine([])
        with self.assertLogs(level='WARNING') as logs:
            results = [eng.fire('mqtt', 'popt/x') for _ in range(EVENTS_MAX + 10)]
            results += [eng.fire_dx({'on': True, 'by': 'cli', 'ports': [0]}) for _ in range(EVENTS_MAX + 1)]
        self.assertEqual(results.count(False), 11)
        self.assertIn('event dropped', '\n'.join(logs.output))
        self.assertEqual(len(eng._events), EVENTS_MAX)
        eng.tick()
        self.assertTrue(eng.fire('mqtt', 'popt/x'))           # next tick: room again


class FireCliFullTest(unittest.TestCase):
    def test_rule_api_says_when_dropped(self):
        from types import SimpleNamespace
        from automation.rule_api import RuleApi
        eng = RuleEngine([cli_rule('a', command='GO')])
        api = RuleApi(get_manager=lambda: SimpleNamespace(engine=eng), cfg=SimpleNamespace(),
                      security=SimpleNamespace(audit=lambda *a, **k: None))
        self.assertTrue(api.fire_cli('GO', lambda: True)['ok'])
        eng.tick()
        for _ in range(EVENTS_MAX):
            eng.fire('mqtt', 'popt/x')
        with self.assertLogs(level='WARNING'):
            res = api.fire_cli('GO', lambda: True)
        self.assertEqual((res['ok'], res['reason']), (False, 'too many events, try again'))


if __name__ == '__main__':
    unittest.main()
