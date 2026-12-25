import cli  # noqa: F401
"""
CONFIG-95 F4: notify.report_preview (core/notify/notify_ui_port.py) - the notify settings page asks the core for
the monthly report. Reasons instead of exceptions, bounded arguments and answer, admin and local only.
Inventions only (MD<n>xxx).
"""
import threading
import unittest
from unittest import mock

from core.notify import notify_ui_port as nup
from core.notify import status_report
from core.ui_port import QUERIES, LocalClient, NetSession, QueryRefused
from log_assert import assert_no_logs
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract


class TestNotifyUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.notify.notify_ui_port'
    AREA = 'notify'


class FakeJob:
    def __init__(self, text='line\n', fail=None):
        self.calls, self.text, self.fail = [], text, fail

    def preview_period(self):
        return (2026, 11)

    def build(self, period, note=None, dist=None):
        self.calls.append((period, note, dist))
        if self.fail:
            raise self.fail
        return 'PoPT status MD1ABC 2026-11', self.text


class TestPreview(unittest.TestCase):
    def ask(self, job, note='', dist=''):
        with mock.patch.object(status_report, '_current', job):
            return nup._report_preview(None, note, dist)

    def test_built_by_the_running_job(self):
        job = FakeJob()
        with assert_no_logs(self):
            ans = self.ask(job, 'Hallo', 'dl')
        self.assertEqual(ans, {'ok': True, 'subject': 'PoPT status MD1ABC 2026-11', 'text': 'line\n', 'cut': False,
                               'error': ''})
        self.assertEqual(job.calls, [((2026, 11), 'Hallo', 'DL')])
        self.ask(job, '', 'd l')
        self.assertEqual(job.calls[-1][2], '')                      # an invalid distributor: local only

    def test_reasons_not_exceptions(self):
        self.assertEqual(self.ask(None)['error'], 'no_job')
        with self.assertLogs('PoPT', 'WARNING') as logs:
            ans = self.ask(FakeJob(fail=KeyError('x')))
        self.assertEqual((ans['ok'], ans['error']), (False, 'failed'))
        self.assertIn('report preview failed: KeyError', logs.output[0])
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.ask(FakeJob(fail=OSError('/secret/MD9QQQ')))
        self.assertNotIn('/secret', logs.output[0])                     # the type only, not the text
        self.assertIn('OSError', logs.output[0])

    def test_bounded(self):
        from cfg.notify_cfg import REPORT_DIST_MAX, REPORT_NOTE_MAX
        for kw in (dict(note='x' * (REPORT_NOTE_MAX + 1)), dict(dist='x' * (REPORT_DIST_MAX + 1))):
            with self.subTest(sorted(kw)):
                with self.assertRaises(ValueError):
                    self.ask(FakeJob(), **kw)
        ans = self.ask(FakeJob(text='ä' * nup.TEXT_MAX_BYTES))
        self.assertTrue(ans['cut'])
        self.assertLessEqual(len(ans['text'].encode('utf-8')), nup.TEXT_MAX_BYTES)
        self.assertFalse(self.ask(FakeJob(text='short'))['cut'])    # counter-check


class TestRegistration(unittest.TestCase):
    def test_admin_local_only(self):
        q = QUERIES['notify.report_preview']
        self.assertEqual((q.role, q.local_only, q.slow), ('admin', True, True))
        from core.ui_port.areas import AREA_MODULES
        self.assertIn('core.notify.notify_ui_port', AREA_MODULES)

    def test_operator_and_net_refused(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='operator').query('notify.report_preview')
        with self.assertRaises(QueryRefused):
            NetSession(core, 'admin').query('notify.report_preview')


if __name__ == '__main__':
    unittest.main()
