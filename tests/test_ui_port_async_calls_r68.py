"""
R68 GUI waiting points (KOORDINATION, GUI>CORE-25): fern_gui.md 5.1b snapshot_versions and 5.2b call_async on
LocalClient (the NetClient is S4, DEV-GUI). Inventions only.
"""
import threading
import time
import unittest
from unittest import mock

from core.ui_port import LocalClient, commands, queries
from core.ui_port.client import CALL_TICKET_BASE
from core.ui_port.clients import MAX_OPEN_CALLS
from core.ui_port.commands import COMMANDS, command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import SNAPSHOTS, snapshot
from test_ui_port_s2_facade import fake_core

CMD_OK = 'test_r68.async_ok'
CMD_RES = 'test_r68.async_res'
CMD_FAIL = 'test_r68.async_fail'
CMD_OP = 'test_r68.async_admin'
CMD_LOCAL = 'test_r68.async_local'
CMD_GATE = 'test_r68.async_gate'
SNAP_A = 'test_r68.snap_a'
SNAP_LOCAL = 'test_r68.snap_local'
SNAP_ADMIN = 'test_r68.snap_admin'
RAN = []
GATE = threading.Event()


def setUpModule():
    command(CMD_OK, role='viewer', local_only=False, key='n', args={'n': int})(lambda core, n: RAN.append(n))
    command(CMD_RES, role='viewer', local_only=False, result=True, args={'n': int})(lambda core, n: {'n': n})
    command(CMD_FAIL, role='viewer', local_only=False)(lambda core: (_ for _ in ()).throw(JobFailed('nope')))
    command(CMD_OP, role='admin', local_only=False)(lambda core: None)
    command(CMD_LOCAL, role='viewer', local_only=True)(lambda core: None)
    command(CMD_GATE, role='viewer', local_only=False, key='n', args={'n': int})(
        lambda core, n: (GATE.wait(5), RAN.append(n)))
    snapshot(SNAP_A, role='viewer', local_only=False)(lambda core: {'a': 1})
    snapshot(SNAP_LOCAL, role='viewer', local_only=True)(lambda core: 1)
    snapshot(SNAP_ADMIN, role='admin', local_only=False)(lambda core: 1)


def tearDownModule():
    for n in (CMD_OK, CMD_RES, CMD_FAIL, CMD_OP, CMD_LOCAL, CMD_GATE):
        COMMANDS.pop(n, None)
    for n in (SNAP_A, SNAP_LOCAL, SNAP_ADMIN):
        SNAPSHOTS.pop(n, None)
        queries.QUERIES.pop(n, None)
    GATE.set()


class Rec:
    def __init__(self):
        self.got, self.threads = [], []

    def __call__(self, ok, error, result):
        self.got.append((ok, error, result))
        self.threads.append(threading.current_thread().name)


class _Snaps:
    def __init__(self, table):
        self.table = table

    def get(self, name):
        if name == 'boom':
            raise RuntimeError('x')
        return self.table.get(name, (0, None))


class TestSnapshotVersions(unittest.TestCase):
    def core(self):
        core = fake_core()
        core.ui_snapshots = _Snaps({SNAP_A: (7, {}), SNAP_LOCAL: (3, 1), SNAP_ADMIN: (2, 1)})
        return core

    def test_local_admin_sees_all_it_may(self):
        core = self.core()
        c = LocalClient(core)
        self.addCleanup(c.close)
        self.assertEqual(c.snapshot_versions([SNAP_A, SNAP_LOCAL, SNAP_ADMIN, 'no.such', CMD_OK]),
                         {SNAP_A: 7, SNAP_LOCAL: 3, SNAP_ADMIN: 2})
        self.assertEqual(c.snapshot_versions([SNAP_A]), {SNAP_A: c.snapshot_version(SNAP_A)})

    def test_net_viewer_misses_local_only_and_higher(self):
        core = self.core()
        self.assertEqual(queries.snapshot_versions(core, 'net', 'viewer', [SNAP_A, SNAP_LOCAL, SNAP_ADMIN]),
                         {SNAP_A: 7})
        self.assertEqual(queries.snapshot_versions(core, 'net', 'operator', [SNAP_LOCAL, SNAP_ADMIN]), {})
        # S4 core_only: local_only is open to a network admin but for net_admin's table
        self.assertEqual(queries.snapshot_versions(core, 'net', 'admin', [SNAP_LOCAL, SNAP_ADMIN]),
                         {SNAP_LOCAL: 3, SNAP_ADMIN: 2})

    def test_unbuilt_is_0_and_a_raising_read_left_out(self):
        core = self.core()
        core.ui_snapshots = _Snaps({})
        self.assertEqual(queries.snapshot_versions(core, 'local', 'admin', [SNAP_A]), {SNAP_A: 0})
        SNAPSHOTS['boom'] = SNAPSHOTS[SNAP_A]
        self.addCleanup(SNAPSHOTS.pop, 'boom', None)
        self.assertEqual(queries.snapshot_versions(core, 'local', 'admin', ['boom', SNAP_A]), {SNAP_A: 0})

    def test_bad_names(self):
        core = self.core()
        for bad in (SNAP_A, [SNAP_A] * (queries.SNAP_NAMES_MAX + 1), [1], None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                queries.snapshot_versions(core, 'local', 'admin', bad)
        self.assertEqual(len(queries.snapshot_versions(core, 'local', 'admin', [SNAP_A] * queries.SNAP_NAMES_MAX)),
                         1)


class TestCallAsyncLocal(unittest.TestCase):
    def setUp(self):
        GATE.set()
        RAN.clear()
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.c = LocalClient(self.core)
        self.addCleanup(self.c.close)

    def drive(self, until, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.core.ui_jobs.run_fast()
            self.c.poll()
            if until():
                return True
            time.sleep(0.005)
        return False

    def test_done_once_only_inside_poll(self):
        r = Rec()
        t = self.c.call_async(CMD_OK, {'n': 1}, r)
        self.assertGreaterEqual(t, CALL_TICKET_BASE)
        self.core.ui_jobs.run_fast()
        time.sleep(0.02)
        self.assertEqual((RAN, r.got), ([1], []), 'ran, but done only in poll')
        th = threading.Thread(target=self.c.poll, name='tk-thread')
        th.start()
        th.join(2)
        self.assertEqual(r.got, [(True, '', None)])
        self.assertEqual(r.threads, ['tk-thread'])
        self.c.poll()
        self.assertEqual(len(r.got), 1)

    def test_result_and_failure(self):
        r1, r2 = Rec(), Rec()
        self.c.call_async(CMD_RES, {'n': 4}, r1)
        self.c.call_async(CMD_FAIL, None, r2)
        self.assertTrue(self.drive(lambda: r1.got and r2.got))
        self.assertEqual(r1.got, [(True, '', {'n': 4})])
        self.assertEqual(r2.got, [(False, 'nope', None)])

    def test_refused_at_once_ticket_0_no_done(self):
        r = Rec()
        viewer = LocalClient(self.core, role='viewer')
        self.addCleanup(viewer.close)
        for c, name, args in ((self.c, 'no.such', None), (self.c, CMD_OK, {'n': 'x'}), (viewer, CMD_OP, None)):
            with self.subTest(name=name):
                self.assertEqual(c.call_async(name, args, r), 0)
        self.drive(lambda: False, timeout=0.1)
        self.assertEqual(r.got, [])

    def test_order_of_one_client(self):
        r = Rec()
        for n in range(5):
            self.c.call_async(CMD_OK, {'n': n}, r)
        self.assertTrue(self.drive(lambda: len(r.got) == 5))
        self.assertEqual(RAN, [0, 1, 2, 3, 4])

    def test_done_none_fire_and_forget(self):
        t = self.c.call_async(CMD_OK, {'n': 3})
        self.assertTrue(t)
        self.assertTrue(self.drive(lambda: RAN))
        self.c.poll()
        self.assertEqual(RAN, [3])

    def test_same_job_name_while_waiting_refused_as_call(self):
        """ the job-name rule of call (5.2): the same command and key while the first waits: ticket 0 """
        r = Rec()
        self.assertTrue(self.c.call_async(CMD_OK, {'n': 1}, r))
        self.assertEqual(self.c.call_async(CMD_OK, {'n': 1}, r), 0)
        self.assertTrue(self.drive(lambda: r.got))
        self.assertTrue(self.c.call_async(CMD_OK, {'n': 1}, r))        # after its end: again

    def test_cancel_never_withdraws(self):
        r = Rec()
        t = self.c.call_async(CMD_OK, {'n': 9}, r)
        self.c.cancel(t)
        self.drive(lambda: RAN, timeout=2)
        self.c.poll()
        self.assertEqual((RAN, r.got), ([9], []))

    def test_cancel_owner_and_query_ticket_space(self):
        r = Rec()
        t = self.c.call_async(CMD_OK, {'n': 1}, r, owner='win3')
        self.c.cancel(t - CALL_TICKET_BASE)         # a query ticket number: not this call
        self.c.cancel_owner('win3')
        self.drive(lambda: RAN, timeout=2)
        self.c.poll()
        self.assertEqual(r.got, [])

    def test_limit(self):
        """ the client's own limit (the core's job queue may refuse earlier: also ticket 0) """
        self.assertEqual(MAX_OPEN_CALLS, {'local': 64, 'net': 8})
        with mock.patch.dict(MAX_OPEN_CALLS, {'local': 2}):
            c = LocalClient(self.core)
        self.addCleanup(c.close)
        r = Rec()
        tickets = [c.call_async(CMD_OK, {'n': n}, r) for n in range(3)]
        self.assertTrue(all(tickets[:2]))
        self.assertEqual(tickets[2], 0)
        self.assertTrue(self.drive(lambda: (c.poll(), len(r.got) == 2)[1]))
        self.assertTrue(c.call_async(CMD_OK, {'n': 7}, r))      # room again after the ends

    def test_close_ends_every_open_one(self):
        GATE.clear()
        self.addCleanup(GATE.set)
        r = Rec()
        self.c.call_async(CMD_GATE, {'n': 1}, r)
        self.c.close()
        self.assertEqual(r.got, [(False, 'no connection to the core', None)])
        GATE.set()
        self.core.ui_jobs.run_fast()
        self.c.poll()
        self.assertEqual(len(r.got), 1)

    def test_local_only_from_net_refused_by_dispatch(self):
        with self.assertRaises(commands.CommandRefused):
            commands.check('net', 'operator', CMD_LOCAL)       # a network admin: net_admin.py (S4)

    def test_on_end_error_never_breaks_the_job(self):
        with self.assertLogs('PoPT', 'ERROR'):
            commands.dispatch(self.core, 'local', 'admin', CMD_OK, {'n': 5}, client=self.c.client_id,
                              on_end=lambda *a: 1 / 0)
            self.drive(lambda: RAN, timeout=2)
        self.assertEqual(RAN, [5])


if __name__ == '__main__':
    unittest.main()
