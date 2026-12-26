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
            NetSession(core, 'operator').query('notify.report_preview')


TOKEN = '123456:MD9XYZ-secret-token-value'      # test values only (counter-check of the secret test)
CHAT = '-100987654321'
URL = 'https://bot.example.invalid/MD9XYZ'


class FakeHub:
    """ stands for core/notify/hub.py: no thread, no target, never a real send """
    def __init__(self, status=None, fail=None):
        self.tests, self.fail = 0, fail
        self._status = status if status is not None else {
            'enabled': True, 'targets': ['log', 'telegram'], 'queued': 1, 'sent': 4, 'failed': 2, 'dropped': 0,
            'problems': {'telegram': 'no chat id'}}

    def status(self):
        if self.fail:
            raise self.fail
        return self._status

    def send_test(self):
        if self.fail:
            raise self.fail
        self.tests += 1
        return True


class FakeSecurity:
    def __init__(self):
        self.audits = []

    def audit(self, *args, **kwargs):
        self.audits.append((args, kwargs))


class FacadeCase(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        for target, value in ((nup, {'_clock': lambda: self.now[0]}),):
            for name, new in value.items():
                p = mock.patch.object(target, name, new)
                p.start()
                self.addCleanup(p.stop)
        p = mock.patch.dict(nup._test_last, {'at': None})
        p.start()
        self.addCleanup(p.stop)
        self.sec = FakeSecurity()
        p = mock.patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)

    def with_hub(self, hub):
        p = mock.patch('core.notify.get_notify', lambda: hub)
        p.start()
        self.addCleanup(p.stop)
        return hub


class TestStatus(FacadeCase):
    def test_names_counters_problem_keys(self):
        self.with_hub(FakeHub())
        with assert_no_logs(self):
            ans = nup._status(None)
        self.assertEqual(ans, {'hub': True, 'enabled': True, 'targets': ['log', 'telegram'], 'sent': 4, 'failed': 2,
                               'queued': 1, 'dropped': 0, 'problems': {'telegram': 'no chat id'}, 'test_wait_s': 0})

    def test_no_hub(self):
        self.with_hub(None)
        self.assertEqual(nup._status(None), {'hub': False})
        self.with_hub(FakeHub(fail=RuntimeError(TOKEN)))
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertEqual(nup._status(None), {'hub': False})
        self.assertNotIn(TOKEN, logs.output[0])                         # the type only

    def test_no_secret_in_the_answer(self):
        """ a hub that (wrongly) puts secrets into its state: none of them reaches the page """
        leaky = {'enabled': True, 'targets': ['telegram'], 'token': TOKEN, 'chat_ids': [CHAT], 'api_url': URL,
                 'sent': 0, 'failed': 1, 'queued': 0, 'dropped': 0,
                 'problems': {'telegram': f'HTTP 401 for {URL}/bot{TOKEN}/sendMessage chat {CHAT}'},
                 'cfg': {'targets': {'telegram': {'token': TOKEN, 'chat_ids': CHAT}}}}
        self.with_hub(FakeHub(status=leaky))
        text = repr(nup._status(None))
        for secret in (TOKEN, CHAT, URL, 'MD9XYZ', 'secret'):
            self.assertNotIn(secret, text)
        self.assertEqual(nup._status(None)['problems'], {'telegram': 'other'})
        self.assertIn('telegram', repr(leaky))                          # counter-check: the fake holds them
        self.assertIn(TOKEN, repr(leaky))

    def test_bounded(self):
        many = {'enabled': True, 'targets': ['t' * nup.NAME_MAX] * 100 + ['t' * (nup.NAME_MAX + 1)],
                'problems': {f'n{i}': 'no chat id' for i in range(99)}}
        self.with_hub(FakeHub(status=many))
        ans = nup._status(None)
        self.assertEqual(len(ans['targets']), nup.TARGETS_MAX)
        self.assertEqual(len(ans['targets'][0]), nup.NAME_MAX)
        self.assertNotIn('t' * (nup.NAME_MAX + 1), ans['targets'])
        self.assertEqual(len(ans['problems']), nup.TARGETS_MAX)
        self.assertEqual((ans['sent'], ans['queued']), (0, 0))          # missing counters: 0

    def test_only_plain_target_names(self):
        """ SECURITY>CONFIG-44 KANN: a chat id (or anything else) as a target name never goes out """
        odd = {'enabled': True, 'targets': ['telegram', CHAT, 'Log Ziel', 'pr_mail'],
               'problems': {CHAT: 'no chat id', 'telegram': 'no chat id'}}
        self.with_hub(FakeHub(status=odd))
        ans = nup._status(None)
        self.assertEqual(ans['targets'], ['telegram', 'pr_mail'])
        self.assertEqual(ans['problems'], {'telegram': 'no chat id'})
        self.assertNotIn(CHAT, repr(ans))


class TestTest(FacadeCase):
    def test_one_message_audit_and_gap(self):
        hub = self.with_hub(FakeHub())
        with assert_no_logs(self):
            self.assertEqual(nup._test(None), {'ok': True, 'error': '', 'wait_s': 0})
        self.assertEqual(hub.tests, 1)
        self.assertEqual(self.sec.audits, [(('ui', 'notify_test'), {})])     # no content, no target data
        self.now[0] += 10
        self.assertEqual(nup._test(None), {'ok': False, 'error': 'wait', 'wait_s': 20})
        self.assertEqual(nup._status(None)['test_wait_s'], 20)
        self.assertEqual((hub.tests, len(self.sec.audits)), (1, 1))     # the gap: nothing sent, nothing audited
        self.now[0] += 20
        self.assertEqual(nup._test(None)['ok'], True)                   # counter-check: after the gap again
        self.assertEqual(hub.tests, 2)

    def test_reasons_not_exceptions(self):
        self.with_hub(None)
        self.assertEqual(nup._test(None), {'ok': False, 'error': 'no_hub', 'wait_s': 0})
        self.assertEqual(self.sec.audits, [])
        self.with_hub(FakeHub(fail=OSError(TOKEN)))
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertEqual(nup._test(None), {'ok': False, 'error': 'failed', 'wait_s': 0})
        self.assertNotIn(TOKEN, ' '.join(logs.output))
        self.assertEqual(nup._test(None)['error'], 'wait')              # a failed try counts for the gap too

    def test_audit_failure_does_not_stop(self):
        hub = self.with_hub(FakeHub())

        class Broken:
            def audit(self, *a, **k):
                raise RuntimeError('x')
        with mock.patch('core.security.get_security', lambda: Broken()), self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(nup._test(None)['ok'])
        self.assertEqual(hub.tests, 1)


class TestNewRegistration(unittest.TestCase):
    def test_admin_local_only(self):
        from core.ui_port import COMMANDS
        q = QUERIES['notify.status']
        self.assertEqual((q.role, q.local_only, q.slow), ('admin', True, False))
        c = COMMANDS['notify.test']
        self.assertEqual((c.role, c.local_only, c.result), ('admin', True, True))

    def test_operator_and_net_refused(self):
        from core.ui_port import CommandRefused
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='operator').query('notify.status')
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('notify.status')
        with self.assertRaises(CommandRefused):
            LocalClient(core, role='operator').call('notify.test')
        with self.assertRaises(CommandRefused):
            NetSession(core, 'operator').call('notify.test')



class CfgHub(FakeHub):
    """ a fake hub with a notify config that holds test secrets """
    def cfg(self):
        return {'targets': {'telegram': {'token': TOKEN, 'chat_ids': CHAT + ', 42', 'api_url': URL},
                            'log': {'enabled': True}}}


class TestPopupTake(FacadeCase):
    def setUp(self):
        super().setUp()
        from core.notify import popup
        self.popup = popup
        popup.reset()
        self.addCleanup(popup.reset)

    def test_takes_and_empties(self):
        self.with_hub(CfgHub())
        self.popup.put('Port 1 down', now=5.0)
        self.popup.put('Ban 192.0.2.7: login', now=6.0)
        with assert_no_logs(self):
            ans = nup._popup_take(None)
        self.assertEqual(ans, {'items': [[5.0, 'Port 1 down'], [6.0, 'Ban 192.0.2.7: login']], 'dropped': 0,
                               'cut': False})                       # the IP stays (local target, local_only)
        self.assertEqual(nup._popup_take(None)['items'], [])        # the queue is empty afterwards
        self.assertEqual(self.sec.audits, [])                       # no audit

    def test_secrets_replaced(self):
        self.with_hub(CfgHub())
        self.popup.put(f'bad {TOKEN} at {URL}/bot chat {CHAT} item 42')
        text = nup._popup_take(None)['items'][0][1]
        for secret in (TOKEN, URL, CHAT):
            self.assertNotIn(secret, text)
        self.assertIn('item 42', text)                              # short values are not searched for
        self.with_hub(FakeHub())                                    # counter-check: without config nothing changes
        self.popup.put(f'bad {TOKEN}')
        self.assertIn(TOKEN, nup._popup_take(None)['items'][0][1])

    def test_bounded_and_clean(self):
        self.with_hub(None)
        self.popup.put('x' * (nup.POPUP_TEXT_MAX + 50) + '\x07')
        ans = nup._popup_take(None)
        self.assertEqual(len(ans['items'][0][1]), nup.POPUP_TEXT_MAX)
        self.assertTrue(ans['cut'])
        for i in range(self.popup.QUEUE_MAX + 3):
            self.popup.put(f'm{i}')
        ans = nup._popup_take(None)
        self.assertEqual(len(ans['items']), nup.POPUP_MAX)
        self.assertEqual(ans['dropped'], 3)
        self.popup.put('bell\x07 ok')
        self.assertEqual(nup._popup_take(None)['items'][0][1], 'bell ok')       # control characters go

    def test_admin_local_only(self):
        from core.ui_port import COMMANDS, CommandRefused
        c = COMMANDS['notify.popup_take']
        self.assertEqual((c.role, c.local_only, c.result), ('admin', True, True))   # full IPs: admin only
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        for role in ('viewer', 'operator'):                       # SECURITY>CONFIG-45 SOLL 1
            with self.subTest(role), self.assertRaises(CommandRefused):
                LocalClient(core, role=role).call('notify.popup_take')
        self.assertTrue(LocalClient(core, role='admin').call('notify.popup_take'))   # counter-check
        for role in ('operator', 'admin'):
            with self.subTest(role), self.assertRaises(CommandRefused):      # never from the network (IPs, S4)
                NetSession(core, role).call('notify.popup_take')
        import test_ui_port_s2_security as SEC
        self.assertNotIn('notify.popup_take', SEC.NET_COMMANDS)
        self.assertNotIn('notify.popup_take', SEC.NET_QUERIES)


if __name__ == '__main__':
    unittest.main()
