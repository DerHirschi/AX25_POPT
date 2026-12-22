"""GUI-103: global switch 'pause planner' (emergency brake): Planner.pause_all / resume_all / is_paused_all."""
import threading
import unittest

from schedule import planner as P
from tests.test_planner_core import T0, _Base


class PauseAllTest(_Base):
    def setUp(self):
        super().setUp()
        self.prov.add('a')
        self.pl.register(self.prov)

    def test_pa01_due_runs_are_skipped_while_paused(self):
        self.assertFalse(self.pl.is_paused_all())
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.pl.pause_all('gui'), (True, ''))
        self.assertTrue(self.pl.is_paused_all())
        self.assertEqual(self.pl.paused_by(), 'gui')
        self.run_until(T0 + 610)
        self.assertEqual(self.prov.calls, [])
        rec = self.pl.history(eid='a')[0]
        self.assertEqual((rec['result'], rec['reason']), (P.SKIPPED, P.REASON_PAUSED))
        with self.assertLogs('PoPT', 'WARNING'):
            self.pl.resume_all('gui')
        self.assertFalse(self.pl.is_paused_all())
        self.run_until(T0 + 1210)
        self.assertEqual(len(self.prov.calls), 1)

    def test_pa02_triggers_refused_and_remote_cannot_switch(self):
        self.pl.tick()
        with self.assertLogs('PoPT', 'WARNING'):
            self.pl.pause_all('gui')
        self.assertEqual(self.pl.trigger_now('a', by='gui'), (False, P.REASON_PAUSED))
        self.assertEqual(self.pl.check_remote_trigger('a', 'cli:MD1XXX')[:2], (False, P.REASON_PAUSED))
        self.assertEqual(self.pl.resume_all('prp:MD1XXX'), (False, P.REASON_REMOTE_FORBIDDEN))
        self.assertTrue(self.pl.is_paused_all())
        self.assertEqual(self.prov.calls, [])

    def test_pa03_idempotent_and_any_thread(self):
        gen = self.pl.generation()
        th = threading.Thread(target=lambda: (self.pl.pause_all('gui'), self.pl.pause_all('gui')))
        with self.assertLogs('PoPT', 'WARNING') as cm:
            th.start()
            th.join(5)
        self.assertEqual(len(cm.records), 1)
        self.assertEqual(self.pl.generation(), gen + 1)
        self.assertEqual(self.pl.pause_all('mqtt:x'), (True, ''))                # pausing is the safe way (CLI-10)

    def test_pa05_remote_pause_and_cli_resume(self):
        """ CLI>SCHEDULER-10 / SECURITY>SCHEDULER-3: a SYS sysop over the CLI may pause and resume; PRP, MQTT and
        other origins may pause (safe way) but never resume """
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.pl.pause_all('cli:MD1XXX'), (True, ''))
        self.assertEqual(self.pl.paused_by(), 'cli:MD1XXX')
        for by in ('prp:MD1XXX', 'mqtt:x', 'web:MD1XXX', 'import', '', 'rule:7'):
            self.assertEqual(self.pl.resume_all(by), (False, P.REASON_REMOTE_FORBIDDEN), by)
        self.assertTrue(self.pl.is_paused_all())
        with self.assertLogs('PoPT', 'WARNING') as cm:
            self.assertEqual(self.pl.resume_all('cli:MD2XXX'), (True, ''))
        self.assertIn('cli:MD2XXX', cm.output[0])
        self.assertFalse(self.pl.is_paused_all())

    def test_pa06_resume_keeps_suspensions_and_no_burst(self):
        """ SECURITY>SCHEDULER-3 (2): resume only lifts the pause; a suspended entry stays held, no catch-up """
        self.prov.add('b')
        self.pl.register(self.prov)
        self.pl.tick()
        self.pl.suspend('b')
        with self.assertLogs('PoPT', 'WARNING'):
            self.pl.pause_all('gui')
            self.run_until(T0 + 3 * 610)
            self.pl.resume_all('cli:MD1XXX')
        self.pl.tick()
        self.assertEqual(self.prov.calls, [])                    # no burst of the held runs
        self.assertIsNotNone(self.pl.entry('b')['suspended_until'])

    def test_pa04_new_planner_is_not_paused(self):
        """ the pause ends with a restart """
        self.assertFalse(P.Planner().is_paused_all())


if __name__ == '__main__':
    unittest.main()
