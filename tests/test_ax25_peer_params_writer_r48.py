"""
R48 (KOORDINATION>AX25-74, U3 run TESTBBS>KOORDINATION-108): PoPTCoreTasker._peer_params_task took up to 2.26 s and
up to 11 tasks were skipped after it. drain() checks its time budget between records, but one put_link waiting for
the DB lock holds it. Now a writer thread writes the outbox; the task returns at once while it runs, and drains as
before when it does not (thread not started or ended). Calls invented (MD<n>xxx).
"""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import peer_params as pp

ROUND_MAX_S = 0.05          # a core tasker round may spend at most this in the task


class _SlowStore:
    """ a store whose put_link waits like a locked DB """

    def __init__(self, wait_s=0.4):
        self.wait_s = wait_s
        self.recs = []
        self.closed = False
        self.threads = set()

    def put_link(self, rec):
        self.threads.add(threading.current_thread().name)
        time.sleep(self.wait_s)
        self.recs.append(rec)
        return rec


def _tasker(store):
    from core.core_tasker import PoPTCoreTasker as CoreTasker
    tasker = CoreTasker.__new__(CoreTasker)
    tasker._popt_handler = SimpleNamespace(get_peer_params=lambda: store)
    return tasker


def _wait(cond, max_s=5.0):
    end = time.monotonic() + max_s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class _Base(unittest.TestCase):
    def setUp(self):
        pp._OUTBOX.clear()
        self.addCleanup(pp._OUTBOX.clear)
        self.addCleanup(pp.stop_writer)
        patcher = mock.patch.object(pp, 'enabled', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)


class TestTaskerRound(_Base):
    def test_round_short_while_the_db_is_slow(self):
        store = _SlowStore()
        writer = pp.start_writer(lambda: store)
        writer._interval = 0.05
        for i in range(3):
            pp.submit({'call': f'MD2AA{i}'})
        tasker = _tasker(store)
        t0 = time.monotonic()
        tasker._peer_params_task()
        self.assertLess(time.monotonic() - t0, ROUND_MAX_S)
        self.assertTrue(_wait(lambda: len(store.recs) == 3), store.recs)
        self.assertEqual(store.threads, {'PeerParamsWriter'})       # never in the tasker's thread
        self.assertEqual(pp.pending(), 0)

    def test_without_writer_the_tasker_drains_as_before(self):
        store = _SlowStore(wait_s=0.0)
        pp.submit({'call': 'MD2AAA'})
        _tasker(store)._peer_params_task()
        self.assertEqual(len(store.recs), 1)

    def test_writer_ended_the_tasker_takes_over(self):
        store = _SlowStore(wait_s=0.0)
        pp.start_writer(lambda: store)
        pp._WRITER[0].stop()                        # the thread is gone (as if it had ended)
        self.assertFalse(pp.writer_running())
        pp.submit({'call': 'MD2AAA'})
        _tasker(store)._peer_params_task()
        self.assertEqual(len(store.recs), 1)


class TestWriter(_Base):
    def test_round_writes_the_whole_outbox_in_portions(self):
        store = _SlowStore(wait_s=0.0)
        writer = pp.PeerParamsWriter(lambda: store)
        for i in range(pp.DRAIN_MAX * 2 + 3):
            pp.submit({'call': f'MD2B{i:02d}'[:9]})
        self.assertEqual(writer.round(), pp.DRAIN_MAX * 2 + 3)
        self.assertEqual(pp.pending(), 0)

    def test_without_store_dropped_as_before(self):
        writer = pp.PeerParamsWriter(lambda: None)
        pp.submit({'call': 'MD2AAA'})
        self.assertEqual(writer.round(), 1)
        self.assertEqual(pp.pending(), 0)

    def test_stop_ends_the_thread_rest_waits(self):
        store = _SlowStore(wait_s=0.2)
        writer = pp.start_writer(lambda: store)
        writer._interval = 0.02
        for i in range(10):
            pp.submit({'call': f'MD2C{i}'})
        self.assertTrue(_wait(lambda: len(store.recs) >= 1))
        pp.stop_writer(timeout=2.0)
        self.assertFalse(writer.running)
        self.assertGreater(pp.pending(), 0)         # one last portion at most (0.2 s budget), the rest waits
        self.assertFalse(pp.writer_running())

    def test_a_failing_round_does_not_end_the_thread(self):
        calls = []

        def get_store():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('broken store getter')
            return _SlowStore(wait_s=0.0)
        writer = pp.start_writer(get_store)
        writer._interval = 0.02
        with self.assertLogs('PoPT', 'ERROR'):
            pp.submit({'call': 'MD2AAA'})
            self.assertTrue(_wait(lambda: len(calls) >= 1))
            time.sleep(0.05)
        pp.submit({'call': 'MD2AAB'})
        self.assertTrue(_wait(lambda: pp.pending() == 0))
        self.assertTrue(writer.running)


def _writer_threads():
    return [t for t in threading.enumerate() if t.name == 'PeerParamsWriter' and t.is_alive()]


class TestH48Core5(_Base):
    """ Testwache H48-CORE-5 (TESTWACHE>AX25-23; first two tests from DEV-Testwache tests_r48/
        test_proto_hunt48_core_peer_writer.py): one writer only; the last portion at stop; a writer still busy
        after the stop's timeout stays registered """

    def test_second_start_leaves_no_second_thread(self):
        store = _SlowStore(wait_s=0.0)
        before = len(_writer_threads())
        first = pp.start_writer(lambda: store)
        second = pp.start_writer(lambda: store)
        self.assertIs(second, first)
        self.assertEqual(len(_writer_threads()) - before, 1, 'two writer threads after two starts')

    def test_stop_after_double_start_ends_every_writer(self):
        store = _SlowStore(wait_s=0.0)
        before = len(_writer_threads())
        pp.start_writer(lambda: store)
        pp.start_writer(lambda: store)
        pp.stop_writer(timeout=2.0)
        self.assertFalse(pp.writer_running())
        self.assertTrue(_wait(lambda: len(_writer_threads()) == before, 1.5))

    def test_stop_writes_the_last_portion(self):
        store = _SlowStore(wait_s=0.0)
        writer = pp.start_writer(lambda: store)
        writer._interval = 60.0                     # no round before the stop
        for i in range(3):
            pp.submit({'call': f'MD2D{i}'})
        pp.stop_writer(timeout=2.0)
        self.assertEqual(len(store.recs), 3)
        self.assertEqual(store.threads, {'PeerParamsWriter'})

    def test_busy_after_the_timeout_stays_registered(self):
        store = _SlowStore(wait_s=0.6)
        writer = pp.start_writer(lambda: store)
        writer._interval = 0.02
        pp.submit({'call': 'MD2EEE'})
        self.assertTrue(_wait(lambda: bool(store.threads)))      # writing now
        with self.assertLogs('PoPT', 'WARNING'):
            pp.stop_writer(timeout=0.05)
        self.assertTrue(pp.writer_running())        # the tasker must not write next to it
        pp.submit({'call': 'MD2EEF'})
        _tasker(store)._peer_params_task()
        self.assertEqual(pp.pending(), 1)           # the tasker left it alone
        self.assertTrue(_wait(lambda: not pp.writer_running()))
        pp.stop_writer(timeout=2.0)                 # ended: unregistered
        self.assertIsNone(pp._WRITER[0])


class TestExitFlush(_Base):
    """ R49 (Testwache R48 design note b, AX25>USERDB-3): at PoPT exit the writer empties the outbox, bounded """

    def test_flush_writes_the_whole_outbox(self):
        store = _SlowStore(wait_s=0.0)
        writer = pp.start_writer(lambda: store)
        writer._interval = 60.0
        for i in range(pp.DRAIN_MAX * 2 + 5):
            pp.submit({'call': 'MD2F%02d' % (i % 100)})
        pp.stop_writer(timeout=3.0, flush_s=2.0)
        self.assertEqual(pp.pending(), 0)
        self.assertEqual(len(store.recs), pp.DRAIN_MAX * 2 + 5)

    def test_flush_ends_at_its_time_with_a_warning(self):
        store = _SlowStore(wait_s=0.1)
        writer = pp.start_writer(lambda: store)
        writer._interval = 60.0
        for i in range(30):
            pp.submit({'call': 'MD2G%02d' % i})
        t0 = time.monotonic()
        with self.assertLogs('PoPT', 'WARNING') as logs:
            pp.stop_writer(timeout=3.0, flush_s=0.5)
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertGreater(pp.pending(), 0)
        self.assertTrue(any('not written at exit' in line for line in logs.output), logs.output)


class TestCoreExitOrder(unittest.TestCase):
    """ R49: ports close -> writer stops with flush -> store closes -> save -> database """

    def test_order_in_close_popt(self):
        import types
        from core import popt_core as pc
        from test_core_stop_on_errors import _stand_in
        calls = []
        core = _stand_in(calls)
        core._routing_engine = types.SimpleNamespace(stop=lambda: calls.append('routing'))
        core._peer_params_writer = object()
        core._peer_params = 'STORE'
        patches = [mock.patch.object(pc, 'shutdown_ext_process', lambda *a, **kw: calls.append('ext')),
                   mock.patch.object(pc, 'uninstall_security', lambda: None),
                   mock.patch.object(pc.POPT_CFG, 'close_saves', lambda timeout=10: calls.append('cfg')),
                   mock.patch.object(pc, 'stop_peer_params_writer',
                                     lambda timeout=0, flush_s=0: calls.append(('pp writer', flush_s))),
                   mock.patch.object(pc, 'close_peer_params', lambda store: calls.append(('pp store', store)))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        core.close_popt()
        names = [c[0] if isinstance(c, tuple) else c for c in calls]
        self.assertIn(('pp writer', pp.EXIT_FLUSH_S), calls)
        self.assertIn(('pp store', 'STORE'), calls)
        order = [names.index(n) for n in ('services', 'ports', 'pp writer', 'pp store', 'save', 'database')]
        self.assertEqual(order, sorted(order), names)


if __name__ == '__main__':
    unittest.main()
