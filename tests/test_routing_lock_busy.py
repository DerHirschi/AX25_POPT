"""NETROM-50: readers outside the routing worker never wait for ever on db.lock.

Live 2026-12-20: the Tk thread waited in engine.user_rows() on a worker that held the lock;
PoPT froze. Readers now give up after a short time and get an empty/busy answer."""
import threading
import time
import unittest
import unittest.mock
from types import SimpleNamespace

from core.routing import routing_db
from core.routing.engine import RoutingEngine
from core.routing.routing_db import RoutingBusy, RoutingDB, read_lock


class _Holder:
    """Another thread holds db.lock until release()."""
    def __init__(self, lock):
        self._lock, self._go, self._done = lock, threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._run, name='LockHolder', daemon=True)
        self._thread.start()
        self._go.wait(2)

    def _run(self):
        with self._lock:
            self._go.set()
            self._done.wait(5)

    def release(self):
        self._done.set()
        self._thread.join(2)


class TestReadLock(unittest.TestCase):
    def setUp(self):
        routing_db._busy.update(count=0, warned=0.0)     # the warning is once a minute

    def test_free_lock_is_taken_and_released(self):
        db = RoutingDB()
        with read_lock(db, 't'):
            self.assertIn('owner=', repr(db.lock))
        self.assertIn('unlocked', repr(db.lock))

    def test_reentrant_in_the_owner_thread(self):
        db = RoutingDB()
        with db.lock:
            with read_lock(db, 't', 0.01):
                pass

    def test_busy_raises_after_timeout_and_warns_once(self):
        db = RoutingDB()
        holder = _Holder(db.lock)
        try:
            with self.assertLogs('PoPT', level='WARNING') as logs:
                for _ in range(3):
                    t0 = time.monotonic()
                    with self.assertRaises(RoutingBusy):
                        with read_lock(db, 'user_rows', 0.05):
                            pass
                    self.assertLess(time.monotonic() - t0, 1.0)
        finally:
            holder.release()
        self.assertEqual(len(logs.records), 1)
        self.assertIn('user_rows gave up', logs.records[0].getMessage())


class TestEngineReaders(unittest.TestCase):
    def setUp(self):
        routing_db._busy.update(count=0, warned=0.0)     # the warning is once a minute

    def _engine(self):
        eng = RoutingEngine(popt_handler=None)
        eng.enabled = True
        eng.node_call = 'MD1NOD'
        return eng

    def test_user_rows_empty_when_lock_busy(self):
        eng = self._engine()
        eng.l4 = SimpleNamespace(circuits=[])
        holder = _Holder(eng.db.lock)
        try:
            t0 = time.monotonic()
            self.assertIsNone(eng.user_rows())          # None = not read (DEV-CLI NETROM-18)
            self.assertIsNone(eng.user_rows(timeout=0))
            self.assertLess(time.monotonic() - t0, 1.0)
        finally:
            holder.release()
        self.assertEqual(eng.user_rows(timeout=0), [])  # free lock, no circuits

    def test_port_and_gui_entry_points_do_not_block(self):
        eng = self._engine()
        holder = _Holder(eng.db.lock)
        try:
            with self.assertLogs('PoPT', level='WARNING'):
                t0 = time.monotonic()
                self.assertEqual(eng.get_route_traces(), [])
                self.assertEqual(eng.get_ping_results(), [])
                self.assertIsNone(eng.ip_ping(1))            # busy, not 'no route'
                self.assertEqual(eng.route_trace('MD2NOD')[0], 0)
                self.assertIsNone(eng.l4_connect('MD1ABC', 'MD2NOD')[0])
                self.assertEqual(eng.l4_target('MD2NOD'), '')
                self.assertIsNone(eng.digi_route('MD2NOD'))
                self.assertLess(time.monotonic() - t0, 8.0)
        finally:
            holder.release()

    def test_run_locked_now_or_queued_for_the_worker(self):
        eng = self._engine()
        done = []
        self.assertTrue(eng.run_locked(lambda: done.append('now'), 'admin'))
        holder = _Holder(eng.db.lock)
        try:
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertFalse(eng.run_locked(lambda: done.append('later'), 'admin'))
        finally:
            holder.release()
        self.assertEqual(done, ['now'])
        event = eng._q.get_nowait()
        self.assertEqual(event[0], 'call')
        eng._handle(event)                              # worker runs it once the lock is free
        self.assertEqual(done, ['now', 'later'])

    def test_admin_changes_keep_their_order(self):
        """Review NETROM-56: A queued while busy, B with a free lock must not overtake A."""
        eng = self._engine()
        done = []
        holder = _Holder(eng.db.lock)
        try:
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertFalse(eng.run_locked(lambda: done.append('A'), 'admin'))
        finally:
            holder.release()
        self.assertFalse(eng.run_locked(lambda: done.append('B'), 'admin'))    # lock free, A still waits
        self.assertEqual(done, [])
        while not eng._q.empty():
            eng._handle(eng._q.get_nowait())
        self.assertEqual(done, ['A', 'B'])
        self.assertEqual(eng._calls_waiting, 0)
        self.assertTrue(eng.run_locked(lambda: done.append('C'), 'admin'))     # queue empty: at once again
        self.assertEqual(done, ['A', 'B', 'C'])

    def test_failing_queued_change_does_not_block_later_ones(self):
        eng = self._engine()
        eng._calls_waiting = 1
        eng._q.put(('call', lambda: 1 / 0))
        with self.assertRaises(ZeroDivisionError):
            eng._handle(eng._q.get_nowait())
        self.assertEqual(eng._calls_waiting, 0)

    def test_stop_does_not_hang_on_a_held_lock(self):
        eng = self._engine()
        stopped = []
        eng.ip = SimpleNamespace(stop=lambda: stopped.append(1))
        holder = _Holder(eng.db.lock)
        try:
            with unittest.mock.patch('core.routing.engine.STOP_WAIT', 0.1), \
                    self.assertLogs('PoPT', level='ERROR'):
                eng.stop()
        finally:
            holder.release()
        self.assertEqual(stopped, [1])                  # kernel interface released anyway


class TestCliBusy(unittest.TestCase):
    def test_cli_command_answers_busy(self):
        from cli.cli_commands.cli_cmd_routing import BUSY_TEXT, CliCmdRouting, busy_safe

        @busy_safe
        class _Cmd(CliCmdRouting):
            def __init__(self):
                pass

            def cmd_links(self):
                raise RoutingBusy('cli')

            def cron(self):
                raise RoutingBusy('cli')
        self.assertEqual(_Cmd().cmd_links(), BUSY_TEXT)
        self.assertEqual(_Cmd().cron(), '')


if __name__ == '__main__':
    unittest.main()
