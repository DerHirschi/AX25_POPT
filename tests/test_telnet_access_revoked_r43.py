"""
T7 (R42 rights hunt, KOORDINATION>TELNET-33): a running telnet session was never checked against the telnet
access of its call - mode off, password removed or replaced, user DB block, call block list: the session went on.
Now the server checks every online session (every ACCESS_CHECK_SEC and before input): narrowed access ends it with
'*** Telnet access withdrawn. Bye.', input after that runs nothing, the logout says by=revoked. A wider access
(password -> call) keeps it. Example values only (calls MD..., loopback).
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet import telnet_auth
from ax25.ax25_ports.telnet.telnet_server import TelnetAuthenticator, ACCESS_CHECK_SEC
from tests import test_telnet_dauerbetrieb as dauer

PW_CALL = 'MD1TSR'
PASSWORD = 'Tst-t7-4711'


class _Stack(dauer._Stack):
    def runTest(self):
        pass


class TestRemoteAccessOff(unittest.TestCase):
    def test_switch(self):
        from UserDB.rights_manager import remote_access_off
        for value, off in ((True, False), (False, True), (None, True), (0, True)):
            with self.subTest(value):
                self.assertIs(remote_access_off({'remote_access_allowed': value}), off)
        self.assertIs(remote_access_off({}), False)                  # default: on (ab Werk an)

    def test_mode_of(self):
        auth = TelnetAuthenticator(SimpleNamespace(node_station=lambda: 'MD1NOD', telnet_cfg={'guest_login': True}),
                                   None)
        with mock.patch('UserDB.rights_manager.remote_access_off', return_value=True):
            self.assertEqual(auth.mode_of('MD1ABC'), 'blocked')
        with mock.patch('UserDB.rights_manager.remote_access_off', side_effect=RuntimeError('cfg')), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(auth.mode_of('MD1ABC'), 'unknown')      # fail closed


class TestRunningSession(unittest.TestCase):
    def setUp(self):
        self.stack = _Stack()
        self.stack.setUp()
        self.addCleanup(self.stack.tearDown)
        self.db = self.stack.port._popt_handler.userDB

    def entry(self, call):
        return self.db.get_entry(call, add_new=True)

    def password_login(self):
        entry = self.entry(PW_CALL)
        telnet_auth.apply_password(entry, PASSWORD, iterations=1000)
        telnet_auth.set_access(entry, 'password')
        c = dauer.Client(self.stack.addr)
        self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
        c.send(PW_CALL.lower().encode() + b'\r\n')
        self.assertIsNotNone(c.read_until(b'Password: ', timeout=5))
        c.send(PASSWORD.encode() + b'\r\n')
        self.assertIsNotNone(c.read_until(b')>', timeout=10))
        return c

    def assert_ended(self, c):
        got = c.read_until(b'access withdrawn', timeout=ACCESS_CHECK_SEC + 5)
        self.assertIsNotNone(got, c.buf[-200:])
        self.assertTrue(c.closed(10))
        self.stack.assert_all_gone()
        logouts = [e for e in self.stack.log.recent(0) if e['k'] == 'logout']
        self.assertEqual((logouts[-1].get('d') or {}).get('by'), 'revoked')

    def test_call_access_switched_off(self):
        c = self.stack.login(dauer.USERS[0])
        try:
            telnet_auth.set_access(self.entry(dauer.USERS[0]), 'off')
            self.assert_ended(c)
        finally:
            c.close()

    def test_user_db_block(self):
        c = self.stack.login(dauer.USERS[1])
        try:
            self.entry(dauer.USERS[1]).blocked = True
            self.assert_ended(c)
        finally:
            self.entry(dauer.USERS[1]).blocked = False
            c.close()

    def test_rights_block_list(self):
        # RECHTE>TELNET-3: the block list of the rights editor (A23, --rights-block), base call matches the SSID
        from cfg.popt_config import POPT_CFG
        c = self.stack.login(dauer.USERS[3])
        try:
            rights = dict(POPT_CFG.global_rights, block_list=[dauer.USERS[3].split('-')[0]])
            with mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                                   return_value=rights):
                self.assert_ended(c)
        finally:
            c.close()

    def test_rights_block_list_refuses_the_login(self):
        from cfg.popt_config import POPT_CFG
        rights = dict(POPT_CFG.global_rights, block_list=[dauer.USERS[4]])
        with mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock, return_value=rights):
            c = dauer.Client(self.stack.addr)
            try:
                self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
                c.send(dauer.USERS[4].lower().encode() + b'\r\n')
                got = c.read_until(b'Call: ', timeout=10) or c.buf
                self.assertNotIn(b')>', got)
            finally:
                c.close()
        oks = [e for e in self.stack.log.recent(0) if e['k'] == 'login_ok' and e.get('c') == dauer.USERS[4]]
        self.assertEqual(oks, [], 'the telnet login itself is refused, not only the node link')

    def _remote_off(self):
        from cfg.popt_config import POPT_CFG
        rights = dict(POPT_CFG.global_rights, remote_access_allowed=False)
        return mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock, return_value=rights)

    def test_remote_access_switched_off_ends_the_session(self):
        """ E12.60: "Remote-Zugriff grundsätzlich erlaubt" off ends online sessions with MSG_REVOKED (call and
            password login), no silent fall back, no failed logins counted """
        c = self.stack.login(dauer.USERS[5])
        p = self.password_login()
        try:
            with self._remote_off():
                self.assert_ended(c)
                got = p.read_until(b'access withdrawn', timeout=ACCESS_CHECK_SEC + 5)
                self.assertIsNotNone(got, p.buf[-200:])
                self.assertTrue(p.closed(10))
            fails = [e for e in self.stack.log.recent(0) if e['k'] == 'login_fail']
            self.assertEqual(fails, [])
        finally:
            c.close()
            p.close()

    def test_remote_access_switched_off_refuses_the_login(self):
        with self._remote_off():
            c = dauer.Client(self.stack.addr)
            try:
                self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
                c.send(dauer.USERS[6].lower().encode() + b'\r\n')
                got = c.read_until(b'Call: ', timeout=10) or c.buf
                self.assertNotIn(b')>', got)
            finally:
                c.close()
        oks = [e for e in self.stack.log.recent(0) if e['k'] == 'login_ok' and e.get('c') == dauer.USERS[6]]
        self.assertEqual(oks, [])
        c = self.stack.login(dauer.USERS[6])            # switched on again: the login goes
        c.close()

    def test_own_ssid_entry_blocked(self):
        call = dauer.USERS[5] + '-7'
        self.entry(dauer.USERS[5])
        c = self.stack.login(call)
        try:
            own = self.db.get_entry(call, add_new=True, with_ssid=True)      # an entry of its own for the SSID
            self.assertIsNot(own, self.entry(dauer.USERS[5]))
            self.db.db[call] = own              # the test DB holds new calls (volatile entry): store it
            self.addCleanup(self.db.db.pop, call, None)
            own.blocked = True
            self.assert_ended(c)
        finally:
            c.close()

    def test_password_removed(self):
        c = self.password_login()
        try:
            telnet_auth.clear_password(self.entry(PW_CALL))
            self.assert_ended(c)
        finally:
            c.close()

    def test_password_replaced(self):
        c = self.password_login()
        try:
            telnet_auth.apply_password(self.entry(PW_CALL), 'Tst-t7-neu-0815', iterations=1000)
            self.assert_ended(c)
        finally:
            c.close()

    def test_input_after_withdrawal_runs_nothing(self):
        c = self.stack.login(dauer.USERS[2])
        try:
            time.sleep(0.7)                      # past the input check gap
            telnet_auth.set_access(self.entry(dauer.USERS[2]), 'off')
            c.send(b'ECHO must-not-run\r\n')
            self.assertIsNotNone(c.read_until(b'access withdrawn', timeout=5))
            c.closed(10)
            self.assertNotIn(b'must-not-run', c.buf)
        finally:
            c.close()
        self.stack.assert_all_gone()

    def test_wider_access_keeps_the_session(self):
        c = self.password_login()
        try:
            telnet_auth.set_access(self.entry(PW_CALL), 'call')
            time.sleep(ACCESS_CHECK_SEC + 1)
            c.send(b'ECHO still-online\r\n')
            self.assertIsNotNone(c.read_until(b'still-online', timeout=5))
            self.assertNotIn(b'withdrawn', c.buf)
        finally:
            c.close()


class FakeDB:
    def __init__(self, **entries):
        self.db = entries

    def get_entry(self, call, add_new=False):
        return self.db.get(call)


class TestStillAllowed(unittest.TestCase):
    def auth(self, entry, guest=False, blocked_list=False):
        port = SimpleNamespace(telnet_cfg=dict(guest_login=guest), node_station=lambda: 'MD1NOD')
        return TelnetAuthenticator(port, FakeDB(MD2ABC=entry) if entry is not None else FakeDB(),
                                   call_block_state=lambda call: 2 if blocked_list else 0)

    def test_matrix(self):
        pw = telnet_auth.hash_password('geheim1', iterations=1000)
        password = SimpleNamespace(telnet_access='password', blocked=False, telnet_pw_hash=pw)
        auth = self.auth(password)
        fp = auth.password_fingerprint('MD2ABC')
        self.assertTrue(auth.still_allowed('MD2ABC', 'password', fp))
        self.assertFalse(auth.still_allowed('MD2ABC', 'password', 'other'))
        self.assertFalse(auth.still_allowed('MD2ABC', 'call', ''))          # call -> password: narrower
        self.assertFalse(self.auth(password, blocked_list=True).still_allowed('MD2ABC', 'password', fp))
        call = SimpleNamespace(telnet_access='call', blocked=False, telnet_pw_hash=None)
        self.assertTrue(self.auth(call).still_allowed('MD2ABC', 'call', ''))
        self.assertTrue(self.auth(call).still_allowed('MD2ABC', 'password', fp))     # wider
        self.assertTrue(self.auth(None, guest=True).still_allowed('MD2ABC', 'guest', ''))
        self.assertFalse(self.auth(None, guest=False).still_allowed('MD2ABC', 'guest', ''))   # guests off
        self.assertFalse(self.auth(call, guest=True).still_allowed('MD2ABC', 'guest', ''))    # now configured


if __name__ == '__main__':
    unittest.main()
