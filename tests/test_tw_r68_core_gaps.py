"""
Testwache R68 (KOORDINATION, test gaps from DEV-Core's review; fixes by DEV-Core): tests against the behaviour.
(1) a command with result over origin net (admin) gives its result in job_done (fern_gui.md 5.2: result=True);
(2) the core shuts down (job runner stopped) while a call_async waits: exactly one done(False, ...), none later;
(3) routing stability active, report_min_s 1800, 25 minutes of slightly better reports each minute from an
    unsecured neighbour: the route must stay alive (a report not stored as improvement still says the way lives;
    ROUTE_TIMEOUT 21 min).
Calls made up: MD2NBA neighbour, MD4DST destination, MD5ADM net account.
"""
import cli  # noqa: F401
import time
import unittest
from unittest import mock

from core.routing import routing_db

from core.ui_port import LocalClient, commands
from core.ui_port.clients import registry
from core.ui_port.commands import COMMANDS, command
from test_ui_port_s2_facade import fake_core

CMD = 'tw_r68gap.res'
SLOW = 'tw_r68gap.never'
BUSY = 'tw_r68gap.busy'
import threading
GATE = threading.Event()


def setUpModule():
    command(CMD, role='admin', local_only=False, result=True, args={'n': int})(lambda core, n: {'twice': 2 * n})
    command(SLOW, role='viewer', local_only=False, args={})(lambda core: None)
    command(BUSY, role='viewer', local_only=False, args={})(lambda core: GATE.wait(3))


def tearDownModule():
    COMMANDS.pop(CMD, None)
    COMMANDS.pop(SLOW, None)
    COMMANDS.pop(BUSY, None)
    GATE.set()


class TestNetCommandResult(unittest.TestCase):
    def run_origin(self, origin):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        got = []
        pub = core.ui_events.publish

        def spy(kind, /, **f):
            if kind == 'job_done':
                got.append(f)
            return pub(kind, **f)
        core.ui_events.publish = spy
        rec = registry(core).register(origin, 'admin', account='MD5ADM') if origin == 'net' else \
            registry(core).register(origin, 'admin')
        job = commands.dispatch(core, origin, 'admin', CMD, {'n': 21}, client=rec.id)
        end = time.monotonic() + 5
        while time.monotonic() < end and not any(g.get('id') == job for g in got):
            core.ui_jobs.run_fast()
            time.sleep(0.005)
        mine = [g for g in got if g.get('id') == job]
        self.assertEqual(len(mine), 1)
        return mine[0]

    def test_net_admin_result_in_job_done(self):
        e = self.run_origin('net')
        self.assertTrue(e['ok'], e)
        self.assertEqual(e.get('result'), {'twice': 42}, 'net: the result of a result=True command is lost')

    def test_baseline_local(self):
        self.assertEqual(self.run_origin('local').get('result'), {'twice': 42})


class TestShutdownWhileCallWaits(unittest.TestCase):
    def test_running_at_shutdown_one_done(self):
        """ the command runs when the core stops; it ends after: still exactly one done """
        GATE.clear()
        core = fake_core()
        c = LocalClient(core)
        got = []
        c.call_async(BUSY, {}, done=lambda ok, err, res: got.append((ok, err, res)))
        th = threading.Thread(target=core.ui_jobs.run_fast, daemon=True)
        th.start()
        time.sleep(0.2)
        core.ui_jobs.stop(0.1)
        for _ in range(30):
            c.poll()
            time.sleep(0.01)
        GATE.set()
        th.join(3)
        for _ in range(30):
            c.poll()
            time.sleep(0.01)
        c.close()
        c.poll()
        self.assertEqual(len(got), 1, f'dones: {got}')

    def test_exactly_one_done_false(self):
        core = fake_core()
        c = LocalClient(core)
        got = []
        t = c.call_async(SLOW, {}, done=lambda ok, err, res: got.append((ok, err, res)))
        self.assertGreater(t, 0)
        core.ui_jobs.stop(2.0)                      # shutdown: the job never runs
        end = time.monotonic() + 3
        while time.monotonic() < end and not got:
            c.poll()
            time.sleep(0.01)
        for _ in range(20):
            c.poll()
            time.sleep(0.01)
        c.close()
        c.poll()
        self.assertEqual(len(got), 1, f'done after shutdown: {got}')
        self.assertFalse(got[0][0])
        self.assertIsNone(got[0][2])


try:
    from tests.test_proto_routing_stability_cd_tw import Base as _StabBase, RUN as _STAB, WHY as _WHY, LINK
except Exception:                                   # noqa: BLE001
    _StabBase, _STAB, _WHY, LINK = unittest.TestCase, False, 'stability tests not importable', 10


@unittest.skipUnless(_STAB, _WHY)
class TestSlowlyBetterRouteStaysAlive(_StabBase):
    def slowly_better(self, report_min_s, minutes):
        self.cfg(report_min_s=report_min_s)
        self.rp.peer('MD2NBA').secured = False
        self.rep('MD2NBA', 'MD4DST', 500)
        self.assertEqual(self.best(), 'MD2NBA')
        db = self.rp.e.db
        gone = []
        for minute in range(1, minutes + 1):
            self.clock += 60
            self.rep('MD2NBA', 'MD4DST', 500 - minute)       # one unit better every minute
            db.minute_tick(30)
            db.stability.minute()
            if self.best() != 'MD2NBA':
                gone.append(minute)
        self.assertEqual(gone, [], 'the way reported every minute timed out (minutes without it)')

    def test_1800_25_min_route_timeout_21(self):
        """ the route lifetime without THENETMOD (21 min): a report every minute, smoothing never stores one """
        with mock.patch.object(routing_db, 'ROUTE_TIMEOUT', 21):
            self.slowly_better(1800, 25)

    def test_3600_70_min_this_build(self):
        """ this build (THENETMOD, OBC_INI 60 min): report_min_s at its top 3600 """
        self.slowly_better(3600, 70)

    def test_baseline_steady_reports_stay(self):
        self.cfg(report_min_s=1800)
        self.rp.peer('MD2NBA').secured = False
        self.rep('MD2NBA', 'MD4DST', 500)
        db = self.rp.e.db
        for _ in range(25):
            self.clock += 60
            self.rep('MD2NBA', 'MD4DST', 500)
            db.minute_tick(30)
            db.stability.minute()
        self.assertEqual(self.best(), 'MD2NBA')


if __name__ == '__main__':
    unittest.main()
