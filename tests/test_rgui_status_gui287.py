import cli  # noqa: F401  (import order: avoids circular imports)
""" GUI-287 (KOORDINATION, SECURITY conditions via DEV-GUI): rgui.status - the remote GUI icon of the main window.
listener on/off and the number of remote GUI logins for every role; the login rows (call, role, since) only for an
admin who asks - the core reads the asker's role from its client record, never from the request. No address,
token, fingerprint, session or client id, origin, user agent; since in whole minutes. Counter-check: without the
role check test_viewer_and_operator_see_no_calls is red, with a raw field test_nothing_raw_goes_out. Tk-free, the
listener is a stand-in; calls MD<n>xxx, addresses RFC 5737. """
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from core.ui_port import areas
from core.ui_port.clients import registry
from core.ui_port.queries import QUERIES

RAW = ('ip', 'token_hash', 'ticket_hash', 'fingerprint', 'session', 'client_id', 'conn_key', 'resume_hash',
       'origin', 'user_agent', 'tls')


def setUpModule():
    areas.load()


class Login:
    def __init__(self, call, role, age_s, ended=''):
        self.call, self.role, self.ended = call, role, ended
        self.created = time.monotonic() - age_s
        self.ip = '198.51.100.23'
        self.token_hash = 'ab' * 32
        self.ticket_hash = 'cd' * 32
        self.fingerprint = 'ef' * 32
        self.session = NS(client_id='net7')
        self.client_id = 'net7'
        self.conn_key = ('198.51.100.23', 10093)
        self.resume_hash = '12' * 32
        self.origin = 'net'
        self.user_agent = 'PoPT/x'
        self.tls = True


class Store:
    def __init__(self, logins):
        self._logins = logins

    def logins(self):
        return list(self._logins)


class _Base(unittest.TestCase):
    def setUp(self):
        self.core = NS()
        self.logins = [Login('MD2ADM', 'admin', 3700), Login('MD3VWR', 'viewer', 125),
                       Login('MD4END', 'operator', 10, ended='logout')]
        self.listening = True
        service = NS(listeners={})
        self.service = service
        p = mock.patch('web.service.get_web_service', lambda: self.service)
        p.start()
        self.addCleanup(p.stop)

    def ask(self, origin, role):
        if self.service is not None:
            self.service.listeners = {'gui': NS(_api=NS(store=Store(self.logins)))} if self.listening else {}
        rec = registry(self.core).register(origin, role, 'MD9ASK' if origin == 'net' else '')
        return QUERIES['rgui.status'].call(self.core, rec.id, {})


class Shape(_Base):
    def test_registered_open_to_every_role(self):
        q = QUERIES['rgui.status']
        self.assertEqual(q.role, 'viewer')
        self.assertFalse(q.local_only)
        self.assertTrue(q.with_client)
        self.assertFalse(q.slow)

    def test_admin_sees_call_role_since(self):
        out = self.ask('net', 'admin')
        self.assertEqual(out['listener'], 'on')
        self.assertEqual(out['count'], 2)                   # an ended login is no longer there
        self.assertEqual([r['call'] for r in out['logins']], ['MD2ADM', 'MD3VWR'])
        self.assertEqual([r['role'] for r in out['logins']], ['admin', 'viewer'])
        for row in out['logins']:
            self.assertEqual(set(row), {'call', 'role', 'since'})
            self.assertEqual(row['since'] % 60, 0)          # whole minutes
            self.assertLessEqual(abs(row['since'] - time.time()), 3700 + 120)

    def test_local_gui_is_admin(self):
        self.assertIn('logins', self.ask('local', 'admin'))

    def test_viewer_and_operator_see_no_calls(self):
        for role in ('viewer', 'operator'):
            with self.subTest(role=role):
                out = self.ask('net', role)
                self.assertEqual(set(out), {'listener', 'count'})
                self.assertEqual(out['count'], 2)
                self.assertNotIn('MD2ADM', repr(out))

    def test_nothing_raw_goes_out(self):
        text = repr(self.ask('net', 'admin'))
        for value in ('198.51.100.23', 'ab' * 32, 'cd' * 32, 'ef' * 32, '12' * 32, 'net7', 'PoPT/x', '10093'):
            with self.subTest(value=value):
                self.assertNotIn(value, text)
        for row in self.ask('net', 'admin')['logins']:
            self.assertFalse(set(row) & set(RAW))

    def test_listener_off(self):
        self.listening = False
        self.assertEqual(self.ask('net', 'admin'), {'listener': 'off', 'count': 0, 'logins': []})
        self.assertEqual(self.ask('net', 'viewer'), {'listener': 'off', 'count': 0})

    def test_no_web_service(self):
        self.service = None
        self.assertEqual(self.ask('net', 'viewer'), {'listener': 'off', 'count': 0})

    def test_odd_values_cleaned(self):
        self.logins = [Login('MD2\x1b[31mX' + 'Y' * 40, 'root', 10)]
        row = self.ask('net', 'admin')['logins'][0]
        self.assertNotIn('\x1b', row['call'])
        self.assertLessEqual(len(row['call']), 12)
        self.assertEqual(row['role'], '')                   # not a role of ROLES

    def test_unknown_client_no_rows(self):
        self.service.listeners = {'gui': NS(_api=NS(store=Store(self.logins)))}
        self.assertNotIn('logins', QUERIES['rgui.status'].call(self.core, 'net999', {}))


if __name__ == '__main__':
    unittest.main()
