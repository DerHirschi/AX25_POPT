"""
KOORDINATION>GUI-2-126 (PRIO 176 flake window:system_schema): the router box had no data on the first tick - the
routing worker publishes its snapshot only after the first read asked for it (want_snapshot, at most 1/s) - and the
next tick came a whole TICK (2 s) later: the local side of the comparison settled on 'ROUTER ?', the remote one
(settling longer over its line) on the real box. Now, while the router has no data, the next tick comes after
QUICK_S, at most QUICK_MAX times; the first picture with the router ends that. Counter-checks: the demo and a
router that never comes keep the 2 s beat after QUICK_MAX.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace as NS

from gui.schema import frame as fr
from gui.schema import model as m
from gui.schema.demo import demo_inputs


def fake(source, demo=False):
    return NS(_demo=demo, _source=source, _sec_snap=None, _view=None, _tr=lambda k: k, _step=0, _demo_t0=0.0,
              _next=0.0, _quick=fr.QUICK_MAX, _fill_conns=lambda: None, _conn=lambda: None,
              canvas=NS(show=lambda view, path: None), _detail_var=NS(set=lambda text: None))


class TestSettle(unittest.TestCase):
    def setUp(self):
        self.base = demo_inputs(1000.0, 1)

    def tick(self, frame, now):
        frame._next = now + fr.TICK                 # as tasker() does before tick()
        fr.SystemSchemaFrame.tick(frame, now)

    def test_quick_until_the_router_comes(self):
        answers = [dict(self.base, router=None), dict(self.base, router=None), self.base]
        frame = fake(lambda **kw: answers.pop(0))
        self.tick(frame, 100.0)
        self.assertEqual(frame._next, 100.0 + fr.QUICK_S)     # before: 102.0 - the comparison took 'ROUTER ?'
        self.tick(frame, 100.5)
        self.assertEqual(frame._next, 100.5 + fr.QUICK_S)
        self.tick(frame, 101.0)
        self.assertEqual(frame._next, 101.0 + fr.TICK)          # the router is there: the normal beat
        self.assertEqual(frame._quick, 0)
        self.assertIsInstance(frame._view, m.SchemaView)

    def test_counter_check_no_router_at_all(self):
        frame = fake(lambda **kw: dict(self.base, router=None))
        now = 100.0
        for _ in range(fr.QUICK_MAX):
            self.tick(frame, now)
            self.assertEqual(frame._next, now + fr.QUICK_S)
            now += fr.QUICK_S
        self.tick(frame, now)
        self.assertEqual(frame._next, now + fr.TICK)            # no routing: back to the 2 s beat

    def test_counter_check_side_tab_keeps_its_beat(self):
        import inspect
        src = inspect.getsource(fr.SystemSchemaFrame.__init__)
        self.assertIn('self._quick = 0 if compact else QUICK_MAX', src)    # the compact side tab: no quick ticks
        frame = fake(lambda **kw: dict(self.base, router=None))
        frame._quick = 0
        self.tick(frame, 100.0)
        self.assertEqual(frame._next, 100.0 + fr.TICK)

    def test_counter_check_demo(self):
        frame = fake(None, demo=True)
        self.tick(frame, 100.0)
        self.assertEqual(frame._next, 100.0 + fr.TICK)


if __name__ == '__main__':
    unittest.main()
