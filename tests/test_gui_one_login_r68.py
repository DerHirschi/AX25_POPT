"""
SECURITY>KOORDINATION-405 S4 (R68, decided by DEV-Koordination; doc/protokolle/fern_gui.md §4.1): at most one remote
GUI login per call - a new login of the same call ends the old one ('replaced'), max_gui counts the other calls only,
a failed login never ends the old one. Plus the KANN of the same review: the dummy check is logged.
Calls MD<n>xxx, addresses RFC 5737.
"""
import threading
import unittest
import unittest.mock

from core.ui_port.net.tokens import TokenStore
from core.ui_port.net.errors import Refused
from test_gui_net_api_r66 import C1, C2, C3, CALL, PW, VIEW, Env


class TestStore(unittest.TestCase):
    def setUp(self):
        self.ended = []
        self.store = TokenStore(max_gui=2, on_end=lambda login, why: self.ended.append((login.call, why)))

    def new(self, call, conn):
        return self.store.new(call, 'operator', None, conn, '192.0.2.5')[0]

    def test_same_call_replaces(self):
        old = self.new(CALL, 'c1')
        new = self.new(CALL, 'c2')
        self.assertEqual(self.ended, [(CALL, 'replaced')])
        self.assertEqual(old.ended, 'replaced')
        self.assertEqual(self.store.logins(), [new])
        self.assertFalse(self.store.bound('c1'))

    def test_one_call_never_holds_two_places(self):
        for n in range(5):
            self.new(CALL, f'c{n}')
        self.assertEqual(len(self.store), 1)
        self.assertTrue(self.store.free(VIEW))
        self.new(VIEW, 'v1')                        # the second place is still free for another call

    def test_full_other_calls_refused_own_call_replaces(self):
        self.new(CALL, 'c1')
        self.new(VIEW, 'v1')
        self.assertFalse(self.store.free('MD4GUI'))
        with self.assertRaises(Refused):
            self.new('MD4GUI', 'x1')
        self.assertEqual(self.ended, [])            # counter-check: a refused login ends nobody
        self.assertTrue(self.store.free(CALL))
        self.new(CALL, 'c2')
        self.assertEqual(self.ended, [(CALL, 'replaced')])
        self.assertEqual(len(self.store), 2)

    def test_parallel_logins_of_one_call_leave_one(self):
        def run(n):
            try:
                self.new(CALL, f'p{n}')
            except Refused:
                pass
        threads = [threading.Thread(target=run, args=(n,)) for n in range(16)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(5)
        self.assertEqual(len(self.store), 1)


class TestApi(Env):
    def test_new_login_ends_the_old_one(self):
        a = self.ok_login(conn=C1)
        b = self.ok_login(conn=C2)
        status, answer = self.req('query', a['token'], {'name': 'channels'}, conn=C1)
        self.assertEqual((status, answer['error']), (401, 'AuthFailed'))
        self.assertEqual(self.req('query', b['token'], {'name': 'channels'}, conn=C2)[0], 200)
        ends = [c for c in self.sec.audits('session_end') if c[5].get('why') == 'replaced']
        self.assertEqual([(c[3], c[5]['role']) for c in ends], [(CALL, 'operator')])
        self.assertNotIn(a['client_id'], [lg.client_id for lg in self.api.store.logins()])

    def test_failed_login_keeps_the_old_one(self):
        a = self.ok_login(conn=C1)
        self.assertEqual(self.login(conn=C2, pw='wrong-secret-77')[0], 401)
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'}, conn=C1)[0], 200)
        self.assertEqual(self.sec.audits('session_end'), [])

    def test_viewer_cannot_lock_out_the_admin(self):
        api = self.make_api(max_gui=2)
        self.acc.users['MD5ADM'] = ['admin', PW, 'h5', False]
        for conn in (C1, C2, C3, 'conn-d', 'conn-e'):
            self.ok_login(api=api, conn=conn, call=VIEW)       # stolen viewer password, many logins
        self.assertEqual(len(api.store), 1)
        self.ok_login(api=api, conn='conn-f', call='MD5ADM')
        self.assertEqual(len(api.store), 2)

    def test_other_calls_still_counted(self):
        api = self.make_api(max_gui=1)
        self.ok_login(api=api, conn=C1)
        status, answer = self.login(api=api, conn=C2, call=VIEW)
        self.assertEqual((status, answer['error']), (403, 'Refused'))
        self.assertEqual(self.login(api=api, conn=C3)[0], 200)            # the own call replaces

    def test_dummy_failure_logged(self):        # KANN: no silent except in GuiApi._dummy (B-0318)
        with unittest.mock.patch('ax25.ax25_ports.telnet.telnet_auth.dummy_verify',
                                 side_effect=RuntimeError('broken')):
            self.assertEqual(self.login(call='?', pw='x')[0], 401)     # not a call: the dummy check
        self.assertTrue(any('dummy password check failed (RuntimeError)' in t for t in self.log.lines),
                        self.log.lines)


if __name__ == '__main__':
    unittest.main()
