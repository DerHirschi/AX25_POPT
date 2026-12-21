"""DEV-Core: teardown steps of services with fixed deadline and progress events (core/shutdown_steps.py)."""
import unittest

from core.shutdown_steps import ShutdownCoordinator, ShutdownStep


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class _Step(ShutdownStep):
    def __init__(self, name, done_after):
        self.name = name
        self.done_after = done_after   # seconds, None = never
        self.calls = []
        self.clock = None

    def begin(self, port_id=None):
        self.calls.append(('begin', port_id))

    def pending(self, port_id=None):
        if self.done_after is not None and self.clock() >= self.done_after:
            return []
        return [f"{self.name} läuft"]

    def force(self, port_id=None):
        self.calls.append(('force', port_id))


class TestShutdownCoordinator(unittest.TestCase):

    def _coord(self, *steps):
        clock = _Clock()
        co = ShutdownCoordinator(deadline=5.0, poll=0.5, clock=clock, sleep=clock.sleep)
        events = []
        co.add_listener(events.append)
        for st in steps:
            st.clock = clock
            co.register(st)
        return co, clock, events

    def test_no_steps_returns_at_once(self):
        co, _clock, events = self._coord()
        self.assertEqual(co.run(), dict(done=[], forced=[], seconds=0.0))
        self.assertEqual(events, [])

    def test_done_before_deadline(self):
        bbs = _Step('bbs_fwd', done_after=1.2)
        co, clock, events = self._coord(bbs)
        res = co.run(port_id=3)
        self.assertEqual(res['done'], ['bbs_fwd'])
        self.assertEqual(res['forced'], [])
        self.assertLess(clock.t, 2.0)
        self.assertEqual(bbs.calls, [('begin', 3)])
        phases = [e['phase'] for e in events]
        self.assertEqual(phases[0], 'begin')
        self.assertIn('wait', phases)
        self.assertEqual(phases[-1], 'done')
        self.assertEqual(events[0]['texts'], ['bbs_fwd läuft'])
        self.assertEqual(events[0]['scope'], 3)

    def test_forced_after_deadline(self):
        hang = _Step('hang', done_after=None)
        ok = _Step('ok', done_after=0.0)
        co, clock, events = self._coord(hang, ok)
        res = co.run()
        self.assertEqual(res['forced'], ['hang'])
        self.assertEqual(res['done'], ['ok'])
        self.assertAlmostEqual(clock.t, 5.0)
        self.assertIn(('force', None), hang.calls)
        self.assertNotIn(('force', None), ok.calls)
        self.assertTrue(any(e['phase'] == 'force' and e['step'] == 'hang' for e in events))

    def test_own_deadline_per_step(self):
        # PRIO 34: 'disconnect_all' brings its own limit (10 s), the others keep 5 s
        slow = _Step('disconnect_all', done_after=8.0)
        slow.deadline = 10.0
        hang = _Step('hang', done_after=None)
        co, clock, events = self._coord(slow, hang)
        res = co.run()
        self.assertEqual(res['done'], ['disconnect_all'])
        self.assertEqual(res['forced'], ['hang'])
        self.assertAlmostEqual(clock.t, 8.0)
        force = [e for e in events if e['phase'] == 'force']
        self.assertEqual([e['step'] for e in force], ['hang'])
        begin = {e['step']: e['remaining'] for e in events if e['phase'] == 'begin'}
        self.assertEqual(begin, {'disconnect_all': 10.0, 'hang': 5.0})

    def test_own_deadline_forced_late(self):
        slow = _Step('disconnect_all', done_after=None)
        slow.deadline = 10.0
        co, clock, _events = self._coord(slow)
        res = co.run()
        self.assertEqual(res['forced'], ['disconnect_all'])
        self.assertAlmostEqual(clock.t, 10.0)

    def test_deadline_zero_forces_at_once(self):
        now = _Step('disconnect_all', done_after=None)
        now.deadline = 0
        co, clock, _events = self._coord(now)
        res = co.run()
        self.assertEqual(res['forced'], ['disconnect_all'])
        self.assertEqual(clock.t, 0.0)

    def test_invalid_deadline_uses_default(self):
        bad = _Step('x', done_after=None)
        bad.deadline = 'soon'
        co, clock, _events = self._coord(bad)
        from core import shutdown_steps
        with self.assertLogs(shutdown_steps.logger, 'ERROR'):
            co.run()
        self.assertAlmostEqual(clock.t, 5.0)

    def test_failing_step_and_listener_do_not_stop(self):
        class Bad(ShutdownStep):
            name = 'bad'

            def begin(self, port_id=None):
                raise RuntimeError('x')

            def pending(self, port_id=None):
                raise RuntimeError('y')

        clock = _Clock()
        co = ShutdownCoordinator(clock=clock, sleep=clock.sleep)
        co.register(Bad())
        co.add_listener(lambda e: 1 / 0)
        res = co.run()
        self.assertEqual(res['done'], ['bad'])

    def test_unregister(self):
        co, _clock, _events = self._coord(_Step('a', 0.0))
        co.unregister('a')
        self.assertEqual(co.get_step_names(), [])


if __name__ == '__main__':
    unittest.main()
