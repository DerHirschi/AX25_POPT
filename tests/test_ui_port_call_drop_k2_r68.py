"""R68 review K2 (DEV-Core, KOORDINATION): a command job dropped unrun at shutdown (JobRunner.stop) gave its
call_async ticket no end until the client closed (and it counted against MAX_OPEN_CALLS); now on_drop ends it with
done(False, 'not run (shutdown)'), as a query's ticket.
Counter check: on the old commands.py test_dropped_at_shutdown_ends fails."""
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port.client import LocalClient
from core.ui_port.commands import COMMANDS, command
from log_assert import assert_no_logs
from test_ui_port_s2_facade import fake_core, tasker_round

NAME = 'test_k2.cmd'


class Done:
    def __init__(self):
        self.got = []

    def __call__(self, ok, error, result):
        self.got.append((ok, error, result))


class TestCallAsyncDroppedAtShutdown(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(COMMANDS)
        patch.start()
        self.addCleanup(patch.stop)
        self.ran = []
        command(NAME, role='viewer', local_only=False, key='n', args={'n': int})(lambda core, n: self.ran.append(n))
        self.core = fake_core()

    def test_dropped_at_shutdown_ends(self):
        client = LocalClient(self.core)
        rec = Done()
        ticket = client.call_async(NAME, {'n': 1}, done=rec)
        self.assertGreater(ticket, 0)
        self.core.ui_jobs.stop(1.0)                 # the fast job never ran: dropped
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertEqual(client.poll(), 1)
        self.assertEqual(rec.got, [(False, 'not run (shutdown)', None)])
        self.assertEqual(self.ran, [])
        self.assertEqual(client.poll(), 0)          # exactly once
        client.close()
        self.assertEqual(len(rec.got), 1)           # close() gives no second end

    def test_ran_job_not_ended_twice(self):
        client = LocalClient(self.core)
        rec = Done()
        client.call_async(NAME, {'n': 2}, done=rec)
        tasker_round(self.core)
        self.core.ui_jobs.stop(1.0)
        client.poll()
        self.assertEqual(rec.got, [(True, '', None)])


if __name__ == '__main__':
    unittest.main()
