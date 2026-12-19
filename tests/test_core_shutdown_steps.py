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
