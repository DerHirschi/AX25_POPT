"""
KOORDINATION (GCV-4 acceptance, class C): the wanted refusal CommandRefused ('ports held closed by --start-blocked
...') stood in the job log as ERROR with a traceback (commands._net_guard). A refusal raised inside a handler -
CommandRefused or QueryRefused - is no fault: one INFO line, the client gets the same 'Type: text'. Any other
exception stays an ERROR with its traceback.
"""
import unittest

import cli  # noqa: F401  import order of PoPT
from core.ui_port import commands, queries
from core.ui_port.commands import CommandRefused
from core.ui_port.jobs import JobFailed, JobRunner, expected_refusal
from core.ui_port.queries import QueryRefused
from log_assert import assert_no_logs


def refuse():
    raise CommandRefused('ports held closed by --start-blocked: release them only with confirm')


class WantedRefusal(unittest.TestCase):
    def test_kinds(self):
        self.assertTrue(expected_refusal(CommandRefused('x')))
        self.assertTrue(expected_refusal(QueryRefused('x')))
        self.assertFalse(expected_refusal(ValueError('x')))
        self.assertFalse(expected_refusal(KeyError('x')))

    def test_net_guard_no_error(self):
        with assert_no_logs(self, 'PoPT', 'ERROR'), self.assertRaises(JobFailed) as cm:
            commands._net_guard('net1:port.unblock_all', refuse)()
        self.assertEqual(str(cm.exception),
                         'CommandRefused: ports held closed by --start-blocked: release them only with confirm')

    def test_net_query_answer_no_error(self):
        def ask():
            raise QueryRefused('qso: channel not readable')
        with assert_no_logs(self, 'PoPT', 'ERROR'), self.assertRaisesRegex(JobFailed, '^QueryRefused: '):
            queries._answer('net', 'net1:qso', ask)

    def test_runner_info_one_line(self):
        runner = JobRunner()
        with assert_no_logs(self, 'PoPT', 'ERROR'), self.assertLogs('PoPT', 'INFO') as logs:
            runner._run('local1:port.unblock_all', refuse)
        line = [r for r in logs.records if 'refused' in r.getMessage()]
        self.assertEqual(len(line), 1)
        self.assertIsNone(line[0].exc_info)

    def test_other_errors_stay_errors(self):
        def broken():
            raise KeyError('x')
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed):
            commands._net_guard('net1:zz.broken', broken)()


if __name__ == '__main__':
    unittest.main()
