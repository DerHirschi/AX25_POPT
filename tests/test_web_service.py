""" DEV-Web W2b: start/stop of the web areas inside PoPT (web/service.py). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from types import SimpleNamespace

from web import register, service
from web.server import WebListener
from web.service import SYS_LOOPBACK_ONLY, WebService, start_web, stop_web
from tests.test_web_bbs_facade import RefDB
from tests.test_web_register import MemAccounts
from tests.test_web_server import FakeSec, LOCAL, make_hook


def factory(area, area_cfg):
    listener = WebListener(area, dict(area_cfg), security=make_hook(area, FakeSec()))
    listener.cfg['port'] = 0        # after the config check (which takes 0 as missing): the OS picks one
    return listener


class Cfg:
    def __init__(self, **areas):
        self.value = areas

    def __call__(self):
        return self.value


class TestWebService(unittest.TestCase):
    def setUp(self):
        self.addCleanup(register.set_active, None)

    def make(self, cfg, **kw):
        kw.setdefault('accounts', MemAccounts())
        svc = WebService(get_cfg=cfg, listener_factory=factory, **kw)
        self.addCleanup(svc.stop)
        return svc

    def test_default_nothing_listens(self):
        svc = self.make(Cfg())
        self.assertEqual(svc.start(), {'bbs': 'off', 'sys': 'off'})
        self.assertEqual(svc.listeners, {})
        self.assertIsNone(register.get_active())
        self.assertFalse(svc.status()['bbs']['running'])

    def test_bbs_runs_sys_only_on_loopback(self):
        svc = self.make(Cfg(bbs={'enabled': True, 'host': LOCAL}, sys={'enabled': True, 'host': '192.0.2.5',
                                                                       'allow_plain': True}))
        with self.assertLogs('PoPT', level='WARNING') as logs:
            result = svc.start()
        self.assertEqual(result['bbs'], '')
        self.assertEqual(result['sys'], SYS_LOOPBACK_ONLY)          # stage A (F5): this computer only
        self.assertTrue(any('loopback host' in line for line in logs.output))
        self.assertNotIn('sys', svc.listeners)
        self.assertIs(register.get_active(), svc.apis['bbs'].registrations)
        status = svc.status()['bbs']
        self.assertTrue(status['running'])
        self.assertEqual(status['address'][0], LOCAL)
        self.assertEqual((status['tls'], status['loopback'], status['proxy']), (False, True, False))   # GUI>WEB-3
        svc.stop()
        self.assertIsNone(register.get_active())
        self.assertEqual(svc.status()['bbs'], {'running': False, 'address': None, 'sessions': 0, 'problem': 'off',
                                               'tls': False, 'loopback': False, 'proxy': False})

    def test_refused_start_keeps_reason(self):
        svc = self.make(Cfg(bbs={'enabled': True, 'host': '192.0.2.1'}))     # no TLS, no proxy
        problem = svc.start()['bbs']
        self.assertIn('TLS', problem)
        self.assertEqual(svc.listeners, {})
        self.assertIsNone(register.get_active())

    def test_apply_restarts_changed_area_only(self):
        cfg = Cfg(bbs={'enabled': True, 'host': LOCAL})
        svc = self.make(cfg)
        svc.start()
        first = svc.listeners['bbs']
        svc.apply()
        self.assertIs(svc.listeners['bbs'], first)                   # unchanged: sessions stay
        cfg.value = {'bbs': {'enabled': True, 'host': LOCAL, 'idle_minutes': 30}}
        svc.apply()
        self.assertIsNot(svc.listeners['bbs'], first)
        self.assertIsNone(first.server)
        cfg.value = {'bbs': {'enabled': False}}
        self.assertEqual(svc.apply()['bbs'], 'off')
        self.assertEqual(svc.listeners, {})

    def test_switches_into_the_security_audit(self):
        """ C5 (SECURITY>WEB-16): area on/off and allow_plain into the audit, once per change, no secrets """
        audits = []
        sec = SimpleNamespace(audit=lambda *a, **k: audits.append((a, k)))
        cfg = Cfg()
        svc = self.make(cfg, get_security=lambda: sec)
        svc.start()
        cfg.value = {'sys': {'enabled': True, 'host': LOCAL}}
        svc.apply()
        svc.apply()                                                  # unchanged: nothing new
        cfg.value = {'sys': {'enabled': True, 'host': LOCAL, 'allow_plain': True}, 'bbs': {'enabled': False}}
        svc.apply()
        cfg.value = {}
        svc.apply()
        self.assertEqual(audits, [(('web', 'area_on'), {'call': '', 'area': 'sys'}),
                                  (('web', 'plain_on'), {'call': '', 'area': 'sys'}),
                                  (('web', 'area_off'), {'call': '', 'area': 'sys'}),
                                  (('web', 'plain_off'), {'call': '', 'area': 'sys'})])
        cfg.value = {'bbs': {'enabled': True, 'host': LOCAL}}
        svc.apply('GUI')
        self.assertEqual(audits[-1], (('web', 'area_on'), {'call': 'GUI', 'area': 'bbs'}))

    def test_audit_throws_switch_holds(self):
        """ B-0318: a throwing audit -> one ERROR line, the area is switched anyway """
        class AuditBoom(Exception):
            pass

        def boom(*a, **k):
            raise AuditBoom()
        cfg = Cfg()
        svc = self.make(cfg, get_security=lambda: SimpleNamespace(audit=boom))
        svc.start()
        cfg.value = {'bbs': {'enabled': True, 'host': LOCAL}}
        with self.assertLogs('PoPT', level='ERROR') as logs:
            svc.apply()
        self.assertIn('not audited (AuditBoom)', '\n'.join(logs.output))
        self.assertIn('bbs', svc.listeners)

    def test_registration_switches_from_config(self):
        svc = self.make(Cfg(bbs={'enabled': True, 'host': LOCAL, 'reg_radio': False, 'reg_approve': False}))
        svc.start()
        reg = svc.apis['bbs'].registrations
        self.assertFalse(reg.enabled)
        self.assertFalse(reg.approve)

    def test_facade_from_core_database(self):
        cfg = Cfg(bbs={'enabled': True, 'host': LOCAL})
        svc = self.make(cfg, popt_core=SimpleNamespace(get_database=RefDB))
        svc.start()
        self.assertIsNotNone(svc.apis['bbs'].facade)
        svc.stop()
        old_db = SimpleNamespace(get_database=lambda: SimpleNamespace(bbs_get_l_to=None))   # DEV-DB queries missing
        svc = self.make(cfg, popt_core=old_db)
        svc.start()
        self.assertIsNone(svc.apis['bbs'].facade)                    # mailbox answers 503, login still works
        svc.stop()
        svc = self.make(cfg, popt_core=None)
        svc.start()
        self.assertIsNone(svc.apis['bbs'].facade)


class TestCoreHook(unittest.TestCase):
    def setUp(self):
        self.addCleanup(stop_web)
        self.addCleanup(register.set_active, None)

    def test_never_raises(self):
        def broken():
            raise RuntimeError('config broken')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            svc = start_web(None, get_cfg=broken, listener_factory=factory)
        self.assertIn('Web: start failed: config broken', logs.output[0])
        self.assertTrue(logs.records[0].exc_info)                   # with traceback, not on stderr
        self.assertIs(service.get_web_service(), svc)
        self.assertEqual(svc.listeners, {})
        stop_web()
        self.assertIsNone(service.get_web_service())
        stop_web()                                                   # twice is fine

    def test_start_stop(self):
        svc = start_web(None, get_cfg=Cfg(bbs={'enabled': True, 'host': LOCAL}), listener_factory=factory,
                        accounts=MemAccounts())
        self.assertTrue(svc.status()['bbs']['running'])
        self.assertIs(start_web(None), svc)                          # one service per PoPT
        listener = svc.listeners['bbs']
        stop_web()
        self.assertIsNone(listener.server)

    def test_without_config_section(self):
        self.assertIsInstance(service._config_web_cfg(), dict)


class TestLoopback(unittest.TestCase):
    def test_is_loopback(self):
        self.assertTrue(service._is_loopback('127.0.0.1'))
        self.assertTrue(service._is_loopback('::1'))
        self.assertFalse(service._is_loopback('0.0.0.0'))
        self.assertFalse(service._is_loopback('192.0.2.1'))
        self.assertFalse(service._is_loopback('host.example'))


    def test_status_proxy_flag(self):
        svc = WebService(get_cfg=Cfg(), listener_factory=factory, accounts=MemAccounts())
        svc.listeners['bbs'] = SimpleNamespace(address=('192.0.2.5', 10093), sessions={}, ssl_ctx=None,
                                               cfg={'behind_proxy': True})      # GUI>WEB-4: TLS at the proxy
        st = svc.status()['bbs']
        self.assertEqual((st['running'], st['tls'], st['loopback'], st['proxy']), (True, False, False, True))
        svc.listeners.clear()


class TestConverseSwitch(unittest.TestCase):
    """ PRIO 42: the converse is only installed with web.bbs.converse on (default off). """
    def setUp(self):
        self.addCleanup(register.set_active, None)

    def routes(self, **bbs):
        svc = WebService(SimpleNamespace(get_loConverse=lambda: None), get_cfg=Cfg(bbs=dict(enabled=True, host=LOCAL, **bbs)),
                         listener_factory=factory, accounts=MemAccounts())
        svc.start()
        self.addCleanup(svc.stop)
        listener = svc.listeners['bbs']
        return {path for (method, path) in listener.app.routes}, svc.apis["bbs"]

    def test_default_off(self):
        from cfg.web_cfg import getNew_web_cfg
        self.assertIs(getNew_web_cfg()['bbs']['converse'], False)
        routes, api = self.routes()
        self.assertNotIn('/api/conv/join', routes)
        self.assertFalse(api.converse)

    def test_on(self):
        routes, api = self.routes(converse=True)
        self.assertTrue({'/api/conv/join', '/api/conv/say', '/api/conv/poll', '/api/conv/leave'} <= routes)
        self.assertTrue(api.converse)


class TestCoreLang(unittest.TestCase):
    """ CLEANUP>WEB-3 (AP-10): unreadable station language -> default 1 of gui_lang, logged. """
    def test_error_logged_default(self):
        from unittest import mock
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()
        with mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', side_effect=KeyError('gui_main_parm')):
            with self.assertLogs('PoPT', level='WARNING') as logs:
                self.assertEqual(service._core_lang(), 1)
        self.assertIn('station language not readable (KeyError)', '\n'.join(logs.output))


class TestSetupCheck(unittest.TestCase):
    """ SECURITY>WEB-5: hint 'web_plain' for areas that really listen in clear text on the network. """
    def svc(self, **areas):
        svc = WebService(get_cfg=Cfg(), listener_factory=factory, accounts=MemAccounts())
        for area, (host, tls, proxy) in areas.items():
            svc.listeners[area] = SimpleNamespace(address=(host, 10093), sessions={},
                                                  ssl_ctx=object() if tls else None, cfg={'behind_proxy': proxy})
        self.addCleanup(svc.listeners.clear)
        return svc

    def test_plain_on_net(self):
        hints = service.setup_hints(self.svc(bbs=('192.0.2.5', False, False), sys=('192.0.2.5', False, False)))
        self.assertEqual([(h['check'], h['obj'], h['severity']) for h in hints],
                         [('web_plain', 'bbs', 'warn'), ('web_plain', 'sys', 'alarm')])
        self.assertEqual(hints[1]['ref'], 'service:web_sys')
        self.assertEqual(hints[1]['text_key'], 'sec_hint_web_plain')
        self.assertEqual((hints[0]['args']['host'], hints[0]['args']['port']), ('192.0.2.5', 10093))

    def test_no_hint(self):
        self.assertEqual(service.setup_hints(self.svc(bbs=('127.0.0.1', False, False),      # loopback
                                                      sys=('192.0.2.5', True, False))), [])   # TLS
        self.assertEqual(service.setup_hints(self.svc(bbs=('192.0.2.5', False, True))), [])   # proxy
        self.assertEqual(service.setup_hints(self.svc()), [])                               # nothing runs
        stop_web()
        self.assertEqual(service.setup_hints(), [])                                         # no service

    def test_never_raises(self):
        broken = SimpleNamespace(status=lambda: 1 / 0)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(service.setup_hints(broken), [])

    def test_registered_on_start(self):
        calls = []
        sec = SimpleNamespace(register_check=lambda name, fnc: calls.append((name, fnc)))
        self.addCleanup(stop_web)
        self.addCleanup(register.set_active, None)
        start_web(None, get_cfg=Cfg(), listener_factory=factory, accounts=MemAccounts(), get_security=lambda: sec)
        self.assertEqual(calls, [('web', service.setup_hints)])


class TestApplyWeb(unittest.TestCase):
    """ KOORDINATION>WEB-7: apply after saving, reasons visible, one log line per area. """
    def setUp(self):
        self.addCleanup(register.set_active, None)
        self.addCleanup(stop_web)
        stop_web()

    def test_without_service_none(self):
        self.assertIsNone(service.apply_web())
        self.assertEqual(service.area_problems(), {})

    def test_apply_starts_and_reports(self):
        cfg = Cfg()
        with self.assertLogs('PoPT', level='INFO') as logs:
            start_web(None, get_cfg=cfg, listener_factory=factory, accounts=MemAccounts())
        self.assertTrue(any('Web bbs: off' in line for line in logs.output))
        cfg.value = {'bbs': {'enabled': True, 'host': LOCAL}, 'sys': {'enabled': True, 'host': LOCAL}}
        status = service.apply_web()
        self.assertTrue(status['bbs']['running'])
        self.assertTrue(status['sys']['running'])                   # SYS-Web stage A on loopback
        self.assertEqual(service.area_problems(), {})
        cfg.value = {'bbs': {'enabled': False}}
        self.assertFalse(service.apply_web()['bbs']['running'])
        self.assertEqual(service.area_problems(), {})

    def test_refused_area_listed(self):
        start_web(None, get_cfg=Cfg(bbs={'enabled': True, 'host': '192.0.2.1'}), listener_factory=factory,
                  accounts=MemAccounts())
        self.assertIn('TLS', service.area_problems()['bbs'])

    def test_apply_never_raises(self):
        svc = start_web(None, get_cfg=Cfg(), listener_factory=factory, accounts=MemAccounts())

        def boom():
            raise RuntimeError('cfg broken')
        svc._get_cfg = boom
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertIsNone(service.apply_web())


class TestNotifyHook(unittest.TestCase):
    """ R21c: the owner PN goes to the BBS's web_notify once DEV-BBS has it; injected one wins. """
    def setUp(self):
        self.addCleanup(register.set_active, None)

    def svc(self, popt_core=None, **kw):
        svc = WebService(popt_core, get_cfg=Cfg(bbs={'enabled': True, 'host': LOCAL}),
                         listener_factory=factory, accounts=MemAccounts(), **kw)
        self.addCleanup(svc.stop)
        self.assertEqual(svc.start()['bbs'], '')
        return svc.apis['bbs'].registrations.notify

    def test_bbs_web_notify_used(self):
        sent = []
        bbs = SimpleNamespace(web_notify=lambda call, event, info: sent.append((call, event)))
        hook = self.svc(SimpleNamespace(get_bbs=lambda: bbs))
        hook('MD1ABC', 'web_activated', {})
        self.assertEqual(sent, [('MD1ABC', 'web_activated')])

    def test_injected_notify_wins(self):
        mine = lambda call, event, info: None       # noqa: E731
        bbs = SimpleNamespace(web_notify=lambda *a: None)
        self.assertIs(self.svc(SimpleNamespace(get_bbs=lambda: bbs), notify=mine), mine)

    def test_without_bbs_hook_audit_only(self):
        with self.assertLogs('PoPT', level='INFO') as logs:
            self.assertIsNone(self.svc(SimpleNamespace(get_bbs=lambda: SimpleNamespace())))
        self.assertTrue(any('web_notify missing' in line for line in logs.output))

    def test_without_core_audit_only(self):
        self.assertIsNone(self.svc(None))


if __name__ == '__main__':
    unittest.main()
