"""
Testwache R71 (KOORDINATION, protocol change of the remote GUI, fix/gui-r71-remote-has-query): the login answer
carries the field 'queries' - the queries this login may use. Blind against the order (the spec fern_gui.md is
being brought up to date), harness of test_gui_listener_loopback_r66 (real GuiListener over loopback) and the real
NetClient:
- the field only after a successful login (a failed login answers AuthFailed without it)
- per role (viewer, operator, admin): every listed query is answered afterwards, none is refused for the role or
  as local_only; a higher role lists at least the names of a lower one
- an old server without the field: the client falls back (has_query = its own table), no crash
- an error while building the list: the login goes on, the field empty or missing, no crash
Calls MD<n>xxx, 127.0.0.1.
"""
import cli  # noqa: F401
import time
import unittest
from unittest import mock

from core.ui_port import wire
from test_gui_listener_loopback_r66 import CALL, LOCAL, Env
from test_gui_net_api_r66 import PW

ROLES = {'viewer': 'MD4VIE', 'operator': 'MD4OPE', 'admin': 'MD4ADM'}
REFUSED_FOR_RIGHTS = (401, 403)


class Base(Env):
    def setUp(self):
        super().setUp()
        for role, call in ROLES.items():
            self.acc.users[call] = [role, PW, 'h-' + role, False]

    def names(self, call, c=None):
        status, a, _ = self.login(c or self.conn(), call=call)
        self.assertEqual(status, 200, a)
        return a, a.get('queries')


class Server(Base):
    def test_not_after_a_failed_login(self):
        status, a, _ = self.login(self.conn(), call=ROLES['admin'], pw='falsch-falsch-1')
        self.assertEqual(status, 401)
        self.assertNotIn('queries', a if isinstance(a, dict) else {}, a)

    def test_every_listed_query_is_answered(self):
        for role, call in ROLES.items():
            with self.subTest(role=role):
                c = self.conn()             # the token is bound to the connection of the login
                a, names = self.names(call, c)
                self.assertIsInstance(names, list, a)
                self.assertTrue(names, 'a login may use some queries')
                self.assertEqual(len(names), len(set(names)))
                for name in names:
                    status, b, _ = self.send(c, 'POST', '/gui/v1/query', {'name': name}, a['token'])
                    self.assertNotIn(status, REFUSED_FOR_RIGHTS, (role, name, b))
                    if status == 429:
                        time.sleep(1.0)

    def test_roles_nest(self):
        got = {role: set(self.names(call)[1]) for role, call in ROLES.items()}
        self.assertLessEqual(got['viewer'], got['operator'])
        self.assertLessEqual(got['operator'], got['admin'])

    def test_error_while_building_login_goes_on(self):
        from core.ui_port import queries
        for target in ('names_for', 'role_allows', 'query_allowed'):
            if hasattr(queries, target):
                p = mock.patch.object(queries, target, side_effect=RuntimeError('tw'))
                p.start()
                self.addCleanup(p.stop)
        status, a, _ = self.login(self.conn(), call=ROLES['operator'])
        self.assertEqual(status, 200, 'the login goes on')
        self.assertIn(a.get('queries', []), ([], None), a)


class Client(Base):
    def client(self):
        from core.ui_port.net.client import NetClient
        c = NetClient(LOCAL, self.port, tls=False)
        self.addCleanup(c.close)
        return c

    def login_client(self, call):
        c = self.client()
        got = []
        c.login_async(call, PW, lambda ok, error, info: got.append((ok, error)))
        end = time.monotonic() + 5
        while time.monotonic() < end and not (got and c.state == 'connected'):
            c.poll()
            time.sleep(0.01)
        self.assertTrue(got and got[0][0], got)
        return c

    def has(self, client, name):
        from gui.guiMain import ui_access
        ui_access.note_main_client(client)
        self.addCleanup(ui_access.note_main_client, None)
        return ui_access.has_query(name)

    def test_client_knows_the_list(self):
        c = self.login_client(ROLES['viewer'])
        _a, names = self.names(ROLES['viewer'])
        self.assertTrue(self.has(c, names[0]))
        self.assertFalse(self.has(c, 'zz.no_such_query'))

    def test_old_server_without_the_field(self):
        real = wire.dumps

        def old(obj, *a, **k):
            if isinstance(obj, dict) and 'token' in obj:
                obj = {k2: v for k2, v in obj.items() if k2 != 'queries'}
            return real(obj, *a, **k)
        with mock.patch.object(wire, 'dumps', old):
            c = self.login_client(ROLES['operator'])
            from core.ui_port.queries import QUERIES
            some = next(iter(QUERIES))
            self.assertEqual(self.has(c, some), True, 'fallback: the own table')
            self.assertFalse(self.has(c, 'zz.no_such_query'))


if __name__ == '__main__':
    unittest.main()
