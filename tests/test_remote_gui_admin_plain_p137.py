"""
PRIO 137 (R75, user decision, KOORDINATION 28.12.): a remote admin whose transport may carry secrets (TLS, loopback,
or N201 secrets_plain on) gets answers, snapshots, streams and events unredacted (secret_gate.standing); hashes and key
material stay '***'; viewer and operator stay redacted; one audit line secret_plain_session per login; the switch is
read at each answer - switched off during a login, redacted again at once. Calls MD<n>xxx, addresses RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from core.ui_port import leaks
from test_gui_net_api_r66 import PW as PW_


ANSWER = {'host': 'mail.example.org', 'axip': ['192.0.2.7', 10093], 'pw_hash': 'h1', 'n': 1}


class TestAdminPlain(unittest.TestCase):
    """ PRIO 137 (user decision): a remote admin on a transport that may carry secrets (ClientRecord.plain, set by
    the listener: TLS / loopback, or N201 on) gets answers unredacted but for NEVER_READ; below admin, or without
    plain, redacted as before """

    def setUp(self):
        import threading
        from core.ui_port import queries
        from test_ui_port_s2_facade import fake_core
        patch = mock.patch.dict(queries.QUERIES)
        patch.start()
        self.addCleanup(patch.stop)
        queries.query('zzp137.addr', role='viewer', local_only=False)(lambda core: dict(ANSWER))
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()     # the job runs here (no tasker in the test)

    def ask(self, role, plain):
        from core.ui_port import queries
        from core.ui_port.clients import registry
        rec = registry(self.core).register('net', role)
        rec.plain = plain
        return queries.run_query(self.core, 'net', role, 'zzp137.addr', {}, client=rec.id)

    def test_admin_plain(self):
        got = self.ask('admin', True)
        self.assertEqual((got['host'], got['axip'], got['n']), ('mail.example.org', ['192.0.2.7', 10093], 1))
        self.assertEqual(got['pw_hash'], leaks.REDACTED)        # never readable, also then

    def test_switch_read_at_each_answer(self):
        state = {'on': True}
        from core.ui_port import queries
        from core.ui_port.clients import registry
        rec = registry(self.core).register('net', 'admin')
        rec.plain = lambda: state['on']
        self.assertEqual(queries.run_query(self.core, 'net', 'admin', 'zzp137.addr', {}, client=rec.id)['host'],
                         'mail.example.org')
        state['on'] = False
        self.assertEqual(queries.run_query(self.core, 'net', 'admin', 'zzp137.addr', {}, client=rec.id)['host'],
                         leaks.REDACTED)

    def test_redacted_otherwise(self):
        def boom():
            raise RuntimeError('p137')
        for role, plain in (('admin', None), ('admin', False), ('admin', 'yes'), ('admin', boom),
                            ('operator', True), ('viewer', True)):
            with self.subTest(role=role, plain=plain):
                got = self.ask(role, plain)
                self.assertEqual((got['host'], got['axip']), (leaks.REDACTED, leaks.REDACTED))

    def test_standing_gate(self):
        from core.ui_port import secret_gate
        rec = NS(role='admin', plain=True)
        self.assertIs(secret_gate.standing(rec, 'net', 'admin'), secret_gate.STANDING)
        self.assertIsNone(secret_gate.standing(rec, 'local', 'admin'))
        self.assertIsNone(secret_gate.standing(None, 'net', 'admin'))
        self.assertIsNone(secret_gate.standing(NS(role='operator', plain=True), 'net', 'admin'))
        self.assertIsNone(secret_gate.standing(rec, 'net', 'operator'))

    def test_secret_result_still_needs_reveal(self):
        from core.ui_port import queries
        queries.query('zzp137.secret', role='admin', local_only=False, secret_result=True)(lambda core: 'x')
        from core.ui_port.clients import registry
        rec = registry(self.core).register('net', 'admin')
        rec.plain = True
        with self.assertRaises(queries.QueryRefused):
            queries.run_query(self.core, 'net', 'admin', 'zzp137.secret', {}, client=rec.id)


class TestListenerSetsPlain(unittest.TestCase):
    def api(self, clear_net, secrets_plain=False):
        from core.ui_port.net.api import GuiApi
        return GuiApi(NS(), get_security=lambda: mock.Mock(), clear_net=clear_net, secrets_plain=secrets_plain)

    def test_transport_plain(self):
        self.assertTrue(self.api(False)._transport_plain())               # TLS or loopback
        self.assertFalse(self.api(True)._transport_plain())               # home network without TLS
        self.assertTrue(self.api(True, True)._transport_plain())          # ... and N201 on
        self.assertFalse(self.api(True, lambda: 1 / 0)._transport_plain())   # an error counts as off


class TestEventsPlain(unittest.TestCase):
    """ PRIO 137 (KOORDINATION): events to a remote admin on a safe transport plain too; switched off during the
    login: redacted again from the next event on """

    def test_admin_events_follow_the_switch(self):
        from core.ui_port.events import UiEvents
        events = UiEvents()
        state = {'on': True}
        rec = NS(role='admin', plain=lambda: state['on'])
        got = []
        sub = events.subscribe(lambda kind, f: got.append(dict(f)), name='p137', client='c1', role='admin',
                               origin='net', record=rec)
        events.publish('alarm', name='bell', on=True, host='mail.example.org')
        state['on'] = False
        events.publish('alarm', name='bell', on=True, host='mail.example.org')
        sub.drain()
        self.assertEqual([g['host'] for g in got], ['mail.example.org', leaks.REDACTED])

    def test_operator_events_stay_redacted(self):
        from core.ui_port.events import UiEvents
        events = UiEvents()
        got = []
        sub = events.subscribe(lambda kind, f: got.append(dict(f)), name='p137', client='c2', role='operator',
                               origin='net', record=NS(role='operator', plain=True))
        events.publish('alarm', name='bell', on=True, host='mail.example.org')
        sub.drain()
        self.assertEqual(got[0]['host'], leaks.REDACTED)


def _listener_env():
    import test_gui_listener_lan_plain_n199 as N
    return N


_N = _listener_env()


class _ListenerPlain:
    """ over the real listener: an admin login, a query with an address field; one audit line per login """
    ADMIN = 'MD4ADM'

    def setUp(self):
        from core.ui_port import queries
        patch = mock.patch.dict(queries.QUERIES)
        patch.start()
        self.addCleanup(patch.stop)
        queries.query('zzp137.addr', role='viewer', local_only=False)(lambda core: dict(ANSWER))
        super().setUp()
        self.acc.users[self.ADMIN] = ['admin', PW_, 'h-p137', False]

    def admin(self):
        c = self.conn()
        status, a, _ = self.login(c, call=self.ADMIN)
        self.assertEqual(status, 200, a)
        return c, a

    def answer(self, c, a):
        status, b, _ = self.send(c, 'POST', '/gui/v1/query', {'name': 'zzp137.addr'}, a['token'])
        self.assertEqual(status, 200, b)
        return b

    def host(self, c, a):
        return self.answer(c, a)['value']['host']

    def sessions(self):
        return [x for x in self.sec.calls if x[0] == 'audit' and x[2] == 'secret_plain_session']



class TestListenerLanPlain(_ListenerPlain, _N.PlainLan):
    """ home network without TLS: plain only while N201 secrets_plain is on - also switched during the login """

    def test_switch_during_the_login(self):
        state = {'on': False}
        self.listener.api.secrets_plain = lambda: state['on']
        c, a = self.admin()
        self.assertEqual(self.host(c, a), leaks.REDACTED)
        self.assertEqual(self.sessions(), [])              # off at the login: no line
        state['on'] = True
        self.assertEqual(self.host(c, a), 'mail.example.org')
        self.assertEqual(len(self.sessions()), 1)          # SECURITY>GUI-2-20 KANN 2: switched on - one line
        state['on'] = False
        self.assertEqual(self.host(c, a), leaks.REDACTED)  # at once, not at the next login
        state['on'] = True
        self.assertEqual(self.host(c, a), 'mail.example.org')
        self.assertEqual(self.host(c, a), 'mail.example.org')
        self.assertEqual(len(self.sessions()), 2)          # on again: one more line, none per answer

    def test_plain_answer_marked_secret(self):
        """ SECURITY>GUI-2-20 KANN 1: a synchronous answer that went out plain carries secret like a reveal """
        state = {'on': True}
        self.listener.api.secrets_plain = lambda: state['on']
        c, a = self.admin()
        b = self.answer(c, a)
        self.assertEqual((b['value']['host'], b.get('secret')), ('mail.example.org', True))
        state['on'] = False
        b = self.answer(c, a)
        self.assertEqual(b['value']['host'], leaks.REDACTED)
        self.assertIs(b['secret'], False)      # SECURITY>WEB-82: the mark is always there

    def test_one_audit_line_per_login(self):
        self.listener.api.secrets_plain = lambda: True
        c, a = self.admin()
        for _ in range(3):
            self.assertEqual(self.host(c, a), 'mail.example.org')
        self.assertEqual(len(self.sessions()), 1)

    def test_operator_redacted(self):
        self.listener.api.secrets_plain = lambda: True
        c = self.conn()
        a = self.ok_login(c)                                # CALL: operator
        self.assertEqual(self.host(c, a), leaks.REDACTED)
        self.assertEqual(self.sessions(), [])


class TestStepUp(unittest.TestCase):
    """ SECURITY>GUI-2-20 SOLL 1: with gui.step_up on, plain only while the login's step-up window runs """

    def rec(self):
        from core.ui_port.clients import ClientRecord
        rec = ClientRecord('c-p137', 'net', 'admin', account='MD4ADM')
        rec.plain = True
        return rec

    def test_without_step_up_redacted(self):
        from core.ui_port import secret_gate
        rec = self.rec()
        with mock.patch.object(secret_gate, 'step_up_on', return_value=True):
            self.assertIsNone(secret_gate.standing(rec, 'net', 'admin'))
            rec.mark_step_up(now=1000.0)
            with mock.patch('time.monotonic', return_value=1000.0 + 5):
                self.assertIs(secret_gate.standing(rec, 'net', 'admin'), secret_gate.STANDING)
            with mock.patch('time.monotonic', return_value=1000.0 + secret_gate.STEP_UP_S + 1):
                self.assertIsNone(secret_gate.standing(rec, 'net', 'admin'))     # the window ended: at once
        with mock.patch.object(secret_gate, 'step_up_on', return_value=False):
            self.assertIs(secret_gate.standing(self.rec(), 'net', 'admin'), secret_gate.STANDING)

    def test_switch_unreadable_counts_as_on(self):
        from core.ui_port import secret_gate
        with mock.patch('cfg.popt_config.POPT_CFG.get_web_cfg', side_effect=RuntimeError('p137')):
            self.assertIsNone(secret_gate.standing(self.rec(), 'net', 'admin'))


class TestListenerStepUp(_ListenerPlain, _N.LoopbackPlain):
    """ over the real listener: step_up on - redacted until the admin entered the password again """

    def test_step_up_needed(self):
        from core.ui_port import secret_gate
        from core.ui_port.clients import registry
        p = mock.patch.object(secret_gate, 'step_up_on', return_value=True)
        p.start()
        self.addCleanup(p.stop)
        c, a = self.admin()
        self.assertEqual(self.host(c, a), leaks.REDACTED)
        registry(self.core).get(a['client_id']).mark_step_up()
        self.assertEqual(self.host(c, a), 'mail.example.org')


class TestListenerLoopbackPlain(_ListenerPlain, _N.LoopbackPlain):
    def test_admin_plain_without_switch(self):
        c, a = self.admin()
        self.assertEqual(self.host(c, a), 'mail.example.org')
        self.assertEqual(len(self.sessions()), 1)


if __name__ == '__main__':
    unittest.main()
