"""R70 S4 core_only, the listener's part (DEV-Web; the core: core/ui_port/net_admin.py, DEV-Core): GuiApi without
sockets.

  * net_admin's refusals (only at the core's computer, needs the switch 'remote system', only from the local user
    interface) answer 403; a command that needs the password again answers 403 StepUpRequired
  * gui.own_password_set (KANN 4): the hook ends the account's other logins (any SSID) with 'password_changed';
    the caller's login takes the new fingerprint and stays; logins of other accounts stay. Without the hook the
    fingerprint ends every login of the account (fail-closed). The audit never holds a password.
Counter check: without the 403 lines, the hook registration or the fingerprint update the tests of that part fail.
Calls MD<n>xxx, addresses RFC 5737 and loopback.
"""
import time
import unittest
from unittest import mock

from core.ui_port import clients, commands, net_admin, secret_gate
from core.ui_port.commands import COMMANDS, CommandRefused, command
from core.ui_port.net import api as net_api
from core.ui_port.queries import QueryRefused
from test_gui_net_api_r66 import C2, C3, Env

ADM = 'MD4ADM'
ADM2 = 'MD4ADM-2'
OTHER = 'MD5ADM'
ADM_PW = 'adm-pw-MD4-long1'
OLD, NEW = 'MD4-old-pw-1234', 'MD4-new-pw-5678'


class TestStatus(unittest.TestCase):
    def test_net_admin_texts_are_403(self):
        for text in (net_admin.CORE_ONLY_TEXT, net_admin.REMOTE_SYSTEM_TEXT, net_admin.LOCAL_TEXT):
            for cls in (CommandRefused, QueryRefused):
                status, body = net_api.error_answer(cls(f'zz.name: {text}'))
                self.assertEqual((status, body['error']), (403, cls.__name__), text)

    def test_step_up_for_a_command(self):
        status, body = net_api.error_answer(
            CommandRefused(f'{secret_gate.STEP_UP_REQUIRED}: userdb.set: enter the password again'))
        self.assertEqual((status, body['error']), (403, net_api.STEP_UP_ERROR))

    def test_other_refusals_stay(self):
        self.assertEqual(net_api.error_answer(CommandRefused('x: bad argument'))[0], 400)


class Admins(Env):
    def setUp(self):
        patch = mock.patch.dict(COMMANDS)
        patch.start()
        self.addCleanup(patch.stop)
        super().setUp()
        for call, home in ((ADM, 'h4'), (ADM2, 'h4'), (OTHER, 'h5')):
            self.acc.users[call] = ['admin', ADM_PW, home, False]
        self.a1 = self.ok_login(call=ADM, pw=ADM_PW)
        self.a2 = self.ok_login(call=ADM2, pw=ADM_PW, conn=C2)
        self.o = self.ok_login(call=OTHER, pw=ADM_PW, conn=C3)

    def alive(self):
        return sorted(login.call for login in self.api.store.logins())


class TestCoreOnly(Admins):
    def test_core_only_command_403(self):
        ran = []
        command('zzgui.core_only', role='admin')(lambda core: ran.append(1))     # local_only by default
        command('zzgui.remote_sys', role='admin')(lambda core: ran.append(2))
        with mock.patch.object(net_admin, 'CORE_ONLY', frozenset({'zzgui.core_only'})), \
                mock.patch.object(net_admin, 'REMOTE_SYSTEM', frozenset({'zzgui.remote_sys'})), \
                mock.patch.object(net_admin, 'remote_system_on', lambda: False):
            status, b = self.req('call', self.a1['token'], {'name': 'zzgui.core_only'})
            self.assertEqual((status, b['error']), (403, 'CommandRefused'))
            self.assertIn(net_admin.CORE_ONLY_TEXT, b['msg'])
            status, b = self.req('call', self.a1['token'], {'name': 'zzgui.remote_sys'})
            self.assertEqual((status, b['error']), (403, 'CommandRefused'))
            self.assertIn(net_admin.REMOTE_SYSTEM_TEXT, b['msg'])
        self.assertEqual(ran, [])


class TestPasswordChanged(Admins):
    def test_hook_is_the_listeners(self):
        self.assertEqual(clients._PW_HOOK[0], self.api.password_changed)
        self.api.close('test')
        self.assertIsNone(clients._PW_HOOK[0])

    def test_close_keeps_a_newer_hook(self):
        newer = self.make_api()
        self.api.close('test')
        self.assertEqual(clients._PW_HOOK[0], newer.password_changed)

    def test_others_end_the_caller_stays(self):
        self.acc.users[ADM][2] = self.acc.users[ADM2][2] = 'h4-new'      # the new password's hash
        clients.password_changed(ADM, self.a1['client_id'])
        self.assertEqual(self.alive(), [ADM, OTHER])
        ended = [c[3] for c in self.sec.calls if c[:3] == ('audit', 'gui', 'session_end')
                 and c[5].get('why') == 'password_changed']
        self.assertEqual(ended, [ADM2])
        self.api.store.sweep()          # the fingerprint check: the caller has the new one
        self.assertEqual(self.alive(), [ADM, OTHER])
        self.assertEqual(self.req('call', self.a1['token'], {'name': 'zzgui.mark'})[0], 200)      # still in

    def test_fingerprint_set_under_the_lock(self):
        """ SECURITY>WEB-47 KANN 1: through the store, and only for a login that is still there """
        login = [lg for lg in self.api.store.logins() if lg.call == ADM][0]
        with mock.patch.object(self.api.store, 'set_fingerprint', wraps=self.api.store.set_fingerprint) as spy:
            clients.password_changed(ADM, self.a1['client_id'])
        spy.assert_called_once()
        self.api.store.end(login, 'test')
        self.assertFalse(self.api.store.set_fingerprint(login, ('admin', 'h9')))

    def test_without_hook_every_login_of_the_account_ends(self):
        clients.set_password_changed_hook(None)
        self.acc.users[ADM][2] = self.acc.users[ADM2][2] = 'h4-new'
        clients.password_changed(ADM, self.a1['client_id'])        # nothing: no hook
        self.api.store.sweep()
        self.assertEqual(self.alive(), [OTHER])                     # fail-closed

    def test_own_password_set_over_the_wire(self):
        self.req('events/attach', self.a1['token'], {'ticket': self.a1['ticket']}, conn='c9')
        from UserDB import rights_manager

        def change(account, old, new, by=''):
            self.assertEqual((account, old, new), (ADM, OLD, NEW))
            self.acc.users[ADM][2] = self.acc.users[ADM2][2] = 'h4-new'
            return ''
        with mock.patch.object(rights_manager, 'change_own_gui_password', change), \
                mock.patch('core.security.get_security', lambda: self.sec):
            status, b = self.req('call', self.a1['token'], {'name': 'gui.own_password_set',
                                                            'args': {'old_password': OLD, 'new_password': NEW}})
            self.assertEqual(status, 200, b)
            until = time.monotonic() + 5
            while ADM2 in self.alive() and time.monotonic() < until:
                time.sleep(0.02)
        self.assertEqual(self.alive(), [ADM, OTHER])
        self.api.store.sweep()
        self.assertEqual(self.alive(), [ADM, OTHER])
        text = repr(self.sec.calls) + '\n'.join(self.log.lines)
        self.assertNotIn(OLD, text)
        self.assertNotIn(NEW, text)

    def test_audit_keeps_no_argument(self):
        self.assertIn('gui.own_password_set', commands.ARGS_NOT_AUDITED)


if __name__ == '__main__':
    unittest.main()
