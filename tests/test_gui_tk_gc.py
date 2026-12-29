import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 28 (DEV-GUI 22.12., audit B1): while the GUI runs, the cyclic GC runs only in the Tk thread
(gui/guiMain/tk_gc.py), so a port thread never frees Tk objects. Tk-free (a fake gc module). """
import gc
import inspect
import threading
import unittest

from gui.guiMain import tk_gc
from log_assert import assert_no_logs


class FakeGC:
    def __init__(self, counts=(0, 0, 0), threshold=(700, 10, 10)):
        self.enabled = True
        self.counts = list(counts)
        self.threshold = threshold
        self.collected = []

    def isenabled(self):
        return self.enabled

    def disable(self):
        self.enabled = False

    def enable(self):
        self.enabled = True

    def get_count(self):
        return tuple(self.counts)

    def get_threshold(self):
        return self.threshold

    def get_objects(self):
        return [{}, {}, (), 'x', 1.5] if getattr(self, 'objects', True) else []

    def collect(self, gen=2):
        self.collected.append(gen)
        for g in range(gen + 1):
            self.counts[g] = 0
        return 0


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class TestMainThreadGC(unittest.TestCase):
    def setUp(self):
        self.gc = FakeGC()
        self.clock = Clock()
        self.mgc = tk_gc.MainThreadGC(self.gc, self.clock)

    def test_install_switches_automatic_gc_off_once(self):
        self.assertTrue(self.mgc.install())
        self.assertFalse(self.gc.enabled)
        self.assertFalse(self.mgc.install())

    def test_nothing_due_nothing_collected(self):
        self.mgc.install()
        self.assertFalse(self.mgc.tick())
        self.assertEqual(self.gc.collected, [])

    def test_generation_by_thresholds_like_python(self):
        """ generations 0 and 1 by the thresholds; F6 (GUI-246): generation 2 never by threshold alone """
        self.mgc.install()
        self.gc.counts = [701, 3, 0]
        self.assertTrue(self.mgc.tick())
        self.gc.counts = [701, 11, 2]
        self.mgc.tick()
        self.gc.counts = [701, 11, 11]
        self.mgc.tick()
        self.assertEqual(self.gc.collected, [0, 1, 1])

    def test_full_collection_at_least_every_minute(self):
        self.mgc.install()
        self.clock.now += tk_gc.FORCE_EVERY
        self.assertTrue(self.mgc.tick())
        self.assertEqual(self.gc.collected, [2])

    def test_full_collection_not_more_often(self):
        """ F6 (GUI-246, live log ~6500 'GUI-Tasker: overload' a day, median 0.25 s): a full collection every 5 s
            held the Tk thread 0.2-0.3 s with a big heap, 12 times a minute; now at most once a minute, also
            under traffic (generation 2 over its threshold every tick) """
        self.assertGreaterEqual(tk_gc.FORCE_EVERY, 60.0)
        self.mgc.install()
        for _ in range(610):                        # a minute and a second of rounds of 0.1 s
            self.clock.now += 0.1
            self.gc.counts = [5000, 50, 50]
            self.mgc.tick()
        self.assertEqual(self.gc.collected.count(2), 1)
        self.assertEqual(len(self.gc.collected), 610)                     # generation 0/1 as Python would

    def test_other_thread_never_collects(self):
        self.mgc.install()
        self.gc.counts = [5000, 50, 50]
        res = []
        th = threading.Thread(target=lambda: res.append(self.mgc.tick()))
        th.start()
        th.join()
        self.assertEqual(res, [False])
        self.assertEqual(self.gc.collected, [])

    def test_not_installed_does_nothing(self):
        self.gc.counts = [5000, 50, 50]
        self.assertFalse(self.mgc.tick())
        self.mgc.release()
        self.assertTrue(self.gc.enabled)

    def test_release_collects_here_and_restores(self):
        self.mgc.install()
        self.mgc.release()
        self.assertEqual(self.gc.collected, [2])
        self.assertTrue(self.gc.enabled)
        self.assertFalse(self.mgc.active)

    def test_release_keeps_gc_off_if_it_was_off(self):
        self.gc.enabled = False
        self.mgc.install()
        self.mgc.release()
        self.assertFalse(self.gc.enabled)

    def test_real_gc_module(self):
        """ with the real gc: install/release leave it as it was """
        was = gc.isenabled()
        mgc = tk_gc.MainThreadGC()
        mgc.install()
        try:
            self.assertFalse(gc.isenabled())
            mgc.tick()
        finally:
            mgc.release()
        self.assertEqual(gc.isenabled(), was)


class TestWiring(unittest.TestCase):
    def test_tasker_ticks_and_releases_main_window_starts(self):
        from gui.guiMain import guiMain_Tasker as t
        from gui.guiMain import guiMain as g
        self.assertIn("self._guarded('tk_gc', self._tk_gc_tick)", inspect.getsource(t.GuiTasker._tasker_loop))
        self.assertIn('tk_gc.release()', inspect.getsource(t.GuiTasker._tasker_quit))
        self.assertNotIn('install()', inspect.getsource(t.GuiTasker.__init__))
        self.assertIn('self._GuiTasker.start_tk_gc()', inspect.getsource(g))

    def test_tasker_without_attribute_does_not_fail(self):
        from gui.guiMain.guiMain_Tasker import GuiTasker
        tasker = GuiTasker.__new__(GuiTasker)
        self.assertFalse(tasker._tk_gc_tick())




class TestStatsGui284(unittest.TestCase):
    """ GUI-284: once an hour after a full collection a DEBUG line with its time and the most frequent types """
    def setUp(self):
        self.gc = FakeGC()
        self.clock = Clock()
        self.times = iter(float(n) for n in range(1000))
        self.mgc = tk_gc.MainThreadGC(self.gc, self.clock, timer=lambda: next(self.times))
        self.mgc.install()

    def full(self, at):
        self.clock.now = at
        return self.mgc.tick()

    def test_first_full_collection_logs_then_once_an_hour(self):
        with self.assertLogs(tk_gc.logger, 'DEBUG') as logs:
            self.full(100.0 + tk_gc.FORCE_EVERY)
            for n in range(2, 60):              # one an hour: 59 more full collections, no line
                self.full(100.0 + n * tk_gc.FORCE_EVERY)
            self.full(100.0 + tk_gc.FORCE_EVERY + tk_gc.STATS_EVERY)
        lines = [r.getMessage() for r in logs.records]
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('last full collection 1.0 s, 5 objects tracked, most: dict 2,', lines[0])
        self.assertEqual(self.mgc.last_full_s, 1.0)

    def test_without_debug_nothing_is_counted(self):
        counted = []
        self.gc.get_objects = lambda: counted.append(1) or []
        level = tk_gc.logger.level
        tk_gc.logger.setLevel('INFO')
        self.addCleanup(tk_gc.logger.setLevel, level)
        self.full(100.0 + tk_gc.FORCE_EVERY)
        self.assertEqual(counted, [])
        self.assertEqual(self.mgc.last_full_s, 1.0)        # the time is kept anyway

    def test_a_generation_by_threshold_logs_nothing(self):
        self.gc.counts = [701, 0, 0]
        with assert_no_logs(self, tk_gc.logger, 'DEBUG'):
            self.assertTrue(self.mgc.tick())
        self.assertIsNone(self.mgc.last_full_s)

    def test_stats_keep_no_object(self):
        total, top, _took = tk_gc.MainThreadGC(gc).stats(3)
        self.assertGreater(total, 1000)
        self.assertEqual(len(top), 3)
        self.assertTrue(all(isinstance(name, str) and count > 0 for name, count in top))

if __name__ == '__main__':
    unittest.main()
