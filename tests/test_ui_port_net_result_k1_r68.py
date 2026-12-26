"""R68 review K1 (DEV-Core, KOORDINATION): commands._net_guard dropped the return value - a command with a result
(command(result=True)) called by a network client answered result None. Now the net job_done carries the result
like a local one; the net error text stays the plain one (S1).
Counter check: on the old commands.py test_net_command_result_in_job_done and test_same_as_local fail."""
import time
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port.client import LocalClient, NetSession
from core.ui_port.commands import COMMANDS, command
from core.ui_port.commands import NET_ERROR
from test_ui_port_s2_facade import Rec, fake_core, tasker_round

NAME = 'test_k1.result'
FAIL = 'test_k1.fail'


class TestNetCommandResult(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(COMMANDS)
        patch.start()
        self.addCleanup(patch.stop)
        command(NAME, role='operator', local_only=False, result=True, args={'n': int})(
            lambda core, n: {'n': n, 'rows': [[1, 'MD2ABC']]})
        command(FAIL, role='operator', local_only=False, result=True)(
            lambda core: (_ for _ in ()).throw(KeyError('/secret/path')))
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def done_of(self, client, name, **args):
        rec = Rec()
        sub = client.subscribe(rec, kinds={'job_done'})
        job_id = client.call(name, **args)
        self.assertGreater(job_id, 0)
        end = time.monotonic() + 5
        while time.monotonic() < end:
            tasker_round(self.core)
            sub.drain()
            got = [f for k, f in rec.got if k == 'job_done' and f.get('id') == job_id]
            if got:
                return got[0]
            time.sleep(0.01)
        self.fail('no job_done')

    def test_net_command_result_in_job_done(self):
        done = self.done_of(NetSession(self.core, 'operator'), NAME, n=7)
        self.assertTrue(done['ok'])
        self.assertEqual(done['result'], {'n': 7, 'rows': [[1, 'MD2ABC']]})

    def test_same_as_local(self):
        net = self.done_of(NetSession(self.core, 'operator'), NAME, n=3)
        loc = self.done_of(LocalClient(self.core, role='operator'), NAME, n=3)
        self.assertEqual((net['ok'], net['result']), (loc['ok'], loc['result']))

    def test_net_error_text_unchanged(self):
        """ S1 stays: a network client learns that it failed, not why """
        done = self.done_of(NetSession(self.core, 'operator'), FAIL)
        self.assertFalse(done['ok'])
        self.assertEqual(done['error'], NET_ERROR)
        self.assertNotIn('secret', str(done))


if __name__ == '__main__':
    unittest.main()
