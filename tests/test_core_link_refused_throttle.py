"""R65 GUI-2 (bug hunt 162, find 1): gui/settings/core_link.call_result logged every refused command at once - a
closed UiClient (core gone, registry dropped) made the tick's notify.popup_take write 'refused: unknown client'
every second, without end. Now the refused branch is throttled per (name, reason) like the branch without a
client. Stand-ins only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cfg.log_helpers as lh
from core.ui_port.commands import CommandRefused
from gui.settings import core_link
from gui_fake_client import CoreRowsClient


class RefusedThrottleTest(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        p = mock.patch.object(lh, '_THROTTLE', lh.Throttle(60.0, clock=lambda: self.now[0]))
        p.start()
        self.addCleanup(p.stop)
        self.client = CoreRowsClient(dict)
        self.reason = ['unknown client']

        def refuse(name, **_args):
            raise CommandRefused(self.reason[0])
        self.client.call = refuse
        col = SimpleNamespace(result_waiters={}, results_of=lambda _c: True)
        p = mock.patch.object(core_link, '_collector_of', lambda _o: col)
        p.start()
        self.addCleanup(p.stop)
        self.owner = SimpleNamespace(ui_client=self.client)

    def refused_lines(self, logs):
        return [r for r in logs.records if 'refused' in r.getMessage()]

    def call(self, name='notify.popup_take'):
        return core_link.call_result(self.owner, name, lambda *_a: None)

    def test_one_line_per_minute_not_per_call(self):
        with self.assertLogs('PoPT', logging.WARNING) as logs:
            for _ in range(50):
                self.assertEqual(self.call(), (0, 'unknown client'))     # the answer is unchanged
        self.assertEqual(len(self.refused_lines(logs)), 1)

    def test_next_line_after_the_interval_counts_the_suppressed(self):
        with self.assertLogs('PoPT', logging.WARNING) as logs:
            for _ in range(10):
                self.call()
            self.now[0] += 61
            self.call()
        lines = [r.getMessage() for r in self.refused_lines(logs)]
        self.assertEqual(len(lines), 2)
        self.assertIn('+9 suppressed', lines[1])

    def test_other_command_or_reason_logs_at_once(self):
        with self.assertLogs('PoPT', logging.WARNING) as logs:
            self.call()
            self.call('cfg.save')                       # another command
            self.reason[0] = 'role'
            self.call()                                 # another reason
        self.assertEqual(len(self.refused_lines(logs)), 3)


if __name__ == '__main__':
    unittest.main()
