"""
R43 rights findings (DEV-Rechte FEHLERJAGD_RECHTE_R42 "Offen", KOORDINATION>PRP-53, SECURITY>PRP-51):
P5  the PRP login ends with a remote lock (also one in between: lock_generation) - after unlocking a new
    login is needed, as SYS and SYS-Web. Every reader of own 'login_ok' goes through prp_auth.login_valid.
P6  a changed or removed PRP password ends the login (HMAC fingerprint of the password, never the password).
P3  running subscriptions (remote monitor, CLI-ESC, log stream) are checked against lock and rights again.
P4  the log stream needs the prp_admin right as well as the login.
P9  a deferred restart/reboot/shutdown runs only if lock, admin right and login still allow it.
Each with a counter-check (the old behaviour). Invented calls (MD<n>xxx).
"""
import hashlib
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp import prp_auth_handler, prp_log_stream, prp_state_manager
from prp.prp_admin import prpAdmin_handler
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP
from prp.prp_auth_handler import PRPAuthHandler
from prp.prp_const import PRP_OPT_LOGIN_REQ, PRP_OPT_LOGOUT
from prp.prp_state_manager import PRPStateManager, RIGHTS_RECHECK_S
from tests.test_prp_phase1 import _admin, _last_response
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret

CALL = 'MD2RCK'


class _Lock:
    """ stands in for core.security.remote_lock: locked flag and generation """
    def __init__(self):
        self.locked = False
        self.gen = 1
        self.broken = False

    def is_locked(self):
        return self.locked

    def generation(self):
        if self.broken:
            raise OSError('lock state unreadable')
        return self.gen

    def lock(self):
        self.locked = True
        self.gen += 1

    def unlock(self):
        self.locked = False


class _Core:
    """ own login state per test (a SimpleNamespace is not weak-referenceable: shared fallback state) """


class _Root:
    def __init__(self):
        self.uid = CALL
        self.to_call_str = CALL
        self.port_handler = _Core()
        self.is_handshake = True
        self.own = {}
        self.dropped = 0
        self.prp_state_manager = SimpleNamespace(set_own=self.own.__setitem__, get_own=self.own.get,
                                                 set_remote=lambda k, v: None, add_pending=lambda *a: None,
                                                 drop_unallowed=self._drop)
        self.password = 'k3x9qwz7'
        self.prp_rights = SimpleNamespace(get_auth_password=lambda c: self.password,
                                          get_prp_secret=secret_of(lambda c: self.password),
                                          is_remote_access_allowed=lambda c: True)
        self.tx = []

    def _drop(self):
        self.dropped += 1

    def prp_tx(self, opt_id, tx_flag, data, prio=False):
        self.tx.append((opt_id, tx_flag, bytes(data)))


class AuthBase(unittest.TestCase):
    def setUp(self):
        self.rl = _Lock()
        for name, value in (('report_conn', mock.Mock()), ('_sec_login_wait', lambda c: None),
                            ('is_remote_locked', self.rl.is_locked), ('lock_generation', self.rl.generation),
                            ('remote_lock_refused', lambda *a, **k: None)):
            p = mock.patch.object(prp_auth_handler, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.root = _Root()
        self.auth = PRPAuthHandler(self.root)

    def login(self):
        self.auth.handle_login_req(True, b'')
        nonce = [d for o, t, d in self.root.tx if o == PRP_OPT_LOGIN_REQ and not t][-1]
        pw = hashlib.sha256(self.root.password.encode()).digest()
        self.auth.handle_login_resp(True, hashlib.sha256(pw + nonce).digest())
        self.assertTrue(self.auth.is_authenticated(CALL))
        self.root.tx.clear()

    def assertEnded(self):
        self.assertFalse(self.auth.is_authenticated(CALL))
        self.assertIs(self.root.own.get('login_ok'), False)
        self.assertIsNone(self.auth.admin_sig._rx_key)                 # the signing key is gone
        self.assertIn((PRP_OPT_LOGOUT, False, b''), self.root.tx)     # the other station is told
        self.assertGreaterEqual(self.root.dropped, 1)                  # subscriptions follow the logout


class TestP5LoginEndsWithTheLock(AuthBase):
    def test_lock_ends_the_login_and_unlock_does_not_bring_it_back(self):
        self.login()
        self.rl.lock()
        with self.assertLogs(prp_auth_handler.logger, level='WARNING') as log:
            self.assertFalse(self.auth.is_authenticated(CALL))
        self.assertIn('remote lock', '\n'.join(log.output))
        self.rl.unlock()
        self.assertEnded()

    def test_lock_and_unlock_in_between_ends_it_too(self):
        """ nobody asked while it was locked: the generation tells """
        self.login()
        self.rl.lock()
        self.rl.unlock()
        with self.assertLogs(prp_auth_handler.logger, level='WARNING'):
            self.assertFalse(self.auth.login_valid())
        self.assertEnded()

    def test_counter_check_old_rule_only_hid_it(self):
        """ Gegenprobe: the old check (login_ok and not locked) counts the login again after unlocking """
        self.login()
        self.rl.lock()
        self.rl.unlock()
        self.assertTrue(self.root.own.get('login_ok') and not self.rl.is_locked())

    def test_new_login_after_unlock_works(self):
        self.login()
        self.rl.lock()
        self.rl.unlock()
        with self.assertLogs(prp_auth_handler.logger, level='WARNING'):
            self.auth.login_valid()
        self.login()

    def test_generation_unreadable_means_not_logged_in(self):
        self.login()
        self.rl.broken = True
        with self.assertLogs(prp_auth_handler.logger, level='WARNING'):
            self.assertFalse(self.auth.login_valid())
        self.rl.broken = False
        self.assertFalse(self.auth.login_valid())          # ended, not only hidden

    def test_unchanged_login_holds(self):
        self.login()
        for _ in range(3):
            self.assertTrue(self.auth.login_valid())
        self.assertEqual(self.root.tx, [])


class TestP6PasswordChange(AuthBase):
    def test_changed_password_ends_the_login(self):
        self.login()
        self.root.password = 'n3w-pw-77'
        with self.assertLogs(prp_auth_handler.logger, level='WARNING') as log:
            self.assertFalse(self.auth.login_valid())
        self.assertIn('password', '\n'.join(log.output))
        self.root.password = 'k3x9qwz7'                    # back again: still a new login needed
        self.assertEnded()

    def test_removed_password_ends_the_login(self):
        self.login()
        self.root.password = ''
        with self.assertLogs(prp_auth_handler.logger, level='WARNING'):
            self.assertFalse(self.auth.login_valid())

    def test_fingerprint_is_not_the_password(self):
        self.login()
        fp = self.auth._login_pw_fp
        self.assertNotIn(self.root.password.encode(), fp)
        self.assertNotEqual(fp, hashlib.sha256(self.root.password.encode()).digest())
        other = PRPAuthHandler(_Root())
        self.assertNotEqual(other._pw_fingerprint(self.root.password), fp)     # salt per link

    def test_counter_check_without_fingerprint_the_old_login_counted(self):
        """ Gegenprobe: login_ok alone stays True after the change """
        self.login()
        self.root.password = 'n3w-pw-77'
        self.assertIs(self.root.own.get('login_ok'), True)


class TestDirectReaders(AuthBase):
    """ MUSS 3: no reader of own 'login_ok' around login_valid """

    def test_admin_handler_asks_the_auth_handler(self):
        admin, root = _admin(logged_in=True)
        root.prp_auth = SimpleNamespace(login_valid=lambda: False)
        self.assertFalse(admin.remote_logged_in)            # login_ok says True, the auth handler says no
        root.prp_auth = SimpleNamespace(login_valid=lambda: True)
        self.assertTrue(admin.remote_logged_in)

    def test_admin_handler_error_is_not_logged_in(self):
        admin, root = _admin(logged_in=True)
        root.prp_auth = SimpleNamespace(login_valid=mock.Mock(side_effect=RuntimeError('x')))
        with self.assertLogs(prpAdmin_handler.logger, level='WARNING'):
            self.assertFalse(admin.remote_logged_in)

    def test_admin_request_after_lock_and_unlock_needs_a_new_login(self):
        """ MUSS 5: login, lock, unlock, admin request -> refused, login required """
        self.login()
        admin, root = _admin(logged_in=True)
        root.prp_auth = self.auth
        self.rl.lock()
        self.rl.unlock()
        with self.assertLogs(prpAdmin_handler.logger, level='WARNING'):
            admin.execute_sub_op('u', ADMIN_SUB_OP['RESTART_POPT'], b'{}', request_seq=5)
        self.assertEqual(_last_response(root)['json'], {'status': 'error', 'reason': 'login required'})
        self.assertEqual(admin._deferred_actions, [])

    def test_protocol_handler_budget_follows_the_login(self):
        from prp.prp_protocol_handler import PRPProtocolHandler
        ph = PRPProtocolHandler.__new__(PRPProtocolHandler)
        ph._prp_root = self.root
        ph._prp_auth = self.auth
        ph._state_manager = self.root.prp_state_manager
        self.login()
        self.assertTrue(ph._peer_logged_in())
        self.rl.lock()
        self.rl.unlock()
        with self.assertLogs(prp_auth_handler.logger, level='WARNING'):
            self.assertFalse(ph._peer_logged_in())


class _SMRoot:
    def __init__(self, allowed=True, logged_in=True):
        self.to_call_str = CALL
        self.uid = CALL
        self.allowed = allowed
        self.prp_auth = SimpleNamespace(is_authenticated=lambda c: logged_in)
        self.prp_rights = SimpleNamespace(is_function_allowed=lambda c, f: self.allowed)
        self.prp_remote_monitor = mock.Mock()
        self.prp_log_stream = mock.Mock()
        self.sent = []

    def prp_tx(self, *a, **k):
        self.sent.append(a)


class TestP3Recheck(unittest.TestCase):
    def sm(self, **kw):
        root = _SMRoot(**kw)
        sm = PRPStateManager(root)
        sm.own['gui_rem_mon'] = True
        sm.own['log_stream'] = True
        return sm, root

    def test_lost_right_ends_the_running_monitor(self):
        sm, root = self.sm()
        self.assertEqual(sm.recheck_rights(now=100.0), {})
        root.allowed = False                                # lock, block or lower level
        with self.assertLogs(prp_state_manager.logger, level='INFO'):
            changed = sm.recheck_rights(now=100.0 + RIGHTS_RECHECK_S)
        self.assertEqual(changed, {'gui_rem_mon': False, 'log_stream': False})
        self.assertIs(sm.own['gui_rem_mon'], False)
        root.prp_remote_monitor.abort.assert_called_once()

    def test_checked_at_most_every_interval(self):
        sm, root = self.sm()
        sm.recheck_rights(now=100.0)
        root.allowed = False
        self.assertEqual(sm.recheck_rights(now=100.0 + RIGHTS_RECHECK_S / 2), {})
        self.assertIs(sm.own['gui_rem_mon'], True)

    def test_nothing_running_nothing_asked(self):
        sm, root = self.sm()
        sm.own['gui_rem_mon'] = sm.own['log_stream'] = False
        root.prp_rights.is_function_allowed = mock.Mock(side_effect=AssertionError('asked'))
        self.assertEqual(sm.recheck_rights(now=100.0), {})

    def test_counter_check_without_recheck_it_runs_on(self):
        """ Gegenprobe: the monitor only looks at its own flag (is_subscribed) - a lost right changes nothing """
        sm, root = self.sm()
        root.allowed = False
        self.assertIs(sm.get_own('gui_rem_mon'), True)

    def test_tasker_rechecks_and_fails_closed(self):
        from prp.prp_remote import PRPremote
        rem = PRPremote.__new__(PRPremote)
        rem._uid = CALL
        own = {'gui_rem_mon': True, 'log_stream': True}
        rem._state_manager = SimpleNamespace(recheck_rights=mock.Mock(side_effect=RuntimeError('x')), own=own)
        with self.assertLogs(level='ERROR'):
            rem._recheck_rights()
        self.assertEqual(own, {'gui_rem_mon': False, 'log_stream': False})


class TestP4LogStreamNeedsAdmin(unittest.TestCase):
    def stream(self, login=True, admin=True):
        s = prp_log_stream.PRPLogStream.__new__(prp_log_stream.PRPLogStream)
        s._prp_root = SimpleNamespace(to_call_str=CALL,
                                      prp_auth=SimpleNamespace(is_authenticated=lambda c: login),
                                      prp_rights=SimpleNamespace(is_function_allowed=lambda c, f: admin
                                                                 if f == 'prp_admin' else True))
        return s

    def test_login_and_admin(self):
        self.assertTrue(self.stream()._authorized())

    def test_login_without_admin_right_ends(self):
        """ counter-check: before, the login alone was enough """
        self.assertFalse(self.stream(admin=False)._authorized())

    def test_no_login(self):
        self.assertFalse(self.stream(login=False)._authorized())

    def test_error_ends(self):
        s = self.stream()
        s._prp_root.prp_rights.is_function_allowed = mock.Mock(side_effect=RuntimeError('x'))
        with self.assertLogs(prp_log_stream.logger, level='WARNING'):
            self.assertFalse(s._authorized())


class TestP9DeferredRecheck(unittest.TestCase):
    def planned(self):
        admin, root = _admin()
        root.prp_auth = SimpleNamespace(login_valid=lambda: True)
        root.tx_busy = True
        admin.execute_sub_op('u', ADMIN_SUB_OP['RESTART_POPT'], b'{}', request_seq=3)
        self.assertEqual(_last_response(root)['json'], {'status': 'ok', 'action': 'restart'})
        root.tx_busy = False
        return admin, root

    def test_counter_check_unchanged_it_runs(self):
        admin, root = self.planned()
        admin.task()
        self.assertEqual(root.port_handler.restarts, [('prp', 'MD2SAW')])

    def test_lock_in_between_not_done(self):
        admin, root = self.planned()
        with mock.patch.multiple(prpAdmin_handler, is_remote_locked=lambda: True,
                                 remote_lock_refused=lambda *a, **k: None):
            with self.assertLogs(prpAdmin_handler.logger, level='WARNING') as log:
                admin.task()
        self.assertEqual(root.port_handler.restarts, [])
        self.assertIn('RESTART_POPT not done', '\n'.join(log.output))
        self.assertEqual(admin._deferred_actions, [])

    def test_admin_right_gone_not_done(self):
        admin, root = self.planned()
        root.prp_rights.is_function_allowed = lambda c, f: False
        with self.assertLogs(prpAdmin_handler.logger, level='WARNING'):
            admin.task()
        self.assertEqual(root.port_handler.restarts, [])

    def test_login_ended_not_done(self):
        admin, root = self.planned()
        root.prp_auth = SimpleNamespace(login_valid=lambda: False)
        with self.assertLogs(prpAdmin_handler.logger, level='WARNING') as log:
            admin.task()
        self.assertEqual(root.port_handler.restarts, [])
        self.assertIn('login ended', '\n'.join(log.output))


if __name__ == '__main__':
    unittest.main()
