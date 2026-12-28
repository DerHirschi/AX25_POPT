"""
TB-FG-2 (R75 report remote GUI under a bad network, SECURITY>WEB-81, fern_gui.md §4.2a): a login survives a stall of
its control connection for RESUME_S and goes on on a new connection with its single-use resume secret - no password.

  * the login answer carries 'resume' (43 characters, never logged) and 'resume_s'; the store keeps only its hash;
  * control connection closed: the login is detached (no request, no events), not ended; after resume_s it ends
    ('connection_closed'); idle_s / max_s go on, a resume does not reset them;
  * resume: a new token, ticket and secret, the old ones are void, the old (half open) connections are dropped
    (SOLL 1), the event stream is new ('resync': True), the step-up is gone (MUSS 2), the account is checked again
    (SOLL 2: a changed account ends it);
  * MUSS 1: a login over TLS resumes only over TLS; without TLS only from the same address group; with TLS another
    address is allowed with audit ip_changed and a notice;
  * always the same answer (401 AuthFailed); an unknown secret counts into the login brake, a known old one not;
  * remote off, logout, replaced, a changed account end the login for good: no resume.

Counter check: on 7e40fe630 there is no 'resume' way and a closed control connection ends the login (every test here
fails). Calls MD<n>xxx, addresses RFC 5737 and loopback.
"""
import socket
import time
import unittest
from unittest import mock

from core.ui_port.clients import registry
from core.ui_port.net import RESUME_S
from core.ui_port.net import tokens as tokens_mod
from core.ui_port.net.api import RESUME_FAILED
from core.ui_port.net.tokens import TokenStore, clamp_resume, ip_group
from test_gui_net_api_r66 import CALL, IP, Env, C1, C2, C3
from test_gui_secret_read_wire_r69 import ADM_PW, Q, VALUE, Wire

NET_A = '192.0.2.10'
NET_B = '198.51.100.20'


class ResumeEnv(Env):
    def resume(self, secret, conn=C2, ip=IP, api=None, **extra):
        body = {'proto': ['gui/1'], 'resume': secret}
        body.update(extra)
        return (api or self.api).resume(body, conn, ip)

    def ok_resume(self, secret, **kw):
        status, answer = self.resume(secret, **kw)
        self.assertEqual(status, 200, answer)
        return answer

    def assert_refused(self, status, answer):
        self.assertEqual((status, answer.get('error'), answer.get('msg')), (401, 'AuthFailed', RESUME_FAILED))
        self.assertNotIn('token', answer)

    def fail_why(self):
        return [c[5].get('why') for c in self.sec.audits('resume_fail')]


class TestSecret(ResumeEnv):
    def test_login_gives_a_secret(self):
        a = self.ok_login()
        self.assertEqual(len(a['resume']), 43)
        self.assertNotIn(a['resume'], (a['token'], a['ticket']))
        self.assertEqual(a['resume_s'], RESUME_S)
        login = self.api.store.logins()[0]
        self.assertEqual(login.resume_hash, tokens_mod._hash(a['resume']))      # only the hash
        self.assert_no_secrets(a['resume'])

    def test_resume_off(self):
        api = self.make_api(resume_s=0)
        a = self.ok_login(api=api)
        self.assertEqual((a['resume'], a['resume_s']), ('', 0))
        api.conn_closed(C1)
        self.assertEqual(len(api.store), 0)                 # as before: the login ends with its connection
        self.assert_refused(*self.resume('x' * 43, api=api))

    def test_clamp(self):
        self.assertEqual([clamp_resume(v) for v in (1, 10, 60, 120, 999, 0, -5, 'x', None, float('nan'))],
                         [10.0, 10.0, 60.0, 120.0, 120.0, 0.0, 0.0, 60.0, 60.0, 60.0])

    def test_ip_group(self):
        self.assertEqual(ip_group('192.0.2.1'), '192.0.2.1')
        self.assertEqual(ip_group('::ffff:192.0.2.1'), '192.0.2.1')
        self.assertEqual(ip_group('2001:db8:1:2::5'), ip_group('2001:db8:1:2::99'))
        self.assertNotEqual(ip_group('2001:db8:1:2::5'), ip_group('2001:db8:1:3::5'))
        self.assertEqual(ip_group('bad'), 'bad')


class TestDetach(ResumeEnv):
    def setUp(self):
        super().setUp()
        self.a = self.ok_login()

    def test_closed_control_connection_detaches(self):
        self.api.conn_closed(C1)
        self.assertEqual(len(self.api.store), 1)
        login = self.api.store.logins()[0]
        self.assertIsNotNone(login.detached)
        self.assertIsNone(login.conn_key)
        self.assertFalse(self.api.store.bound(C1))
        status, _ = self.req('query', self.a['token'], {'name': 'ui.status'}, conn=C1)
        self.assertEqual(status, 401)                       # no request while detached

    def test_ends_after_resume_s(self):
        self.api.conn_closed(C1)
        self.clock.t += RESUME_S + 1
        self.api.tick()
        self.assertEqual(len(self.api.store), 0)
        self.assert_refused(*self.resume(self.a['resume']))
        self.assertEqual(self.fail_why(), ['ended'])
        self.assertEqual(self.sec.reports('login_fail'), [])     # a known old secret counts into no brake

    def test_resume_in_time(self):
        self.api.conn_closed(C1)
        self.clock.t += RESUME_S - 1
        b = self.ok_resume(self.a['resume'])
        self.assertTrue(b['resync'])
        self.assertEqual((b['role'], b['client_id']), ('operator', self.a['client_id']))
        self.assertEqual(len(self.sec.audits('resume_ok')), 1)
        self.assertIs(self.sec.audits('resume_ok')[0][5]['ip_changed'], False)
        self.assertIn('tls', self.sec.audits('resume_ok')[0][5])
        status, _ = self.req('query', b['token'], {'name': 'ui.status'}, conn=C2)
        self.assertNotEqual(status, 401)
        self.assert_no_secrets(self.a['resume'], b['resume'], b['token'])

    def test_idle_not_reset_by_resume(self):
        self.clock.t += 800                     # idle_s 900: 800 s without a request
        self.api.conn_closed(C1)
        b = self.ok_resume(self.a['resume'])
        self.api.conn_closed(C2)
        self.clock.t += 50
        c = self.ok_resume(b['resume'], conn=C3)
        self.clock.t += 60                      # 910 s since the last real request
        self.api.tick()
        self.assertEqual(len(self.api.store), 0)
        self.assertEqual(self.api.store.ended_why(c['token']), 'idle')


class TestResume(ResumeEnv):
    def setUp(self):
        super().setUp()
        self.a = self.ok_login()
        self.api.conn_closed(C1)

    def test_single_use(self):
        b = self.ok_resume(self.a['resume'])
        self.assertNotEqual(b['token'], self.a['token'])
        self.assertNotEqual(b['resume'], self.a['resume'])
        self.assertNotEqual(b['ticket'], self.a['ticket'])
        self.api.conn_closed(C2)
        status, _ = self.req('query', self.a['token'], {'name': 'ui.status'}, conn=C3)
        self.assertEqual(status, 401)                                       # the old token is void
        self.ok_resume(b['resume'], conn=C3)                                # the new secret works

    def test_used_secret_again_ends_the_login(self):
        """ CORE>WEB-12 SOLL 1 / KANN 1: a replay of a used secret - a copy is around: the login ends, reported as
        token_reuse, never into the brake """
        b = self.ok_resume(self.a['resume'])
        self.assert_refused(*self.resume(self.a['resume'], conn=C3))
        self.assertEqual(self.fail_why(), ['reused'])
        self.assertEqual(len(self.api.store), 0)
        self.assertEqual(self.api.store.ended_why(b['token']), 'resume_misuse')
        self.assertEqual(len(self.sec.reports('token_reuse')), 1)
        self.assertEqual(self.sec.reports('login_fail'), [])
        status, _ = self.req('query', b['token'], {'name': 'ui.status'}, conn=C2)
        self.assertEqual(status, 401)
        self.assert_refused(*self.resume(b['resume'], conn='conn-d'))       # the new secret is void too
        self.assertEqual(self.fail_why()[-1], 'ended')

    def test_new_ticket_attaches(self):
        b = self.ok_resume(self.a['resume'])
        status, c = self.req('events/attach', b['token'], {'ticket': b['ticket']}, conn=C3)
        self.assertEqual(status, 200, c)
        self.assertEqual(c['seq'], 0)       # a new stream: the client resyncs

    def test_unknown_secret_braked_same_answer(self):
        for bad in ('x' * 43, '', None, 5, 'y' * 300):
            with self.subTest(bad=bad):
                self.assert_refused(*self.resume(bad))
        self.assertEqual(len(self.sec.reports('login_fail')), 5)
        self.assertEqual(set(self.fail_why()), {'unknown'})
        self.ok_resume(self.a['resume'])                                    # the real one still works

    def test_brake_waiting(self):
        self.sec.wait_ip = 30.0
        self.assert_refused(*self.resume(self.a['resume']))
        self.assertEqual(self.fail_why(), ['waiting'])
        self.sec.wait_ip = 0.0
        self.ok_resume(self.a['resume'])

    def test_bound_connection_refused(self):
        other = self.ok_login(call='MD2GUI', conn=C2)
        self.assert_refused(*self.resume(self.a['resume'], conn=C2))
        self.assertEqual(self.fail_why(), ['bound'])
        self.assertTrue(other['token'])

    def test_protocol_and_body(self):
        status, b = self.api.resume({'resume': self.a['resume'], 'proto': ['gui/9']}, C2, IP)
        self.assertEqual((status, b['error']), (409, 'ProtocolMismatch'))
        status, b = self.api.resume([1], C2, IP)
        self.assertEqual(status, 400)
        self.ok_resume(self.a['resume'])

    def test_remote_off_no_resume(self):
        self.lock.locked = True
        status, b = self.resume(self.a['resume'])
        self.assertEqual(status, 503)
        self.lock.locked = False
        self.lock.gen += 1                  # "remote off" happened meanwhile: the login is gone for good
        self.assert_refused(*self.resume(self.a['resume']))
        self.assertEqual(len(self.api.store), 0)

    def test_account_changed_no_resume(self):
        self.acc.users[CALL][2] = 'h1-new'          # a new password hash: another fingerprint (SOLL 2)
        self.assert_refused(*self.resume(self.a['resume']))
        self.assertEqual(self.fail_why(), ['account_changed'])
        self.assertEqual(len(self.api.store), 0)

    def test_account_off_no_resume(self):
        self.acc.users[CALL][3] = True
        self.assert_refused(*self.resume(self.a['resume']))
        self.assertEqual(len(self.api.store), 0)

    def test_replaced_no_resume(self):
        self.ok_login(conn=C3)                      # a new login of the same call
        self.assert_refused(*self.resume(self.a['resume']))
        self.assertEqual(self.fail_why(), ['ended'])

    def test_logout_no_resume(self):
        b = self.ok_resume(self.a['resume'])
        status, _ = self.req('logout', b['token'], conn=C2)
        self.assertEqual(status, 200)
        self.assert_refused(*self.resume(b['resume'], conn=C3))


class TestHalfOpen(ResumeEnv):
    """ SOLL 1: the old connection is still (half) open when the resume comes - it is dropped at once """

    def test_old_connections_dropped(self):
        dropped = []
        self.api.drop_conn = dropped.append
        a = self.ok_login()
        status, _ = self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn='conn-ev')
        self.assertEqual(status, 200)
        b = self.ok_resume(a['resume'], conn=C2)        # no conn_closed(C1) before: the stall was on the client side
        self.assertEqual(sorted(dropped), sorted([C1, 'conn-ev']))
        self.assertFalse(self.api.store.bound(C1))
        self.assertFalse(self.api.store.bound('conn-ev'))
        status, _ = self.req('query', a['token'], {'name': 'ui.status'}, conn=C1)
        self.assertEqual(status, 401)
        self.api.conn_closed(C1)                        # its late close changes nothing
        self.assertEqual(len(self.api.store), 1)
        status, _ = self.req('query', b['token'], {'name': 'ui.status'}, conn=C2)
        self.assertNotEqual(status, 401)

    def test_detach_drops_event_connection(self):
        dropped = []
        self.api.drop_conn = dropped.append
        a = self.ok_login()
        self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn='conn-ev')
        self.api.conn_closed(C1)
        self.assertEqual(dropped, ['conn-ev'])

    def test_drop_runs_outside_the_store_lock(self):
        seen = []
        self.api.drop_conn = lambda key: seen.append(self.api.store._lock._is_owned())
        a = self.ok_login()
        self.ok_resume(a['resume'], conn=C2)
        self.assertEqual(seen, [False])


class TestTransport(ResumeEnv):
    """ MUSS 1: the rules of the new connection """

    def test_tls_login_no_resume_without_tls(self):
        a = self.ok_login()                      # the default api: tls=True
        self.api.conn_closed(C1)
        self.api.tls = False                     # the same store behind a listener without TLS
        self.assert_refused(*self.resume(a['resume']))
        self.assertEqual(self.fail_why(), ['tls'])
        self.assertEqual(len(self.api.store), 0)         # SECURITY>WEB-83 KANN 1: the right secret, wrong way: ended
        self.assertEqual(self.api.store.ended_why(a['token']), 'resume_misuse')
        self.api.tls = True
        self.assert_refused(*self.resume(a['resume']))
        self.assertEqual(self.sec.reports('login_fail'), [])
        self.assertEqual(len([c for c in self.sec.calls if c[0] == 'notice' and c[1][1] == 'resume_misuse']), 1)

    def test_without_tls_same_group_only(self):
        api = self.make_api(tls=False, clear_net=True)
        a = self.ok_login(api=api, ip=NET_A)
        api.conn_closed(C1)
        self.assert_refused(*self.resume(a['resume'], api=api, ip=NET_B))
        self.assertEqual(self.fail_why(), ['ip'])
        self.assertEqual(len(api.store), 0)              # read along without TLS: the login ends (WEB-83 KANN 1)
        self.assert_refused(*self.resume(a['resume'], api=api, ip=NET_A))
        self.assertEqual(self.sec.reports('login_fail'), [])

    def test_without_tls_same_address_resumes(self):
        api = self.make_api(tls=False, clear_net=True)
        a = self.ok_login(api=api, ip=NET_A)
        api.conn_closed(C1)
        b = self.ok_resume(a['resume'], api=api, ip=NET_A)
        self.assertIs(self.sec.audits('resume_ok')[0][5]['tls'], False)
        self.assertTrue(b['token'])

    def test_with_tls_other_address_audited_and_noticed(self):
        a = self.ok_login(ip=NET_A)
        self.api.conn_closed(C1)
        self.ok_resume(a['resume'], ip=NET_B)
        audit = self.sec.audits('resume_ok')[0]
        self.assertEqual((audit[3], audit[4], audit[5]['ip_changed'], audit[5]['tls']), (CALL, NET_B, True, True))
        notices = [c for c in self.sec.calls if c[0] == 'notice' and c[1][1] == 'resume_ip_changed']
        self.assertEqual(len(notices), 1)
        self.assertEqual(self.api.store.logins()[0].ip, NET_B)


class TestStepUpGone(Wire):
    """ MUSS 2: a step-up is not taken over - the secret is no step-up without a password """

    def test_step_up_needed_again(self):
        self.step_up(True)
        status, _ = self.req('step_up', self.adm['token'], {'password': ADM_PW})
        self.assertEqual(status, 200)
        self.assertTrue(self.rec().step_up_ok())
        self.api.conn_closed('conn-a')
        status, b = self.api.resume({'proto': ['gui/1'], 'resume': self.adm['resume']}, 'conn-b', '127.0.0.1')
        self.assertEqual(status, 200, b)
        self.assertFalse(self.rec().step_up_ok())
        status, c = self.req('query', b['token'], {'name': Q, 'reveal': True}, conn='conn-b')
        self.assertEqual((status, c['error']), (403, 'StepUpRequired'))
        status, _ = self.req('step_up', b['token'], {'password': ADM_PW}, conn='conn-b')
        self.assertEqual(status, 200)
        status, c = self.req('query', b['token'], {'name': Q, 'reveal': True}, conn='conn-b')
        self.assertEqual((status, c['value']), (200, VALUE))

    def test_registry_gone_ends_login(self):
        self.api.conn_closed('conn-a')
        with mock.patch.object(type(registry(self.core)), 'get', lambda *_a, **_k: None):
            status, b = self.api.resume({'proto': ['gui/1'], 'resume': self.adm['resume']}, 'conn-b', '127.0.0.1')
        self.assertEqual(status, 401)
        self.assertEqual(len(self.api.store), 0)


class TestStoreAlone(unittest.TestCase):
    def test_store_without_secret_ends_as_before(self):
        store = TokenStore()
        login, _token, _ticket = store.new('MD5GUI', 'viewer', object(), 'k1', IP)
        store.conn_closed('k1')
        self.assertEqual(len(store), 0)                 # no new_resume: the old behaviour
        self.assertEqual(login.ended, 'connection_closed')

    def test_secret_of_gone_login(self):
        store = TokenStore()
        login, _token, _ticket = store.new('MD5GUI', 'viewer', object(), 'k1', IP)
        self.assertEqual(store.new_resume(login).__class__, str)
        store.end(login, 'logout')
        self.assertEqual(store.new_resume(login), '')


if __name__ == '__main__':
    unittest.main()


class TestClientResume(unittest.TestCase):
    """ NetClient against the real listener on loopback: a broken control connection resumes without a password """

    def setUp(self):
        from test_gui_net_client_r71 import Base
        self.env = Base('run')
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)

    def logged_in(self):
        return self.env.logged_in()

    def wait(self, c, cond, timeout=10.0):
        from test_gui_net_client_r71 import wait_for
        wait_for(self, c, cond, timeout)

    def test_secret_only_in_memory(self):
        c, _events, _ = self.logged_in()
        self.assertEqual(len(c._resume), 43)
        self.assertEqual(c._resume_s, float(RESUME_S))
        login = self.env.listener.api.store.logins()[0]
        self.assertEqual(login.resume_hash, tokens_mod._hash(c._resume))
        c.close()
        self.assertEqual(c._resume, '')         # dropped with the window

    def test_client_side_break_resumes(self):
        c, events, _ = self.logged_in()
        cid, secret = c.client_id, c._resume
        got = []
        c._calls.new('call#x', lambda *a: got.append(a), None, float('inf'))     # a command in flight
        c._ctl.close()
        with self.assertRaises(ConnectionError):
            c.query('channels')                 # the caller never waits for the resume
        self.wait(c, lambda: c.state == 'connected' and got)
        from core.ui_port.call_book import RESULT_UNKNOWN
        self.assertEqual(got[0][1], RESULT_UNKNOWN)             # §5.2a: result unknown
        states = [(f['state'], f['why']) for k, f in events if k == 'client_state']
        self.assertIn(('resuming', 'connection_closed'), states)
        self.assertEqual(states[-1], ('connected', 'resumed'))
        self.assertNotIn('lost', [s for s, _w in states])
        self.assertTrue(any(k == 'resync' for k, _f in events))
        self.assertEqual(c.client_id, cid)
        self.assertNotEqual(c._resume, secret)
        self.assertIsInstance(c.query('channels'), (list, tuple, dict))
        job = c.call('zzgui.mark', n=4)         # the new event connection carries job_done
        self.wait(c, lambda: any(k == 'job_done' and f.get('id') == job for k, f in events))
        self.assertEqual(len(self.env.sec.audits('resume_ok')), 1)

    def test_station_drops_the_connection(self):
        c, events, _ = self.logged_in()
        api = self.env.listener.api
        login = api.store.logins()[0]
        self.env.listener.drop_conn(login.conn_key)         # the station closes the control connection
        with self.assertRaises(ConnectionError):
            c.query('channels')
        self.wait(c, lambda: c.state == 'connected' and c.why == 'resumed')
        self.assertEqual(len(api.store), 1)
        self.assertIsNone(api.store.logins()[0].detached)

    def test_station_forgot_the_login(self):
        c, events, _ = self.logged_in()
        api = self.env.listener.api
        c._ctl.close()
        api.store.clear('listener_stop')        # e.g. a core restart: the secret is void
        with self.assertRaises(ConnectionError):
            c.query('channels')
        self.wait(c, lambda: c.state == 'lost')
        states = [(f['state'], f['why']) for k, f in events if k == 'client_state']
        self.assertEqual(states[-1][0], 'lost')         # the resume refused, or the events answer said ended
        self.assertEqual(c._resume, '')

    def test_no_station_gives_up_in_time(self):
        c, events, _ = self.logged_in()
        c._resume_s = 10.0
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        c.port = sock.getsockname()[1]          # nobody listens there: every attempt is refused (a dead network)
        sock.close()
        c._ctl.close()
        with mock.patch('core.ui_port.net.client.RESUME_MARGIN_S', 8.5):     # 1.5 s of attempts
            with self.assertRaises(ConnectionError):
                c.query('channels')
            t0 = time.monotonic()
            self.wait(c, lambda: c.state == 'lost', timeout=10)
        self.assertLess(time.monotonic() - t0, 5.0)
        states = [f['state'] for k, f in events if k == 'client_state']
        self.assertIn('resuming', states)
