"""
S3.1 layer 1 (DEV-Core/berichte/BAUPLAN_S3_1_GUI_LISTENER.md §6.1): core/ui_port/net without sockets - login, token,
ticket, event stream, the ways query/call/logout, the ends of a login, fail-closed checks (doc/protokolle/fern_gui.md
§3-§8, SECURITY>CORE-40/41/42). A fake core (the facade's own fake) with a tasker thread, a fake security system and
an injected password check. Calls MD<n>xxx, addresses RFC 5737 and loopback.
"""
import io
import logging
import threading
import time
import unittest
from types import SimpleNamespace

from cfg.logger_config import logger
from core.ui_port import commands, queries, wire
from core.ui_port.clients import registry
from core.ui_port.commands import COMMANDS
from core.ui_port.net import api as net_api
from core.ui_port.net.api import GuiApi
from core.ui_port.net.stream import Collector, EventStream
from test_ui_port_s2_facade import fake_core, tasker_round

CALL = 'MD1GUI'
VIEW = 'MD2GUI'
PW = 'secret-gui-pw-1'
IP = '127.0.0.1'
OTHER_IP = '192.0.2.10'
C1, C2, C3 = 'conn-a', 'conn-b', 'conn-c'


class FakeSec:
    def __init__(self):
        self.calls = []
        self.wait = 0.0
        self.wait_ip = 0.0
        self.raise_wait = False

    def login_wait(self, service, call):
        self.calls.append(('login_wait', service, call))
        if self.raise_wait:
            raise RuntimeError('brake broken')
        return self.wait

    def login_wait_ip(self, service, ip):
        self.calls.append(('login_wait_ip', service, ip))
        return self.wait_ip

    def report(self, service, ip, kind, **detail):
        self.calls.append(('report', service, ip, kind, detail))

    def audit(self, service, action, call='', ip='', **detail):
        self.calls.append(('audit', service, action, call, ip, detail))

    def notice(self, *args, **kwargs):           # R68: login_replaced
        self.calls.append(('notice', args, kwargs))
        return 1

    def reports(self, kind):
        return [c for c in self.calls if c[0] == 'report' and c[3] == kind]

    def audits(self, action):
        return [c for c in self.calls if c[0] == 'audit' and c[2] == action]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Lock:
    def __init__(self):
        self.locked = False
        self.gen = 1
        self.raise_ = False

    def is_remote_locked(self):
        if self.raise_:
            raise RuntimeError('lock state broken')
        return self.locked

    def lock_generation(self):
        return self.gen


class Accounts:
    """ password check and account state of the fake user DB """

    def __init__(self):
        self.users = {CALL: ['operator', PW, 'h1', False], VIEW: ['viewer', PW, 'h2', False],
                      'MD3GUI': ['', PW, 'h3', False]}
        self.raise_state = False
        self.raise_login = False
        self.checked = []

    def login(self, call, password):
        self.checked.append(call)
        if self.raise_login:
            raise RuntimeError('db broken')
        user = self.users.get(call)
        if not user or user[3] or not user[0] or user[1] != password:
            return ''
        return user[0]

    def state(self, call):
        if self.raise_state:
            raise RuntimeError('db broken')
        user = self.users.get(call)
        if user is None:
            return 'unknown', None
        if user[3]:
            return 'off', ('off',)
        if not user[0]:
            return 'no_role', ('no_role',)
        return '', (user[0], user[2])


class LogCapture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:   # noqa: BLE001
            self.lines.append(str(record.msg))


class Env(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.sec = FakeSec()
        self.acc = Accounts()
        self.lock = Lock()
        self.clock = Clock()
        self.stop = threading.Event()
        self.tasker = threading.Thread(target=self._tasker, daemon=True)
        self.tasker.start()
        self.addCleanup(self._stop_tasker)
        self.log = LogCapture()
        logger.addHandler(self.log)
        self.addCleanup(logger.removeHandler, self.log)
        self.old_level = logger.level
        logger.setLevel(logging.DEBUG)
        self.addCleanup(logger.setLevel, self.old_level)
        self.ran = []
        for name, role in (('zzgui.mark', 'operator'), ('zzgui.admin', 'admin')):
            commands.command(name, role=role, local_only=False, args={'n': (int, 0)})(
                lambda core, n, _name=name: self.ran.append((_name, n)))
            self.addCleanup(COMMANDS.pop, name, None)
        self.api = self.make_api()

    def make_api(self, **kw):
        api = GuiApi(self.core, get_security=lambda: self.sec, login_fn=self.acc.login, account_fn=self.acc.state,
                     lock=self.lock, clock=kw.pop('clock', self.clock), **kw)
        self.addCleanup(api.close, 'test_end')
        return api

    def _tasker(self):
        while not self.stop.is_set():
            tasker_round(self.core)
            time.sleep(0.005)

    def _stop_tasker(self):
        self.stop.set()
        self.tasker.join(2)

    def login(self, call=CALL, pw=PW, conn=C1, ip=IP, api=None, **extra):
        body = {'call': call, 'password': pw, 'proto': ['gui/1'], 'popt_ver': net_api._own_version(),
                'client': 'PoPT-GUI'}
        body.update(extra)
        return (api or self.api).login(body, conn, ip)

    def ok_login(self, **kw):
        status, answer = self.login(**kw)
        self.assertEqual(status, 200, answer)
        return answer

    def req(self, way, token, body=None, conn=C1, ip=IP, query=None, api=None):
        return (api or self.api).request(way, token, body or {}, conn, ip, query=query)

    def assert_no_secrets(self, *secrets):
        text = '\n'.join(self.log.lines)
        for s in secrets:
            if s:
                self.assertNotIn(s, text)


class TestLogin(Env):
    def test_login_answer(self):
        a = self.ok_login()
        self.assertEqual(len(a['token']), 43)
        self.assertEqual(len(a['ticket']), 43)
        self.assertNotEqual(a['token'], a['ticket'])
        self.assertEqual(a['role'], 'operator')
        self.assertEqual(a['proto'], 'gui/1')
        self.assertEqual(a['warn'], [])
        self.assertEqual((a['idle_s'], a['max_s']), (900, 43200))
        rec = registry(self.core).get(a['client_id'])
        self.assertEqual((rec.origin, rec.role), ('net', 'operator'))     # never 'local' (MUSS 1)
        self.assertEqual(len(self.sec.reports('login_ok')), 1)
        self.assertEqual(self.sec.reports('login_ok')[0][4], {'call': CALL})
        self.assertEqual(len(self.sec.audits('login_ok')), 1)
        wire.dumps(a)                                                       # travels
        self.assert_no_secrets(a['token'], a['ticket'], PW)

    def test_other_popt_version_warns(self):
        a = self.ok_login(popt_ver='0.0.1')
        self.assertEqual(a['warn'], ['popt_version'])

    def test_protocol_mismatch(self):
        for proto in (['gui/2'], [], 'gui/1', None, [1]):
            with self.subTest(proto=proto):
                status, a = self.login(proto=proto)
                self.assertEqual(status, 409)
                self.assertEqual(a['error'], 'ProtocolMismatch')
                self.assertNotIn('token', a)
        self.assertEqual(self.sec.reports('login_fail'), [])
        self.assertEqual(self.acc.checked, [])

    def test_every_failure_same_answer_and_why(self):
        self.acc.users['MD4GUI'] = ['admin', PW, 'h4', True]          # account off
        cases = ((CALL, 'wrong', 'bad_pw'), ('MD9XXX', PW, 'unknown'), ('MD3GUI', PW, 'no_role'),
                 ('MD4GUI', PW, 'off'), ('not a call!', PW, 'unknown'), (CALL, '', 'bad_pw'),
                 (CALL, 'x' * 300, 'bad_pw'))
        answers = set()
        for call, pw, why in cases:
            with self.subTest(call=call, why=why):
                status, a = self.login(call=call, pw=pw)
                self.assertEqual(status, 401)
                answers.add(repr(sorted(a.items())))
                self.assertEqual(self.sec.audits('login_fail')[-1][5]['why'], why)
        self.assertEqual(len(answers), 1)
        self.assertEqual(len(self.sec.reports('login_fail')), len(cases))
        self.assertEqual(registry(self.core).__len__(), 0)
        self.assertEqual(len(self.api.store), 0)

    def test_why_list_fixed(self):
        self.assertEqual(net_api.WHY, ('unknown', 'bad_pw', 'no_role', 'off', 'waiting'))

    def test_brake_before_the_check(self):
        self.sec.wait = 30.0
        status, a = self.login()
        self.assertEqual(status, 401)
        self.assertEqual(self.acc.checked, [])                       # the password is not checked
        self.assertEqual(self.sec.audits('login_fail')[-1][5]['why'], 'waiting')
        self.assertEqual([c[:3] for c in self.sec.calls if c[0] == 'login_wait'], [('login_wait', 'gui', CALL)])

    def test_brake_per_address(self):
        self.sec.wait_ip = 5.0
        self.assertEqual(self.login()[0], 401)

    def test_brake_for_unknown_call_too(self):
        self.login(call='MD9XXX')
        self.assertIn(('login_wait', 'gui', 'MD9XXX'), self.sec.calls)

    def test_brake_raising_refuses(self):
        self.sec.raise_wait = True
        self.assertEqual(self.login()[0], 401)
        self.assertEqual(self.acc.checked, [])

    def test_password_check_raising_refuses(self):
        self.acc.raise_login = True
        self.assertEqual(self.login()[0], 401)

    def test_account_state_raising_refuses(self):
        """ SOLL 3: no fingerprint - no login """
        self.acc.raise_state = True
        self.assertEqual(self.login()[0], 401)
        self.assertEqual(len(self.api.store), 0)

    def test_remote_off_refuses_login(self):
        self.lock.locked = True
        status, a = self.login()
        self.assertEqual((status, a['error']), (503, 'Unavailable'))

    def test_lock_raising_refuses_login(self):
        self.lock.raise_ = True
        self.assertNotEqual(self.login()[0], 200)

    def test_max_gui(self):     # two calls (one login per call, R68 S4: the same call twice replaces)
        api = self.make_api(max_gui=2)
        self.acc.users['MD4GUI'] = ['operator', PW, 'h4', False]
        self.ok_login(api=api, conn=C1)
        self.ok_login(api=api, conn=C2, call=VIEW)
        status, a = self.login(api=api, conn=C3, call='MD4GUI')
        self.assertEqual((status, a['error']), (403, 'Refused'))

    def test_second_login_on_a_bound_connection_refused(self):
        self.ok_login(conn=C1)
        self.assertEqual(self.login(conn=C1)[0], 403)

    def test_body_not_a_dict(self):
        self.assertEqual(self.api.login(['x'], C1, IP)[0], 400)


class TestToken(Env):
    def test_token_on_another_connection(self):
        a = self.ok_login()
        status, b = self.req('query', a['token'], {'name': 'channels'}, conn=C2)
        self.assertEqual((status, b['error']), (401, 'AuthFailed'))
        self.assertEqual(len(self.sec.reports('token_reuse')), 1)
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'})[0], 200)     # still good where it is

    def test_unknown_and_broken_tokens(self):
        self.ok_login()
        for token in ('', 'x', 'a' * 43, None, 5, 'a' * 500):
            with self.subTest(token=token):
                self.assertEqual(self.req('query', token, {'name': 'channels'})[0], 401)

    def test_logout_ends(self):
        a = self.ok_login()
        cid = a['client_id']
        self.assertEqual(self.req('logout', a['token']), (200, {'ok': True}))
        self.assertIsNone(registry(self.core).get(cid))
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'})[0], 401)
        self.assertEqual(len(self.sec.audits('logout')), 1)

    def test_control_connection_closed_ends(self):
        self.api = self.make_api(resume_s=0)     # TB-FG-2: without resume (tests/test_gui_net_resume_tbfg2.py: with)
        a = self.ok_login()
        self.api.conn_closed(C1)
        self.assertIsNone(registry(self.core).get(a['client_id']))
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'})[0], 401)

    def test_control_connection_closed_detaches(self):
        a = self.ok_login()                     # TB-FG-2: the login waits RESUME_S for its client, takes nothing
        self.api.conn_closed(C1)
        self.assertIsNotNone(registry(self.core).get(a['client_id']))
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'})[0], 401)

    def test_event_connection_closed_keeps_the_token(self):
        a = self.ok_login()
        self.assertEqual(self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn=C2)[0], 200)
        self.api.conn_closed(C2)
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'})[0], 200)
        status, t = self.req('ticket', a['token'])
        self.assertEqual(status, 200)
        self.assertEqual(self.req('events/attach', a['token'], {'ticket': t['ticket']}, conn=C3)[0], 200)

    def test_idle_and_max_age(self):
        a = self.ok_login()
        self.clock.t += 901
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'})[0], 401)
        b = self.ok_login(conn=C2)
        for _ in range(49):                         # 49 * 880 s = 43120 s < 12 h
            self.clock.t += 880
            self.assertEqual(self.req('ticket', b['token'], conn=C2)[0], 200)
        self.clock.t += 880
        self.assertEqual(self.req('ticket', b['token'], conn=C2)[0], 401)       # past 12 h

    def test_sweep_ends_idle(self):
        a = self.ok_login()
        self.clock.t += 901
        self.api.tick()
        self.assertIsNone(registry(self.core).get(a['client_id']))

    def test_account_change_ends(self):
        for change in ('role', 'password', 'off', 'gone'):
            with self.subTest(change=change):
                self.acc.users[CALL] = ['operator', PW, 'h1', False]
                a = self.ok_login(conn=change)
                user = self.acc.users[CALL]
                if change == 'role':
                    user[0] = 'viewer'
                elif change == 'password':
                    user[2] = 'h1-new'
                elif change == 'off':
                    user[3] = True
                else:
                    del self.acc.users[CALL]
                self.assertEqual(self.req('query', a['token'], {'name': 'channels'}, conn=change)[0], 401)
                self.assertIsNone(registry(self.core).get(a['client_id']))

    def test_account_check_raising_ends(self):
        """ SOLL 3: fingerprint check fail-closed with a raising stub """
        a = self.ok_login()
        self.acc.raise_state = True
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'})[0], 401)
        self.assertEqual(len(self.api.store), 0)

    def test_remote_off_ends(self):
        a = self.ok_login()
        self.lock.locked = True
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'})[0], 401)
        self.lock.locked = False
        b = self.ok_login(conn=C2)
        self.lock.gen += 1                              # locked and opened again in between
        self.assertEqual(self.req('query', b['token'], {'name': 'channels'}, conn=C2)[0], 401)
        self.assertIsNone(registry(self.core).get(a['client_id']))

    def test_close_ends_every_login(self):
        a = self.ok_login()
        self.api.close('core_restart')
        self.assertIsNone(registry(self.core).get(a['client_id']))
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'})[0], 503)


class TestTicket(Env):
    def test_attach_once(self):
        a = self.ok_login()
        self.assertEqual(self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn=C2),
                         (200, {'ok': True, 'seq': 0}))
        status, b = self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn=C3)
        self.assertEqual(status, 401)
        self.assertEqual(len(self.sec.reports('ticket_bad')), 1)

    def test_ticket_needs_its_token_address_time(self):
        a = self.ok_login()
        b = self.ok_login(call=VIEW, conn=C3)
        cases = (
            ('other token', b['token'], a['ticket'], 'conn-x', IP),
            ('other address', a['token'], a['ticket'], 'conn-y', OTHER_IP),
        )
        for what, token, ticket, conn, ip in cases:
            with self.subTest(what):
                self.assertEqual(self.req('events/attach', token, {'ticket': ticket}, conn=conn, ip=ip)[0], 401)
        # the second case used the ticket up: a new one, but too late
        t = self.req('ticket', a['token'])[1]['ticket']
        self.clock.t += 11
        self.assertEqual(self.req('events/attach', a['token'], {'ticket': t}, conn='conn-z')[0], 401)

    def test_attach_on_the_control_connection_refused(self):
        a = self.ok_login()
        self.assertEqual(self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn=C1)[0], 401)

    def test_event_connection_takes_only_events(self):
        a = self.ok_login()
        self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn=C2)
        self.assertEqual(self.req('query', a['token'], {'name': 'channels'}, conn=C2)[0], 401)
        self.assertEqual(self.req('events', a['token'], query={'seq': '0', 'wait': '1'}, conn=C1)[0], 401)
        self.assertEqual(self.req('events', a['token'], query={'seq': '0', 'wait': '1'}, conn=C2)[0], 200)

    def test_secrets_never_logged(self):
        a = self.ok_login()
        self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn=C2)
        self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn=C3)
        self.req('query', a['token'], {'name': 'channels'}, conn=C3)
        self.login(pw='wrong-pw-xyz')
        self.assert_no_secrets(a['token'], a['ticket'], PW, 'wrong-pw-xyz')
        for c in self.sec.calls:
            self.assertNotIn(a['token'], repr(c))
            self.assertNotIn(a['ticket'], repr(c))
            self.assertNotIn(PW, repr(c))


class TestWays(Env):
    def setUp(self):
        super().setUp()
        self.a = self.ok_login()
        self.t = self.a['token']

    def test_snapshot_with_version(self):
        status, b = self.req('query', self.t, {'name': 'channels'})
        self.assertEqual(status, 200)
        self.assertEqual(set(b), {'ok', 'value', 'version', 'secret'})

    def test_local_only_query_refused(self):
        status, b = self.req('query', self.t, {'name': 'channel_states'})
        self.assertEqual((status, b['error']), (403, 'QueryRefused'))

    def test_unknown_names(self):
        for way in ('query', 'call'):
            for name in ('no.such', '', None, 5, 'x' * 100):
                with self.subTest(way=way, name=name):
                    status, b = self.req(way, self.t, {'name': name})
                    self.assertIn(status, (400, 403))
                    self.assertIn(b['error'], ('QueryRefused', 'CommandRefused'))

    def test_call_and_job_done_to_the_sender_only(self):
        other = self.ok_login(call=VIEW, conn=C2)
        self.req('events/attach', self.t, {'ticket': self.a['ticket']}, conn=C3)
        self.req('events/attach', other['token'], {'ticket': other['ticket']}, conn='c4')
        status, b = self.req('call', self.t, {'name': 'zzgui.mark', 'args': {'n': 3}})
        self.assertEqual(status, 200, b)
        job = b['job_id']
        start = time.monotonic()
        got = self.req('events', self.t, query={'seq': '0', 'wait': '5'}, conn=C3)[1]
        self.assertLess(time.monotonic() - start, 2.0)
        done = [e for e in got['events'] if e['kind'] == 'job_done']
        self.assertEqual([e['f']['id'] for e in done], [job])
        self.assertEqual(self.ran, [('zzgui.mark', 3)])
        theirs = self.req('events', other['token'], query={'seq': '0', 'wait': '1'}, conn='c4')[1]
        self.assertFalse([e for e in theirs['events'] if e['kind'] == 'job_done'])

    def test_viewer_never_writes(self):
        v = self.ok_login(call=VIEW, conn=C2)
        for name in ('zzgui.mark', 'zzgui.admin'):
            status, b = self.req('call', v['token'], {'name': name}, conn=C2)
            self.assertEqual((status, b['error']), (403, 'CommandRefused'))
        self.assertEqual(self.ran, [])

    def test_operator_not_admin(self):
        status, b = self.req('call', self.t, {'name': 'zzgui.admin'})
        self.assertEqual(status, 403)

    def test_arguments_checked(self):
        status, b = self.req('call', self.t, {'name': 'zzgui.mark', 'args': {'n': 'x'}})
        self.assertEqual((status, b['error']), (400, 'CommandRefused'))
        status, b = self.req('call', self.t, {'name': 'zzgui.mark', 'args': [1]})
        self.assertEqual(status, 400)

    def test_rate_limit_429(self):
        statuses = [self.req('query', self.t, {'name': 'channels'})[0] for _ in range(80)]
        self.assertIn(429, statuses)

    def test_unknown_way(self):
        self.assertEqual(self.req('shell', self.t)[0], 403)


class TestEvents(Env):
    def setUp(self):
        super().setUp()
        self.a = self.ok_login()
        self.t = self.a['token']
        self.assertEqual(self.req('events/attach', self.t, {'ticket': self.a['ticket']}, conn=C2)[0], 200)

    def ev(self, seq, wait='2'):
        status, b = self.req('events', self.t, query={'seq': str(seq), 'wait': wait}, conn=C2)
        self.assertEqual(status, 200, b)
        return b

    def publish(self, n=1):
        for i in range(n):
            self.core.ui_events.publish('alarm', name='dx', on=bool(i % 2))

    def wait_collected(self, n):
        stream = self.api.store.logins()[0].stream
        end = time.monotonic() + 2
        while stream.seq < n and time.monotonic() < end:
            time.sleep(0.01)

    def test_seq_without_gaps_and_versions(self):
        self.publish(3)
        self.wait_collected(3)
        b = self.ev(0)
        self.assertEqual([e['seq'] for e in b['events']], [1, 2, 3])
        self.assertEqual(b['seq'], 3)
        self.assertIn('channels', b['versions'])
        self.assertNotIn('channel_states', b['versions'])         # local_only snapshot never named
        self.publish(1)
        self.wait_collected(4)
        self.assertEqual([e['seq'] for e in self.ev(3)['events']], [4])

    def test_tail_gives_the_same_again(self):
        self.publish(2)
        self.wait_collected(2)
        first = self.ev(0)
        self.assertEqual(self.ev(0)['events'], first['events'])
        self.clock.t += 31
        self.publish(1)
        self.wait_collected(3)
        self.ev(2)                                                  # trims what was delivered 31 s ago
        self.assertEqual(self.ev(0), {'resync': True, 'seq': 3})

    def test_future_seq_resync(self):
        self.assertEqual(self.ev(99), {'resync': True, 'seq': 0})

    def test_wait_held_and_empty(self):
        start = time.monotonic()
        b = self.ev(0, wait='1')
        self.assertGreaterEqual(time.monotonic() - start, 0.9)
        self.assertEqual((b['seq'], b['events']), (0, []))

    def test_bundle_250ms(self):
        def later():
            time.sleep(0.2)
            self.publish(1)
        threading.Thread(target=later, daemon=True).start()
        start = time.monotonic()
        b = self.ev(0, wait='5')
        took = time.monotonic() - start
        self.assertEqual(len(b['events']), 1)
        self.assertGreaterEqual(took, 0.4)                         # 0.2 + the 250 ms bundle
        self.assertLess(took, 1.5)

    def test_job_done_ends_the_bundle(self):
        def later():
            time.sleep(0.2)
            self.req('call', self.t, {'name': 'zzgui.mark'})
        threading.Thread(target=later, daemon=True).start()
        start = time.monotonic()
        b = self.ev(0, wait='5')
        self.assertTrue(any(e['kind'] == 'job_done' for e in b['events']))
        self.assertLess(time.monotonic() - start, 0.42)

    def test_overflow_resync(self):
        stream = self.api.store.logins()[0].stream
        stream.maxlen = 5
        self.publish(12)
        self.wait_collected(12)
        b = self.ev(0)
        self.assertTrue(b.get('resync'))
        self.assertEqual(b['seq'], 12)
        self.assertEqual(self.ev(12, wait='1')['events'], [])

    def test_bad_seq(self):
        for q in ({'seq': 'x'}, {'seq': '-1'}, {'seq': '1', 'wait': 'y'}):
            with self.subTest(q=q):
                self.assertEqual(self.req('events', self.t, query=q, conn=C2)[0], 400)

    def test_logout_ends_a_waiting_poll(self):
        result = {}

        def poll():
            result['answer'] = self.req('events', self.t, query={'seq': '0', 'wait': '10'}, conn=C2)
        th = threading.Thread(target=poll, daemon=True)
        start = time.monotonic()
        th.start()
        time.sleep(0.2)
        self.req('logout', self.t)
        th.join(3)
        self.assertLess(time.monotonic() - start, 2.0)


class TestCollector(unittest.TestCase):
    def test_one_broken_stream_does_not_stop_the_others(self):
        collector = Collector()
        self.addCleanup(collector.stop)
        hits = []
        tried = []
        bad = SimpleNamespace(collect=lambda: tried.append(1) or 1 / 0, client_id='bad')
        good = SimpleNamespace(collect=lambda: hits.append(1), client_id='good')
        collector.add(bad)
        collector.add(good)
        # wait for the thread's rounds, not a fixed time (R67 flake under load, Testwache): the good stream must
        # be collected again after the broken one failed in a later round too
        deadline = time.monotonic() + 10
        while (len(tried) < 2 or len(hits) < 2) and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertGreaterEqual(len(tried), 2, 'the broken stream is tried in every round')
        self.assertGreaterEqual(len(hits), 2, 'the good one is collected in every round, after the broken one')

    def test_stream_needs_a_registered_client(self):
        core = fake_core()
        collector = Collector()
        self.addCleanup(collector.stop)
        with self.assertRaises(RuntimeError):
            EventStream(core, 'net999', 'viewer', collector)


class TestWire(unittest.TestCase):
    def test_transport_error_classes(self):
        known = wire._error_classes()
        for name in ('AuthFailed', 'ProtocolMismatch', 'WireError', 'TooLarge', 'Refused', 'Unavailable'):
            back = wire.error_from_wire(wire.loads(wire.dumps(wire.error_to_wire(known[name]('x')))))
            self.assertIs(type(back), known[name])

    def test_status_of_refusals(self):
        from core.ui_port.commands import CommandRefused
        from core.ui_port.queries import QueryTimeout
        self.assertEqual(net_api.error_answer(CommandRefused('x: too many queries'))[0], 429)
        self.assertEqual(net_api.error_answer(CommandRefused("x: needs role 'admin'"))[0], 403)
        self.assertEqual(net_api.error_answer(QueryTimeout('t'))[0], 504)
        status, body = net_api.error_answer(KeyError('/home/secret/path'))
        self.assertEqual((status, body['msg']), (500, 'internal error'))


if __name__ == '__main__':
    unittest.main()
