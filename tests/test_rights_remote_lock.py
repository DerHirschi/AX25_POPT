"""DEV-Rechte: global switch 'lock remote control for all connections' in the rights manager
(KOORDINATION>RECHTE-14/-16, spec berichte/SPEC_FERNSTEUERUNG_SPERREN.md; core and other hooks DEV-Security,
core/security/remote_lock).

While locked: no login counts for the CLI lists, PRP admin / log download / remote monitors are refused.
is_cli_right is NOT locked - it is the telnet guest protection (a guest may not appear under a sysop's call).
All calls invented (MD<n>xxx); the lock file lives in a temp folder.
"""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.security import remote_lock
from UserDB.rights_manager import PRPRightsManager, REMOTE_LOCK_PRP_FUNCTIONS, remote_control_locked

LEVELS = {'guest': {'no_login': ['QUIT'], 'with_login': []},
          'minimal': {'no_login': ['QUIT'], 'with_login': []},
          'telnet_guest': {'no_login': ['QUIT'], 'with_login': []},
          'basic': {'no_login': ['QUIT', 'NODES'], 'with_login': ['all']},
          # extended gives the monitors and the log download already WITHOUT a login
          'extended': {'no_login': ['QUIT', 'NODES', 'gui_rem_mon', 'cli_rem_mon', 'prp_log_dl', 'cli_esc'],
                       'with_login': ['all']},
          'admin': {'no_login': ['all'], 'with_login': ['all']}}
CALLS = {'MD1ADM': 'admin', 'MD2EXT': 'extended', 'MD3BAS': 'basic', 'MD4GST': 'guest'}


class _FakeDB:
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        return self.db.get(call_str, self.db.get(call_str.split('-')[0]))


def _manager(prp_login=False):
    rm = PRPRightsManager.__new__(PRPRightsManager)
    rm._user_db = _FakeDB({call: SimpleNamespace(rights=level, blocked=False, auth_password=None, sys_pw='')
                           for call, level in CALLS.items()})
    rm._predefined_levels = dict(LEVELS)
    rm._global_rights = {'default_level': 'basic', 'remote_access_allowed': True, 'block_list': []}
    rm._prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda call: prp_login),
                                   connection=None,
                                   prp_state_manager=SimpleNamespace(pending_states={}),
                                   prp_tx=lambda *a, **kw: None)
    return rm


class _LockFile(unittest.TestCase):
    """ the real core/security/remote_lock on a temp file """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'security', 'remote_lock.json')
        remote_lock.set_path(self.path)
        self.addCleanup(remote_lock.set_path, os.path.join(remote_lock.CFG_data_path, 'security',
                                                           remote_lock.FILE_NAME))
        p = patch('UserDB.rights_manager.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.right_level_tab = LEVELS
        cfg.global_rights = {'default_level': 'basic'}

    def lock(self, on: bool):
        with patch('core.security.get_security', side_effect=RuntimeError('no security in this test')):
            remote_lock.set_remote_locked(on, by='test')


class DelegationTest(_LockFile):

    def test_follows_the_security_state(self):
        self.assertFalse(remote_control_locked())          # no file: factory state, open
        self.lock(True)
        self.assertTrue(remote_control_locked())
        remote_lock.set_path(self.path)                    # read again from disk: survives a restart
        self.assertTrue(remote_control_locked())
        self.lock(False)
        self.assertFalse(remote_control_locked())

    def test_broken_file_counts_as_locked(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'w', encoding='utf-8') as file:
            file.write('{broken')
        remote_lock.set_path(self.path)
        with self.assertLogs(remote_lock.logger, 'ERROR'):
            self.assertTrue(remote_control_locked())

    def test_error_counts_as_locked(self):
        with patch('UserDB.rights_manager.is_remote_locked', return_value=None):
            self.assertTrue(remote_control_locked())


class CliListTest(_LockFile):

    def test_no_login_counts_while_locked(self):
        for prp_login in (False, True):
            rm = _manager(prp_login)
            for call in CALLS:
                for cli_type in ('NODE', 'BOX', 'SYSOP'):
                    no_login = rm.get_allowed_cli_commands(call, cli_type, False)
                    self.lock(True)
                    try:
                        for is_auth in (False, True):
                            locked = rm.get_allowed_cli_commands(call, cli_type, is_auth)
                            if prp_login:
                                # without the lock the PRP login would count; with it, only the no-login list
                                self.assertEqual(set(locked), set(_manager(False).get_allowed_cli_commands(
                                    call, cli_type, False)), (call, cli_type, is_auth))
                            else:
                                self.assertEqual(set(locked), set(no_login), (call, cli_type, is_auth))
                    finally:
                        self.lock(False)

    def test_login_still_counts_when_unlocked(self):
        rm = _manager()
        self.assertGreater(len(rm.get_allowed_cli_commands('MD3BAS', 'NODE', True)),
                           len(rm.get_allowed_cli_commands('MD3BAS', 'NODE', False)))


class PrpFunctionTest(_LockFile):

    def test_admin_logdl_monitors_refused(self):
        for prp_login in (False, True):
            rm = _manager(prp_login)
            self.assertTrue(rm.is_function_allowed('MD2EXT', 'gui_rem_mon'))     # without login, extended
            self.assertTrue(rm.is_function_allowed('MD2EXT', 'prp_log_dl'))
            self.lock(True)
            try:
                for call in CALLS:
                    for function in REMOTE_LOCK_PRP_FUNCTIONS:
                        self.assertFalse(rm.is_function_allowed(call, function), (call, function, prp_login))
                self.assertTrue(rm.is_function_allowed('MD2EXT', 'cli_esc'))       # stays
            finally:
                self.lock(False)

    def test_refusal_is_logged(self):
        rm = _manager()
        self.lock(True)
        with self.assertLogs(remote_lock.logger, 'INFO') as logs:
            self.assertFalse(rm.is_function_allowed('MD1ADM', 'prp_admin'))
        self.assertTrue(any('remote control is locked' in line for line in logs.output))


class TelnetGuestProtectionTest(_LockFile):
    """ the lock must not weaken the telnet guest protection (SECURITY>RECHTE-6): a guest under the call of
    a station with routing_sysop stays 'reserved' while locked """

    def test_is_cli_right_not_locked(self):
        rm = _manager()
        self.lock(True)
        self.assertTrue(rm.is_cli_right('MD1ADM', 'routing_sysop', True))
        self.assertTrue(rm.is_cli_right('MD2EXT', 'routing_sysop', True))
        self.assertFalse(rm.is_cli_right('MD4GST', 'routing_sysop', True))

    def test_guest_with_sysop_call_reserved(self):
        from ax25.ax25_ports.telnet import own_calls
        rm = _manager()
        check = lambda call: rm.is_cli_right(call, 'routing_sysop', True)
        with patch.object(own_calls, 'own_station_calls', return_value=[]), \
                patch.object(own_calls, '_bbs_calls', return_value=set()):
            for locked in (False, True):
                self.lock(locked)
                self.assertTrue(own_calls.guest_refused('MD1ADM-5', check), locked)
                self.assertFalse(own_calls.guest_refused('MD4GST', check), locked)


if __name__ == '__main__':
    unittest.main()
