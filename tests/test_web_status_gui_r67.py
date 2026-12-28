""" KOORDINATION>CORE-116: WebService.status() knows the remote GUI listener 'gui' once it is configured (or runs),
with the fields of the other areas, so area_problems() and the web warning icon see a gui listener that is
switched on but does not start. GUI>CORE-18: the query web.status gives status() (admin, local only).
Invented addresses (RFC 5737), port 10093. """
import cli  # noqa: F401  (import order)

import unittest
from types import SimpleNamespace
from unittest import mock

from web import register, service
from web.service import WebService, area_problems
from tests.test_web_register import MemAccounts
from tests.test_web_service import Cfg, factory

FIELDS = {'running', 'address', 'sessions', 'problem', 'tls', 'loopback', 'proxy',
          'runtime'}    # CORE-180: '' or the variant of the remote GUI switched on for this start only


class TestGuiArea(unittest.TestCase):
    def setUp(self):
        self.addCleanup(register.set_active, None)

    def svc(self, **areas):
        svc = WebService(get_cfg=Cfg(**areas), listener_factory=factory, accounts=MemAccounts())
        self.addCleanup(svc.stop)
        svc._cfg = svc._get_cfg()
        return svc

    def test_not_configured_no_gui_entry(self):
        self.assertNotIn('gui', self.svc().status())

    def test_switched_on_but_not_started_is_a_problem(self):
        svc = self.svc(gui={'enabled': True, 'host': '192.0.2.7', 'port': 10093})
        svc.problems['gui'] = 'another address only with TLS'
        st = svc.status()['gui']
        self.assertEqual(set(st), FIELDS)
        self.assertEqual((st['running'], st['address'], st['sessions'], st['tls'], st['loopback'], st['proxy']),
                         (False, None, 0, False, False, False))
        self.assertEqual(area_problems(svc), {'gui': 'another address only with TLS'})

    def test_switched_off_is_no_problem(self):
        svc = self.svc(gui={'enabled': False})
        svc.problems['gui'] = 'off'
        self.assertEqual(svc.status()['gui']['problem'], 'off')
        self.assertEqual(area_problems(svc), {})

    def test_running_counts_its_remote_guis(self):
        svc = self.svc(gui={'enabled': True, 'host': '127.0.0.1', 'port': 10093})
        svc.listeners['gui'] = SimpleNamespace(address=('127.0.0.1', 10093), sessions={'unused': 1}, ssl_ctx=object(),
                                               cfg={}, _api=SimpleNamespace(store=[1, 2]))
        svc.problems['gui'] = ''
        st = svc.status()['gui']
        self.assertEqual((st['running'], st['sessions'], st['tls'], st['loopback'], st['proxy']),
                         (True, 2, True, True, False))
        svc.listeners.clear()

    def test_unreadable_count_is_zero(self):
        svc = self.svc(gui={'enabled': True})
        svc.listeners['gui'] = SimpleNamespace(address=None, ssl_ctx=None, cfg={}, _api=None)
        self.assertEqual(svc.status()['gui']['sessions'], 0)
        svc.listeners.clear()


class TestWebStatusQuery(unittest.TestCase):
    def test_registered_admin_local_only(self):
        from core.ui_port import queries
        import core.ui_port.settings_port  # noqa: F401  (registers)
        q = queries.QUERIES['web.status']
        self.assertEqual(q.role, 'admin')
        self.assertNotEqual(q.local_only, False)
        self.assertFalse(q.slow)

    def test_answer(self):
        from core.ui_port.settings_port import _web_status
        with mock.patch.object(service, 'get_web_service', return_value=None):
            self.assertIsNone(_web_status(None))
        svc = SimpleNamespace(status=lambda: {'bbs': {'running': False}})
        with mock.patch.object(service, 'get_web_service', return_value=svc):
            self.assertEqual(_web_status(None), {'bbs': {'running': False}})


class TestWebAreaLocalOnly(unittest.TestCase):
    """ KOORDINATION>CORE-117: web.* stays local - the area runs the remote GUI's own listener """
    def test_prefix(self):
        from core.ui_port.commands import LOCAL_ONLY_PREFIXES
        self.assertIn('web.', LOCAL_ONLY_PREFIXES)

    def test_a_later_net_name_is_refused_at_registration(self):
        from core.ui_port.commands import command, COMMANDS
        from core.ui_port.queries import query, QUERIES
        with self.assertRaises(ValueError):
            command('web.r67_probe_cmd', role='admin', local_only=False, args={})(lambda core: None)
        with self.assertRaises(ValueError):
            query('web.r67_probe_query', role='admin', local_only=False)(lambda core: None)
        self.assertNotIn('web.r67_probe_cmd', COMMANDS)
        self.assertNotIn('web.r67_probe_query', QUERIES)

    def test_status_refused_from_the_net(self):
        from core.ui_port.commands import CommandRefused
        from core.ui_port.queries import run_query
        from tests.test_ui_port_s2_facade import cid, fake_core
        core = fake_core({})
        self.addCleanup(core.ui_jobs.stop, 2.0)
        with self.assertRaises(CommandRefused):
            run_query(core, 'net', 'operator', 'web.status', {}, client=cid(core, 'net', 'operator'))  # admin: S4


if __name__ == '__main__':
    unittest.main()
