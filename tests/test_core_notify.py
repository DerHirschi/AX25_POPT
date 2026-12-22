"""
Headless S2 (user decision H11): notification interface core/notify + config section 'notify'.

Fake clock and fake targets, no network. Example values only: MD<n>xxx, RFC 5737 addresses.
"""
import os
import sys
import time
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from cfg.notify_cfg import (getNew_notify_cfg, normalize_notify_cfg, target_wants, target_details,  # noqa: E402
                            CATEGORIES)
from core.notify import hub as hub_mod  # noqa: E402
from core.notify.hub import NotifyHub, PortWatch, MAX_TRIES, RETRY_BASE_S  # noqa: E402
from core.notify.targets import NotifyTarget, make_target, LogTarget  # noqa: E402
import core.notify as notify  # noqa: E402
from cfg import log_helpers  # noqa: E402
from cfg.log_helpers import mask_host  # noqa: E402


def setUpModule():
    log_helpers.set_host_key(b'notify-test-key-' * 2)     # never the key file of an installation


def tearDownModule():
    log_helpers.set_host_key(None)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeTarget(NotifyTarget):
    min_gap_s = 0.0
    local = False               # like Telegram: leaves the station

    def __init__(self, name, cfg, sink, ok=True):
        super().__init__(name, cfg)
        self.sink = sink
        self.ok = ok

    def send(self, text):
        if callable(self.ok):
            ok = self.ok()
        else:
            ok = self.ok
        if ok:
            self.sink.append((self.name, text))
        return ok


def _cfg(**over):
    cfg = getNew_notify_cfg()
    cfg['enabled'] = True
    cfg['targets'] = {'fake': {'enabled': True}, 'log': {'enabled': False}}
    for cat in cfg['categories']:
        cfg['categories'][cat] = True
    cfg.update(over)
    return cfg


class _HubCase(unittest.TestCase):

    def make(self, cfg=None, ok=True, probe=None):
        self.cfg = cfg or _cfg()
        self.sink = []
        self.clock = Clock()
        self.targets = []

        def factory(name, tcfg):
            target = FakeTarget(name, tcfg, self.sink, ok)
            self.targets.append(target)
            return target
        hub = NotifyHub(lambda: self.cfg, lang=lambda: 'EN', station_call=lambda: 'MD1ABC', port_probe=probe,
                        clock=self.clock, target_factory=factory)
        hub._cfg = hub.cfg()
        return hub

    def texts(self):
        return [t for _n, t in self.sink]


class TestConfig(unittest.TestCase):

    def test_defaults_off(self):
        cfg = getNew_notify_cfg()
        self.assertFalse(cfg['enabled'])
        self.assertFalse(cfg['details'])
        self.assertEqual(set(cfg['categories']), set(CATEGORIES))
        self.assertEqual(normalize_notify_cfg(None), cfg)
        self.assertEqual(normalize_notify_cfg('x'), cfg)

    def test_normalize(self):
        cfg = normalize_notify_cfg({'enabled': 'yes', 'window_s': 1, 'details': True, 'future': 7,
                                    'categories': {'pms_mail': False, 'bogus': True, 'station_alarm': 'on'},
                                    'targets': {'tg': {'enabled': True, 'token': 'x', 'details': 3,
                                                       'categories': {'security': False}},
                                                'bad': 'x', 5: {}}})
        self.assertFalse(cfg['enabled'])
        self.assertEqual(cfg['window_s'], 60)
        self.assertTrue(cfg['details'])
        self.assertEqual(cfg['future'], 7)                      # unknown keys kept
        self.assertFalse(cfg['categories']['pms_mail'])
        self.assertNotIn('bogus', cfg['categories'])
        self.assertFalse(cfg['categories']['station_alarm'])
        self.assertEqual(sorted(cfg['targets']), ['log', 'tg'])
        self.assertNotIn('details', cfg['targets']['tg'])
        self.assertEqual(cfg['targets']['tg']['token'], 'x')
        self.assertFalse(cfg['targets']['tg']['categories']['security'])
        self.assertTrue(cfg['targets']['tg']['categories']['sysop_bell'])
        self.assertTrue(target_wants(cfg, 'tg', 'sysop_bell'))
        self.assertFalse(target_wants(cfg, 'tg', 'security'))
        self.assertTrue(target_details(cfg, 'tg'))               # global value

    def test_token_is_secret_for_export(self):
        from cfg.cfg_transfer import SECRET_KEY
        self.assertTrue(SECRET_KEY.search('token'))

    def test_popt_cfg_accessors(self):
        from cfg.popt_config import POPT_CFG
        old = POPT_CFG.get_notify_cfg()
        try:
            self.assertIn('categories', old)
            POPT_CFG.set_notify_cfg({'enabled': True, 'window_s': 30})
            cfg = POPT_CFG.get_notify_cfg()
            self.assertTrue(cfg['enabled'])
            self.assertEqual(cfg['window_s'], 30)
        finally:
            POPT_CFG.set_notify_cfg(old)


class TestTransfer(unittest.TestCase):
    """ Export/import section 'notify': the bot token only with secrets, a stripped import keeps it """

    def setUp(self):
        sys.path.insert(0, os.path.join(REPO, 'tests'))
        from cfg_tmpdir import TmpDataDirMixin
        self._tmp = TmpDataDirMixin()
        self._tmp.setUp()
        self.addCleanup(self._tmp.tearDown)

    def test_roundtrip(self):
        import cli  # noqa: F401  (import order: avoids circular imports)
        from cfg import cfg_transfer
        from cfg.popt_config import Main_CFG
        token = '123456:' + 'A' * 35            # test value, format only
        self.assertEqual(cfg_transfer.SECTIONS['notify'], ('notify',))
        self.assertNotIn('notify', cfg_transfer.RESTART_SECTIONS)
        cfg = Main_CFG()
        ncfg = cfg.get_notify_cfg()
        ncfg['enabled'] = True
        ncfg['targets']['telegram'] = {'enabled': True, 'token': token, 'chat_ids': [1001]}
        cfg.set_notify_cfg(ncfg)
        doc = cfg_transfer.build_export(cfg, ['notify'])
        self.assertNotIn(token, str(doc))
        self.assertIn(token, str(cfg_transfer.build_export(cfg, ['notify'], with_secrets=True)))
        cfg2 = Main_CFG()
        own = cfg2.get_notify_cfg()
        own['targets']['telegram'] = {'enabled': False, 'token': token.replace('A', 'B'), 'chat_ids': [5]}
        cfg2.set_notify_cfg(own)
        cfg_transfer.apply_import(cfg2, doc, sections=['notify'], backup=False)
        got = cfg2.get_notify_cfg()
        self.assertTrue(got['enabled'])
        self.assertEqual(got['targets']['telegram']['chat_ids'], [5])   # chat_ids stay local on import (config 02c2bd7a)
        self.assertEqual(got['targets']['telegram']['token'], token.replace('A', 'B'))   # local secret kept


class TestHub(_HubCase):

    def test_off_and_category_filter(self):
        hub = self.make(_cfg(enabled=False))
        self.assertFalse(hub.publish('sysop_bell', 'x'))
        cfg = _cfg()
        cfg['categories']['station_alarm'] = False
        hub = self.make(cfg)
        self.assertFalse(hub.publish('station_alarm', 'x'))
        self.assertTrue(hub.publish('sysop_bell', 'bell'))
        hub.process()
        self.assertEqual(self.texts(), ['bell'])

    def test_grouping_ten_in_window_one_summary(self):
        hub = self.make()
        for _ in range(10):
            hub.publish('security', 'alert', key='flood/axip')
        hub.publish('security', 'other', key='flood/telnet')
        hub.process()
        self.assertEqual(self.texts(), ['alert', 'other'])
        self.clock.t += 30
        hub.publish('security', 'alert', key='flood/axip')
        hub.process()
        self.assertEqual(len(self.sink), 2)
        self.clock.t += 31
        hub.process()
        self.assertEqual(self.texts()[2:], ['alert: 10 more in 60 s'])
        self.clock.t += 1
        hub.publish('security', 'alert', key='flood/axip')        # new window: at once again
        hub.process()
        self.assertEqual(self.texts()[3:], ['alert'])

    def test_summary_when_next_window_starts(self):
        hub = self.make()
        hub.publish('pms_mail', 'mail')
        hub.publish('pms_mail', 'mail')
        hub.process()
        self.clock.t += 61
        hub.publish('pms_mail', 'mail')
        hub.process()
        self.assertEqual(self.texts(), ['mail', 'mail: 1 more in 60 s', 'mail'])

    def test_privacy_details(self):
        hub = self.make()
        hub.publish('sysop_bell', 'Sysop bell on channel 3', detail='MD2XYZ: hello', key='3')
        hub.process()
        self.assertEqual(self.texts(), ['Sysop bell on channel 3'])
        self.cfg['targets']['fake']['details'] = True
        hub.publish('sysop_bell', 'Sysop bell on channel 4', detail='MD2XYZ: hello', key='4')
        hub.process()
        self.assertEqual(self.texts()[1], 'Sysop bell on channel 4\nMD2XYZ: hello')

    def test_retry_then_drop(self):
        hub = self.make(ok=False)
        hub.publish('station', 'up')
        hub.process()
        self.assertEqual(hub.status()['queued'], 1)
        for n in range(1, MAX_TRIES):
            self.clock.t += RETRY_BASE_S * (2 ** (n - 1)) - 1
            hub.process()                       # backoff not over yet: no attempt
            self.clock.t += 1
            hub.process()
        self.assertEqual(hub.failed, 1)
        self.assertEqual(hub.status()['queued'], 0)

    def test_retry_success(self):
        answers = iter([False, True])
        hub = self.make(ok=lambda: next(answers))
        hub.publish('station', 'up')
        hub.process()
        self.assertEqual(self.sink, [])
        self.clock.t += RETRY_BASE_S
        hub.process()
        self.assertEqual(self.texts(), ['up'])
        self.assertEqual(hub.sent, 1)

    def test_min_gap(self):
        hub = self.make()
        hub.process()
        self.targets[0].min_gap_s = 1.0
        hub.publish('pms_mail', 'a')
        hub.publish('aprs_mail', 'b')
        hub.process()
        self.assertEqual(self.texts(), ['a'])
        self.clock.t += 1.0
        hub.process()
        self.assertEqual(self.texts(), ['a', 'b'])

    def test_bounded_inbox(self):
        hub = self.make()
        for n in range(hub_mod.INBOX_MAX + 5):
            hub.publish('pms_mail', f'm{n}', key=str(n))
        self.assertEqual(hub.dropped, 5)

    def test_alarm_edge(self):
        hub = self.make()
        self.assertTrue(hub.alarm('pms_mail', True, 'mail'))
        self.assertFalse(hub.alarm('pms_mail', True, 'mail'))
        hub.alarm('pms_mail', False, 'mail')
        self.assertTrue(hub.alarm('pms_mail', True, 'mail'))

    def test_security_alert(self):
        hub = self.make()
        hub.on_security_alert({'ip': '203.0.113.7', 'rule': 'conn_flood', 'service': 'telnet',
                               'reason': '10x tcp_connect in 60 s'})
        hub.process()
        self.assertEqual(self.texts(), ['Security alert conn_flood (telnet)'])     # no IP without details

    def test_security_ban(self):
        hub = self.make()
        hub.on_security_action({'action': 'ban', 'source': 'auto', 'key': '203.0.113.7', 'rule': 'login_fail',
                                'service': 'telnet', 'reason': '5x login_fail in 300 s'})
        hub.on_security_action({'action': 'ban', 'source': 'manual', 'key': '203.0.113.8'})
        hub.on_security_action({'action': 'unban', 'source': 'auto', 'key': '203.0.113.7'})
        hub.process()
        self.assertEqual(self.texts(), ['Security: IP banned (login_fail, telnet)'])

    def test_external_target_gets_masked_ip(self):
        """ Review R25 SOLL-1: with details on, external targets never get the plain IP """
        hub = self.make(_cfg(details=True))
        hub.on_security_action({'action': 'ban', 'source': 'auto', 'key': '203.0.113.7', 'rule': 'login_fail',
                                'service': 'telnet', 'reason': '5x login_fail in 300 s'})
        hub.on_security_alert({'ip': '2001:db8::7', 'rule': 'conn_flood', 'service': 'web',
                               'reason': 'from 198.51.100.9:10093'})
        hub.process()
        out = '\n'.join(self.texts())
        self.assertNotIn('203.0.113.7', out)
        self.assertNotIn('2001:db8::7', out)
        self.assertNotIn('198.51.100.9', out)                   # IP inside the reason: masked as well
        self.assertIn(mask_host('203.0.113.7') + ': 5x login_fail in 300 s', out)
        self.assertIn(mask_host('2001:db8::7'), out)
        self.assertIn(mask_host('198.51.100.9') + ':10093', out)

    def test_any_detail_is_masked_for_external(self):
        hub = self.make(_cfg(details=True))
        hub.publish('sysop_bell', 'Sysop bell', detail='MD2ABC via 192.0.2.10 at 02:04:05', key='1')
        hub.process()
        self.assertEqual(self.texts(), [f"Sysop bell\nMD2ABC via {mask_host('192.0.2.10')} at 02:04:05"])

    def test_log_target_masks_ip_in_one_line(self):
        cfg = _cfg(details=True)
        cfg['targets'] = {'log': {'enabled': True}}
        hub = NotifyHub(lambda: cfg, lang=lambda: 'EN', station_call=lambda: 'MD1ABC', clock=Clock())
        hub._cfg = hub.cfg()
        hub.on_security_action({'action': 'ban', 'source': 'auto', 'key': '203.0.113.7', 'rule': 'login_fail',
                                'service': 'telnet', 'reason': 'x'})
        with self.assertLogs('PoPT', 'INFO') as logs:
            hub.process()
        out = '\n'.join(logs.output)
        self.assertNotIn('203.0.113.7', out)                    # audit N4: no plain IP on INFO
        self.assertIn(mask_host('203.0.113.7') + ': x', out)
        self.assertEqual(len(logs.output), 1)
        self.assertTrue(LogTarget.local)
        self.assertFalse(NotifyTarget.local)

    def test_log_target_line_has_no_control_chars(self):
        with self.assertLogs('PoPT', 'INFO') as logs:
            LogTarget('log', {}).send('Sysop bell\nMD2XYZ: hi\x1b[2J\rfake line')
        self.assertEqual(len(logs.output), 1)
        line = logs.output[0]
        self.assertNotIn('\n', line)
        self.assertNotIn('\x1b', line)
        self.assertNotIn('\r', line)
        self.assertIn('Sysop bell | MD2XYZ: hi', line)

    def test_dropped_warning_is_throttled(self):
        log_helpers._THROTTLE.reset()
        hub = self.make(ok=False)
        with self.assertLogs('PoPT', 'WARNING') as logs:
            for n in range(3):
                hub.publish('station', f'up {n}', key=str(n))
                for _try in range(MAX_TRIES):
                    hub.process()
                    self.clock.t += RETRY_BASE_S * (2 ** MAX_TRIES)
        self.assertEqual(hub.failed, 3)
        self.assertEqual(len([x for x in logs.output if 'dropped' in x]), 1)      # audit N2
        log_helpers._THROTTLE.reset()

    def test_worker_error_is_throttled(self):
        log_helpers._THROTTLE.reset()
        hub = self.make()
        calls = []

        def broken(final=False):
            calls.append(1)
            if len(calls) >= 5:
                hub._stop.set()
            raise ValueError('lasting fault')
        hub.process = broken
        hub._wake.wait = lambda _t: None
        with self.assertLogs('PoPT', 'ERROR') as logs:
            hub._run()
        self.assertEqual(len(calls), 5)
        self.assertEqual(len(logs.output), 1)                   # audit N5: not one ERROR per second
        log_helpers._THROTTLE.reset()

    def test_mask_ips(self):
        self.assertEqual(hub_mod.mask_ips('at 02:04:05, v2.127.41, MD1ABC-7'), 'at 02:04:05, v2.127.41, MD1ABC-7')
        self.assertEqual(hub_mod.mask_ips('fe80::1%eth0 ok'), mask_host('fe80::1%eth0') + ' ok')
        self.assertEqual(hub_mod.mask_ips(''), '')

    def test_target_change_and_disable(self):
        hub = self.make()
        hub.process()
        self.assertEqual(len(self.targets), 1)
        self.cfg['targets']['fake']['x'] = 1
        hub.process()
        self.assertEqual(len(self.targets), 2)                  # changed config -> new target
        self.cfg['targets']['fake']['enabled'] = False
        hub.process()
        self.assertEqual(hub.status()['targets'], [])

    def test_send_test_ignores_categories(self):
        cfg = _cfg()
        for cat in cfg['categories']:
            cfg['categories'][cat] = False
        hub = self.make(cfg)
        hub.send_test()
        hub.process()
        self.assertEqual(self.texts(), ['Test message from PoPT MD1ABC'])

    def test_send_test_with_master_off(self):
        # the test button checks a target before notifications are switched on (sketch §6)
        hub = self.make(_cfg(enabled=False))
        hub.send_test()
        hub.process()
        self.assertEqual(self.texts(), ['Test message from PoPT MD1ABC'])

    def test_thread_start_stop(self):
        hub = self.make()
        hub._clock = time.monotonic
        hub.start()
        try:
            deadline = time.monotonic() + 5
            while not self.sink and time.monotonic() < deadline:
                time.sleep(0.05)
        finally:
            hub.stop(timeout=2.0)
        self.assertEqual(self.texts(), ['PoPT MD1ABC started', 'PoPT MD1ABC stopped'])


class TestPortWatch(unittest.TestCase):

    def test_transitions(self):
        watch = PortWatch(grace_s=120)
        self.assertEqual(watch.update(0, {0: True, 1: False}), [])
        self.assertEqual(watch.update(10, {0: False, 1: False}), [('port_down', 0)])
        self.assertEqual(watch.update(20, {0: False, 1: False}), [])
        self.assertEqual(watch.update(30, {0: True, 1: True}), [('port_up', 0)])     # 1 never reported down
        self.assertEqual(watch.update(40, {0: True, 1: False}), [('port_down', 1)])
        self.assertEqual(watch.update(50, {0: True}), [])                              # 1 removed
        self.assertEqual(watch.update(60, {0: True, 1: True}), [])

    def test_grace_for_port_that_never_ran(self):
        watch = PortWatch(grace_s=120)
        watch.update(0, {2: False})
        self.assertEqual(watch.update(119, {2: False}), [])
        self.assertEqual(watch.update(120, {2: False}), [('port_down', 2)])
        self.assertEqual(watch.update(200, {2: False}), [])

    def test_hub_probe(self):
        states = {0: True}
        case = _HubCase()
        hub = case.make(probe=lambda: dict(states))
        hub.process()
        states[0] = False
        case.clock.t += hub_mod.PORT_PROBE_S
        hub.process()
        hub.process()
        self.assertEqual(case.texts(), ['Port 0 is not running'])


class TestModule(unittest.TestCase):

    def tearDown(self):
        notify.uninstall()

    def test_noop_without_hub(self):
        self.assertIsNone(notify.get_notify())
        self.assertFalse(notify.publish('pms_mail'))
        self.assertFalse(notify.alarm('pms_mail', True))

    def test_errors_do_not_reach_caller(self):
        hub = mock.Mock()
        hub.publish.side_effect = RuntimeError('x')
        hub.alarm.side_effect = RuntimeError('x')
        notify.install(hub)
        self.assertFalse(notify.publish('pms_mail'))
        self.assertFalse(notify.alarm('pms_mail', True))

    def test_standard_text(self):
        hub = mock.Mock()
        notify.install(hub)
        with mock.patch.object(notify, 'lang', return_value='DE'):
            notify.publish('pms_mail')
        hub.publish.assert_called_once_with('pms_mail', 'Neue PMS-Mail', '', '')

    def test_make_target(self):
        self.assertIsInstance(make_target('log', {'enabled': True}), LogTarget)
        self.assertIsNone(make_target('nope', {}))
        self.assertTrue(LogTarget('log', {}).send('x'))

    def test_create_with_security(self):
        engine = mock.Mock()
        security = mock.Mock(engine=engine)
        popt_cfg = mock.Mock()
        popt_cfg.get_notify_cfg.return_value = getNew_notify_cfg()
        hub = notify.create_notify(popt_cfg, popt_core=None, security=security)
        engine.add_alert_callback.assert_called_once_with(hub.on_security_alert)
        engine.add_action_callback.assert_called_once_with(hub.on_security_action)
        hub = notify.create_notify(popt_cfg, security=mock.Mock(engine=mock.Mock(spec=['add_alert_callback'])))
        self.assertIsNotNone(hub)

    def test_port_states(self):
        core = mock.Mock()
        core.port_manager.ax25_ports = {0: mock.Mock(device_is_running=True), 1: mock.Mock(device_is_running=False)}
        cfgs = {0: {'parm_PortTyp': 'AXIP'}, 1: {'parm_PortTyp': 'KISSTCP'}, 2: {'parm_PortTyp': 'KISSSER'},
                3: {'parm_PortTyp': ''}}
        with mock.patch('cfg.popt_config.POPT_CFG.get_port_CFGs', return_value=cfgs):
            self.assertEqual(notify.port_states(core), {0: True, 1: False, 2: False})


class TestCoreApiHooks(unittest.TestCase):

    def tearDown(self):
        notify.uninstall()

    def _api(self):
        from core.core_api import CoreAPI
        handler = mock.Mock()
        handler.get_gui.return_value = None
        handler.get_GPIO.return_value = None
        handler.get_all_connections.return_value = {3: mock.Mock(to_call_str='MD2XYZ')}
        return CoreAPI(handler)

    def test_bell_and_alarms(self):
        hub = mock.Mock()
        notify.install(hub)
        api = self._api()
        with mock.patch.object(notify, 'lang', return_value='EN'):
            api.set_noty_bell_PH(3, 'hello')
            api.set_pmsMailAlarm(True)
            api.set_pmsMailAlarm(False)
            api.set_aprsMailAlarm_PH(True)
            api.set_pmsFwdAlarm(True)
            api.set_tracerAlarm(True)
        calls = [c[0] for c in hub.publish.call_args_list]
        self.assertEqual(calls[0], ('sysop_bell', 'Sysop bell on channel 3', 'MD2XYZ: hello', '3'))
        self.assertEqual([c[0] for c in calls[1:]], ['pms_mail', 'aprs_mail', 'pms_fwd', 'tracer'])

    def test_no_hub_no_error(self):
        api = self._api()
        api.set_noty_bell_PH(3, 'hello')
        api.set_pmsMailAlarm(True)


if __name__ == '__main__':
    unittest.main()
