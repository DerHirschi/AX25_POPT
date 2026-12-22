"""R42 security MUSS (CLI SCHED T): the planner always brakes remote triggers (schedule/plan_brake.py), and the
brake counts in the trigger itself, not only in check_remote_trigger. Calls are free inventions (MD<n>xxx)."""
import threading
import unittest

from schedule import plan_brake as B
from schedule import planner as P
from tests.test_planner_core import Provider, _Base


class BrakeUnitTest(unittest.TestCase):
    def setUp(self):
        self.t = [1000.0]
        self.b = B.RemoteBrake(lambda: self.t[0])

    def test_rb01_gap_per_entry(self):
        self.assertEqual(self.b.take('a', 'cli:MD1XXX'), (True, '', None))
        ok, reason, retry = self.b.take('a', 'cli:MD2XXX')
        self.assertEqual((ok, reason.split(':')[0], retry), (False, 'send_brake', 600.0))
        self.assertTrue(self.b.peek('b', 'cli:MD2XXX')[0])
        self.t[0] += 600
        self.assertTrue(self.b.take('a', 'cli:MD2XXX')[0])
        self.assertEqual(self.b.denied, 1)

    def test_rb02_per_caller_and_global(self):
        for i in range(6):
            self.assertTrue(self.b.take(f'e{i}', 'cli:MD1XXX-2')[0])
        ok, reason, retry = self.b.take('e9', 'cli:md1xxx')               # same call, other SSID
        self.assertEqual((ok, '6/h' in reason, retry), (False, True, 3600.0))
        for i in range(6):
            self.assertTrue(self.b.take(f'f{i}', 'prp:MD2XXX')[0])
        ok, reason, _retry = self.b.take('g', 'mqtt:home')
        self.assertEqual((ok, '12/h' in reason), (False, True))
        self.t[0] += 3600
        self.assertTrue(self.b.take('g', 'mqtt:home')[0])

    def test_rb03_peek_counts_nothing(self):
        for _i in range(20):
            self.assertTrue(self.b.peek('a', 'cli:MD1XXX')[0])
        self.assertTrue(self.b.take('a', 'cli:MD1XXX')[0])

    def test_rb04_caller_of(self):
        self.assertEqual(B.caller_of('cli:md1xxx-15'), 'MD1XXX')
        self.assertEqual(B.caller_of('mqtt:Home'), 'MQTT:HOME')
        self.assertEqual(B.caller_of(''), ':')

    def test_rb05_make_brake(self):
        self.assertIsInstance(B.make_brake(None, time_fn), B.RemoteBrake)       # fail closed
        self.assertIs(B.make_brake(self.b, time_fn), self.b)
        with self.assertRaises(TypeError):
            B.make_brake(42, time_fn)


def time_fn():
    return 0.0


class PlannerBrakeTest(_Base):
    def setUp(self):
        super().setUp()
        self.prov.add('a')
        self.prov.add('b')
        self.pl.register(self.prov)
        self.pl.tick()

    def test_rb06_remote_trigger_is_braked_in_the_tick(self):
        """ SCHED T twice: the first sends, the second is refused - also without check_remote_trigger """
        self.assertTrue(self.pl.trigger_now('a', by='cli:MD1XXX')[0])
        self.assertEqual(len(self.prov.calls), 1)
        ok, reason = self.pl.trigger_now('a', by='cli:MD1XXX')
        self.assertEqual((ok, reason.split(':')[0]), (False, 'send_brake'))
        self.assertEqual(len(self.prov.calls), 1)
        rec = self.pl.history(eid='a')[0]
        self.assertEqual((rec['result'], rec['reason'].split(':')[0]), (P.SKIPPED, 'send_brake'))
        self.assertEqual(self.pl.check_remote_trigger('a', 'cli:MD1XXX')[0], False)
        self.assertEqual(self.pl.brake_denied(), 1)

    def test_rb07_local_is_not_braked(self):
        for _i in range(5):
            self.assertTrue(self.pl.trigger_now('a', by='gui')[0])
        self.assertTrue(self.pl.trigger_now('a', by='rule:7', origin='local')[0])
        self.assertEqual(len(self.prov.calls), 6)
        self.assertTrue(self.pl.trigger_now('a', by='cli:MD1XXX')[0])        # local runs used up nothing

    def test_rb08_from_another_thread(self):
        """ the CLI thread queues; the brake counts in the owner tick """
        out = []
        th = threading.Thread(target=lambda: out.extend([self.pl.trigger_now('a', by='cli:MD1XXX'),
                                                         self.pl.trigger_now('a', by='cli:MD1XXX')]))
        th.start()
        th.join(5)
        self.assertEqual(out, [(True, P.REASON_QUEUED)] * 2)
        self.pl.tick()
        self.assertEqual(len(self.prov.calls), 1)
        self.assertEqual([r['reason'].split(':')[0] for r in self.pl.history(eid='a')], ['send_brake', ''])

    def test_rb09_broken_brake_refuses(self):
        class Bad:
            def peek(self, eid, by):
                raise RuntimeError('x')
            take = peek
        pl = P.Planner(clock=self.clock, remote_brake=Bad())
        pl.register(Provider(self.clock, specs=list(self.prov.specs)))
        pl.tick()
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(pl.trigger_now('a', by='cli:MD1XXX'), (False, P.REASON_EXCEPTION))
        self.assertEqual(self.prov.calls, [])


class CmdRemoteTest(_Base):
    def setUp(self):
        super().setUp()
        self.pl.set_cfg({'cmd_enabled': True})
        self.prov.add('cmd:7', kind=P.KIND_CMD)
        self.prov.add('rb11')
        self.pl.register(self.prov)
        self.pl.tick()

    def test_rb10_cmd_suspend_resume_local_only(self):
        """ S1 (DEV-Security): SCHED R/S from outside never touches a CMD entry; local and other kinds do """
        self.assertEqual(self.pl.suspend('cmd:7', by='gui'), (True, ''))
        for by in ('cli:MD1XXX', 'prp:MD1XXX', 'mqtt:x'):
            self.assertEqual(self.pl.resume('cmd:7', by=by), (False, P.REASON_REMOTE_FORBIDDEN))
            self.assertEqual(self.pl.suspend('cmd:7', by=by), (False, P.REASON_REMOTE_FORBIDDEN))
        self.assertIsNotNone(self.pl.entry('cmd:7')['suspended_until'])
        self.assertEqual(self.pl.resume('cmd:7', by='gui'), (True, ''))
        self.assertEqual(self.pl.suspend('rb11', by='cli:MD1XXX'), (True, ''))
        self.assertEqual(self.pl.resume('rb11', by='cli:MD1XXX'), (True, ''))

    def test_rb11_history_shows_only_the_exception_type(self):
        """ S3: no repr of an exception (paths, values) in the history users can read """
        def bad(spec, trigger):
            raise ValueError('/home/md1xxx/secret.txt')
        self.prov.specs[-1]['action'] = bad
        self.pl.register(self.prov)
        self.pl.tick()
        with self.assertLogs('PoPT', 'ERROR'):
            self.pl.trigger_now('rb11', by='gui')       # own eid: the error log is throttled per eid
        self.assertEqual(self.pl.history(eid='rb11')[0]['reason'], 'exception: ValueError')


class CallerCleanupTest(unittest.TestCase):
    def test_rb12_no_empty_deques(self):
        t = [0.0]
        b = B.RemoteBrake(lambda: t[0])
        b.take('a', 'cli:MD1XXX')
        t[0] += 3601
        b.peek('b', 'cli:MD1XXX')
        self.assertNotIn('MD1XXX', b._callers)


if __name__ == '__main__':
    unittest.main()
