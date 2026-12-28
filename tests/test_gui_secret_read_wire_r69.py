"""R69 S4 secret_read, the wire (DEV-Web; the gate in the core: core/ui_port/secret_gate.py, DEV-Core,
tests/test_ui_port_secret_read_r69.py): GuiApi without sockets.

  * 'reveal' on query / call: a bool or WireError; passed to the core; a granted synchronous answer (job query,
    snapshot, async snapshot) carries 'secret': true, without reveal nothing changes (421: redacted)
  * a reveal that needs the password again answers 403 StepUpRequired (O9)
  * way 'step_up' {password}: admin logins only, braked and counted like a login (login_wait, login_fail),
    ok calls ClientRecord.mark_step_up; audit step_up / step_up_fail; the password never in a log or audit line
  * web.gui.step_up: default False, only a bool
Counter check: without the 'secret' envelope, the reveal pass-through, the bool check, the StepUpRequired class or
the brake in step_up the tests of that part fail. Calls MD<n>xxx, addresses RFC 5737 and loopback.
"""
import time
import unittest
from unittest import mock

from cfg.web_cfg import getNew_web_area_cfg, normalize_web_area_cfg
from core.ui_port import secret_gate
from core.ui_port.clients import registry
from core.ui_port.commands import COMMANDS
from core.ui_port.queries import QUERIES, SNAPSHOTS, query, snapshot
from test_gui_net_api_r66 import PW, Env

ADM = 'MD4ADM'
OP = 'MD1GUI'           # operator in the fake user DB of test_gui_net_api_r66
ADM_PW = 'adm-pw-MD4-long1'
Q, Q_CODE, SNAP = 'zzgui.secret', 'zzgui.code', 'zzgui.snap'
VALUE = {'password': 'MDpw-77', 'host': '192.0.2.44', 'pw_set': True, 'n': 1}
MASKED = {'password': '***', 'host': '***', 'pw_set': True, 'n': 1}


class Wire(Env):
    def setUp(self):
        for table in (QUERIES, SNAPSHOTS, COMMANDS):
            patch = mock.patch.dict(table)
            patch.start()
            self.addCleanup(patch.stop)
        query(Q, role='admin', local_only=False)(lambda core: dict(VALUE))
        query(Q_CODE, role='admin', local_only=False, secret_result=True)(lambda core: 'MD-code-1234')
        snapshot(SNAP, role='admin', local_only=False)(lambda core: dict(VALUE))
        super().setUp()
        self.acc.users[ADM] = ['admin', ADM_PW, 'h4', False]
        secret_gate._reset()
        self.addCleanup(secret_gate._reset)
        p = mock.patch('core.security.get_security', lambda: self.sec)     # the gate's audit and notice
        p.start()
        self.addCleanup(p.stop)
        self.step_up(False)
        self.adm = self.ok_login(call=ADM, pw=ADM_PW)

    def step_up(self, on):
        p = mock.patch.object(secret_gate, 'step_up_on', lambda: on)
        p.start()
        self.addCleanup(p.stop)

    def q(self, name, token=None, **extra):
        return self.req('query', token or self.adm['token'], dict({'name': name}, **extra))

    def rec(self, answer=None):
        return registry(self.core).get((answer or self.adm)['client_id'])


class TestReveal(Wire):
    def no_plain(self):
        """ PRIO 137: this api has no clear_net (loopback), so an admin login gets answers plain without reveal
        (secret_gate.standing); the tests of the redacted way take the transport's permission away """
        self.rec().plain = False

    def test_admin_plain_without_reveal_on_a_safe_transport(self):
        status, a = self.q(Q)
        self.assertEqual((status, a['value']), (200, VALUE))     # PRIO 137 (user decision): admin sees everything
        self.assertIs(a['secret'], True)                         # SECURITY>GUI-2-20 KANN 1: marked like a reveal
        self.assertEqual(self.sec.audits('secret_read'), [])     # no line per answer (one per login instead)

    def test_without_reveal_redacted_no_mark(self):
        self.no_plain()
        status, a = self.q(Q)
        self.assertEqual(status, 200, a)
        self.assertEqual(a['value'], MASKED)
        self.assertIs(a['secret'], False)      # SECURITY>WEB-82: the mark is always there
        self.assertEqual(self.sec.audits('secret_read'), [])

    def test_reveal_unredacted_and_marked(self):
        status, a = self.q(Q, reveal=True)
        self.assertEqual(status, 200, a)
        self.assertEqual(a['value'], VALUE)
        self.assertIs(a['secret'], True)
        self.assertEqual(len(self.sec.audits('secret_read')), 1)

    def test_reveal_false_same_as_without(self):
        self.no_plain()
        status, a = self.q(Q, reveal=False)
        self.assertEqual((status, a['value']), (200, MASKED))
        self.assertIs(a['secret'], False)

    def test_secret_result_only_with_reveal(self):
        status, a = self.q(Q_CODE)
        self.assertEqual((status, a['error']), (403, 'QueryRefused'))
        status, a = self.q(Q_CODE, reveal=True)
        self.assertEqual((status, a['value'], a['secret']), (200, 'MD-code-1234', True))

    def test_snapshot_and_async_snapshot(self):
        end = time.monotonic() + 3
        while time.monotonic() < end and self.core.ui_snapshots.get(SNAP)[0] == 0:
            time.sleep(0.01)
        status, a = self.q(SNAP, reveal=True)
        self.assertEqual((status, a['value'], a['secret']), (200, VALUE, True))
        status, a = self.q(SNAP, reveal=True, **{'async': True})
        self.assertEqual((status, a['value'], a['secret']), (200, VALUE, True))
        self.no_plain()
        status, a = self.q(SNAP, **{'async': True})
        self.assertEqual(a['value'], MASKED)
        self.assertIs(a['secret'], False)

    def test_reveal_must_be_bool(self):
        for bad in ('yes', 1, None, [True]):
            with self.subTest(bad=bad):
                status, a = self.q(Q, reveal=bad)
                self.assertEqual((status, a['error']), (400, 'WireError'))
        self.assertEqual(self.sec.audits('secret_read'), [])

    def test_reveal_below_admin_refused(self):
        op = self.ok_login(call=OP, pw=PW, conn='conn-op')
        query('zzgui.op', role='operator', local_only=False)(lambda core: dict(VALUE))
        status, a = self.req('query', op['token'], {'name': 'zzgui.op', 'reveal': True}, conn='conn-op')
        self.assertEqual((status, a['error']), (403, 'QueryRefused'))
        self.assertIn('admin', a['msg'])

    def test_call_passes_reveal(self):
        seen = []
        real = __import__('core.ui_port.commands', fromlist=['dispatch']).dispatch

        def spy(*args, **kw):
            seen.append(kw.get('reveal'))
            return real(*args, **kw)
        with mock.patch('core.ui_port.net.api.commands.dispatch', spy):
            self.req('call', self.adm['token'], {'name': 'zzgui.admin', 'reveal': True})
            self.req('call', self.adm['token'], {'name': 'zzgui.admin'})
        self.assertEqual(seen, [True, False])


class TestStepUp(Wire):
    def test_required_is_its_own_error(self):
        self.step_up(True)
        status, a = self.q(Q, reveal=True)
        self.assertEqual((status, a['error']), (403, 'StepUpRequired'))
        self.assertEqual(self.sec.audits('secret_read'), [])

    def test_step_up_then_reveal(self):
        self.step_up(True)
        status, a = self.req('step_up', self.adm['token'], {'password': ADM_PW})
        from core.ui_port.clients import STEP_UP_S
        self.assertEqual((status, a), (200, {'ok': True, 'valid_s': int(STEP_UP_S)}))
        self.assertTrue(self.rec().step_up_ok())
        self.assertEqual(len(self.sec.audits('step_up')), 1)
        status, a = self.q(Q, reveal=True)
        self.assertEqual((status, a['value'], a['secret']), (200, VALUE, True))

    def test_wrong_password_counts_as_login_fail(self):
        status, a = self.req('step_up', self.adm['token'], {'password': 'wrong-MD4'})
        self.assertEqual((status, a['error']), (403, 'Refused'))
        self.assertFalse(self.rec().step_up_ok())
        self.assertEqual(len(self.sec.reports('login_fail')), 1)
        self.assertEqual(self.sec.audits('step_up_fail')[0][5]['why'], 'bad_pw')
        status, _ = self.q(Q)       # the login itself stays
        self.assertEqual(status, 200)

    def test_missing_password(self):
        for body in ({}, {'password': ''}, {'password': 5}, {'password': 'x' * 300}):
            with self.subTest(body=body):
                status, a = self.req('step_up', self.adm['token'], body)
                self.assertEqual(status, 403)
        self.assertFalse(self.rec().step_up_ok())

    def test_brake_waiting_no_check(self):
        self.sec.wait = 30.0
        checked = len(self.acc.checked)
        status, a = self.req('step_up', self.adm['token'], {'password': ADM_PW})
        self.assertEqual(status, 403)
        self.assertEqual(len(self.acc.checked), checked)        # no password check while braked
        self.assertFalse(self.rec().step_up_ok())
        self.assertEqual(self.sec.audits('step_up_fail')[0][5]['why'], 'waiting')

    def test_brake_raises_refuses(self):
        self.sec.raise_wait = True
        status, _ = self.req('step_up', self.adm['token'], {'password': ADM_PW})
        self.assertEqual(status, 403)
        self.assertFalse(self.rec().step_up_ok())

    def test_only_admin(self):
        op = self.ok_login(call=OP, pw=PW, conn='conn-op')
        checked = len(self.acc.checked)
        status, a = self.req('step_up', op['token'], {'password': PW}, conn='conn-op')
        self.assertEqual((status, a['error']), (403, 'Refused'))
        self.assertEqual(len(self.acc.checked), checked)

    def test_needs_the_login(self):
        status, a = self.req('step_up', 'no-such-token', {'password': ADM_PW})
        self.assertEqual(status, 401)
        status, a = self.req('step_up', self.adm['token'], {'password': ADM_PW}, conn='other-conn')
        self.assertEqual(status, 401)
        self.assertFalse(self.rec().step_up_ok())

    def test_brake_of_reveals_is_429(self):
        for _ in range(secret_gate.READS_PER_HOUR):
            self.assertEqual(self.q(Q, reveal=True)[0], 200)
        status, a = self.q(Q, reveal=True)
        self.assertEqual((status, a['error']), (429, 'QueryRefused'))
        self.assertEqual(self.q(Q)[0], 200)        # without reveal the login goes on

    def test_record_gone_no_login_fail(self):
        """ SECURITY>WEB-46 KANN 1: the right password while the record is gone counts into no brake """
        from core.ui_port.clients import ClientRegistry
        with mock.patch.object(ClientRegistry, 'get', return_value=None):
            status, a = self.req('step_up', self.adm['token'], {'password': ADM_PW})
        self.assertEqual((status, a['error']), (403, 'Refused'))
        self.assertEqual(self.sec.reports('login_fail'), [])
        self.assertEqual(self.sec.audits('step_up_fail')[0][5]['why'], 'no_record')
        status, a = self.req('step_up', self.adm['token'], {'password': 'wrong-MD4'})     # counter check
        self.assertEqual(len(self.sec.reports('login_fail')), 1)

    def test_password_never_logged_or_audited(self):
        self.req('step_up', self.adm['token'], {'password': 'wrong-MD4-zz'})
        self.req('step_up', self.adm['token'], {'password': ADM_PW})
        self.assert_no_secrets(ADM_PW, 'wrong-MD4-zz')
        self.assertNotIn(ADM_PW, repr(self.sec.calls))
        self.assertNotIn('wrong-MD4-zz', repr(self.sec.calls))


class TestPeer(Wire):
    def test_peer_on_the_record_and_in_the_audit(self):
        other = self.ok_login(call=OP, pw=PW, conn='conn-op', ip='192.0.2.10')
        self.assertEqual(self.rec(other).peer, '192.0.2.10')
        self.assertEqual(self.rec().peer, '127.0.0.1')
        self.q(Q, reveal=True)
        self.assertEqual(self.sec.audits('secret_read')[0][4], '127.0.0.1')


class TestParts(unittest.TestCase):
    def test_listener_way(self):
        from web.gui_listener import POST_WAYS
        from core.ui_port.net.api import WAYS
        self.assertIn('step_up', POST_WAYS)
        self.assertIn('step_up', WAYS)

    def test_switch_default_off_bool_only(self):
        self.assertIs(getNew_web_area_cfg('gui')['step_up'], False)
        self.assertIs(normalize_web_area_cfg('gui', {'step_up': True})['step_up'], True)
        for bad in ('yes', 1, None):
            self.assertIs(normalize_web_area_cfg('gui', {'step_up': bad})['step_up'], False)


if __name__ == '__main__':
    unittest.main()
