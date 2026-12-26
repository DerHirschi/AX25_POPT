""" R62b (KOORDINATION>SECURITY-146): the incoming mode and the remote lock through the facade of the security system
(core/security/security_ui_port.py) and their values in the pure module core.security_modes.

- security.icon carries 'incoming' and 'remote_lock': cheap, fail closed (an error: 'ignore' / locked);
- security.incoming_set / security.remote_lock_set: admin, local only, never in NET_COMMANDS - also not to unlock;
  an unknown mode is refused with its reason (no exception); both are audited with the old and the new value;
- core.security_modes: the old names of core.security.incoming are the same objects; the module loads nothing of
  core.security (purity probe with counter-check).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import core.security.security_ui_port as sup
from core.security import incoming, remote_lock
from core.ui_port import COMMANDS, CommandRefused, LocalClient, QueryRefused, QUERIES
from core.ui_port.client import NetSession
from core.ui_port.plain import thaw
from test_security_ui_port import sec_core
from test_ui_port_s2_facade import tasker_round

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
NEW_COMMANDS = ('security.incoming_set', 'security.remote_lock_set')


class FakeSecurity:
    """ what the facade uses of the security API; records the switches and the audit """
    def __init__(self, mode='allow', fail=None, errors=()):
        self.mode, self.fail, self.errors = mode, fail, list(errors)
        self.sets, self.audits = [], []

    def incoming_mode(self):
        if self.fail:
            raise self.fail
        return self.mode

    def set_incoming_mode(self, mode, who='', save=True):
        if self.fail:
            raise self.fail
        self.sets.append((mode, who))
        if not self.errors:
            self.mode = mode
        return self.errors

    def audit(self, *args, **kwargs):
        self.audits.append((args, kwargs))

    def state(self):
        return {'level': 'ok', 'notices_open': 0}

    def snapshot(self):
        return {'status': {'running': True, 'enabled': True}}


class LockFileCase(unittest.TestCase):
    """ remote_lock on a file of its own """
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_r62b_')
        old_path = remote_lock._path
        remote_lock.set_path(os.path.join(self.dir, remote_lock.FILE_NAME))
        self.addCleanup(remote_lock.set_path, old_path)
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.sec = FakeSecurity()
        patcher = mock.patch('core.security.get_security', lambda: self.sec)
        patcher.start()
        self.addCleanup(patcher.stop)


class TestIconFields(LockFileCase):
    def icon(self, security):
        return sup._icon(SimpleNamespace(get_security=lambda: security))

    def test_fields_and_values(self):
        got = self.icon(FakeSecurity('reject'))
        self.assertEqual(got['incoming'], 'reject')
        self.assertEqual(got['remote_lock'], {'locked': False, 'by': '', 'since': 0.0, 'error': ''})
        remote_lock.set_remote_locked(True, by='gui')
        got = self.icon(FakeSecurity('allow'))
        self.assertEqual(got['incoming'], 'allow')
        self.assertTrue(got['remote_lock']['locked'])
        self.assertEqual(got['remote_lock']['by'], 'gui')

    def test_fail_closed(self):
        """ never safer than the station: what the facade cannot read is 'unknown' - neither 'ignore' nor 'allow'
            (RECHTE>KOORDINATION-80 SOLL 1: without a security system the ports are open) """
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.icon(FakeSecurity(fail=RuntimeError('x')))['incoming'], 'unknown')
        for told in ('open', None, 0, 1, True, ' allow', 'ALLOW'):                      # no mode
            self.assertEqual(self.icon(FakeSecurity(told))['incoming'], 'unknown', told)
        self.assertEqual(self.icon(None)['incoming'], 'unknown')                         # no security system
        self.assertEqual(self.icon(FakeSecurity('ignore'))['incoming'], 'ignore')       # counter-check: told
        with mock.patch('core.security.remote_lock.lock_state', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertTrue(self.icon(FakeSecurity())['remote_lock']['locked'])
        for state in ({}, {'locked': None}, {'locked': 0}, None):
            with mock.patch('core.security.remote_lock.lock_state', return_value=state):
                self.assertTrue(self.icon(FakeSecurity())['remote_lock']['locked'], state)
        with open(remote_lock._path, 'w', encoding='utf-8') as f:
            f.write('{broken')
        remote_lock.set_path(remote_lock._path)                 # read again
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertTrue(self.icon(FakeSecurity())['remote_lock']['locked'])

    def test_cheap_no_lock_taken(self):
        """ asked every second: neither the lock of remote_lock nor a set of the security system """
        self.icon(FakeSecurity())                               # loaded once
        sec = FakeSecurity()
        done = []
        t = threading.Thread(target=lambda: done.append(self.icon(sec)), daemon=True)   # a regression hangs no run
        with remote_lock._lock:                                 # a switch in another thread holds the lock
            t.start()
            t.join(2.0)
            waited = t.is_alive()
        t.join(2.0)
        self.assertFalse(waited, 'security.icon waited for the lock of remote_lock')
        self.assertTrue(done)
        # (only the very first read after a start / set_path loads the file under the lock: _state None)
        self.assertEqual(sec.sets, [])

    def test_texts_bounded(self):
        with mock.patch('core.security.remote_lock.lock_state',
                        return_value={'locked': True, 'by': 'x' * 500, 'since': 'bad', 'error': 'e' * 500}):
            lock = self.icon(FakeSecurity())['remote_lock']
        self.assertEqual((len(lock['by']), lock['since'], len(lock['error'])),
                         (sup.BY_TEXT_MAX, 0.0, sup.ERROR_TEXT_MAX))


class TestIncomingSet(LockFileCase):
    def run_set(self, mode, security):
        return sup._incoming_set(SimpleNamespace(get_security=lambda: security), mode)

    def test_sets_with_who(self):
        sec = FakeSecurity()
        self.assertEqual(self.run_set('ignore', sec), {'ok': True, 'errors': []})
        self.assertEqual(sec.sets, [('ignore', 'gui')])

    def test_unknown_mode_reason_not_exception(self):
        sec = FakeSecurity()
        for bad in ('open', '', 'ALLOW', 'allow ', 'x' * 500):
            got = self.run_set(bad, sec)
            self.assertFalse(got['ok'])
            self.assertEqual(got['errors'][0][0], 'incoming_mode')
            self.assertNotIn('x' * 50, repr(got))                # no echo of the value
        self.assertEqual(sec.sets, [])

    def test_errors_and_failures_are_reasons(self):
        got = self.run_set('reject', FakeSecurity(errors=[('incoming_mode', 'not saved')]))
        self.assertEqual(got, {'ok': False, 'errors': [['incoming_mode', 'not saved']]})
        self.assertEqual(self.run_set('reject', None)['ok'], False)
        with self.assertLogs('PoPT', 'ERROR'):
            got = self.run_set('reject', FakeSecurity(fail=RuntimeError('secret detail')))
        self.assertEqual(got, {'ok': False, 'errors': [['incoming_mode', 'RuntimeError']]})

    def test_audit_old_and_new_through_the_real_api(self):
        """ the audit line of the real security system (set_cfg action sec_incoming_mode) has old and new """
        from core.security.admin import SecurityAdmin
        from core.security.api import SecurityAPI
        from core.security.config import getNew_security_cfg
        from core.security.engine import SecurityEngine
        eng = SecurityEngine(getNew_security_cfg(), self.dir, clock=lambda: 1_000_000.0)
        eng._running = True
        self.addCleanup(eng.stop)
        admin = SecurityAdmin(eng, cfg_get=lambda: eng.cfg, cfg_set=lambda _c: None, cfg_save=lambda: None)
        case = SimpleNamespace(api=SecurityAPI(eng, admin), eng=eng)
        got = sup._incoming_set(SimpleNamespace(get_security=lambda: case.api), 'ignore')
        self.assertEqual(got['ok'], True)
        audit = [a for a in case.eng._audit if a.get('action') == 'sec_incoming_mode']
        self.assertEqual((audit[-1]['detail'].get('old'), audit[-1]['detail'].get('new')), ('allow', 'ignore'))


class TestRemoteLockSet(LockFileCase):
    def test_switch_stored_and_audited_old_new(self):
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(sup._remote_lock_set(None, True), {'ok': True, 'stored': True, 'error': ''})
        self.assertTrue(remote_lock.is_remote_locked())
        with self.assertLogs('PoPT', 'WARNING'):
            sup._remote_lock_set(None, False)
        self.assertFalse(remote_lock.is_remote_locked())
        self.assertEqual([(a[1], k['old'], k['new'], k['call']) for a, k in self.sec.audits],
                         [('remote_lock_on', 'off', 'on', 'gui'), ('remote_lock_off', 'on', 'off', 'gui')])

    def test_same_state_marked_unchanged(self):
        """ RECHTE>KOORDINATION-80 KANN 3: a switch to the state it had is audited, marked unchanged """
        with self.assertLogs('PoPT', 'WARNING'):
            sup._remote_lock_set(None, False)
            sup._remote_lock_set(None, True)
        self.assertEqual([(k['old'], k['new'], k.get('unchanged', False)) for _a, k in self.sec.audits],
                         [('off', 'off', True), ('off', 'on', False)])

    def test_not_bool_and_failure(self):
        self.assertEqual(sup._remote_lock_set(None, 1)['ok'], False)
        self.assertFalse(remote_lock.is_remote_locked())
        with mock.patch('core.security.remote_lock.set_remote_locked', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(sup._remote_lock_set(None, False), {'ok': False, 'stored': False,
                                                                  'error': 'RuntimeError'})


class TestRegistration(unittest.TestCase):
    def test_roles_local_only(self):
        for name in NEW_COMMANDS:
            c = COMMANDS[name]
            self.assertEqual((c.role, c.local_only, c.result), ('admin', True, True), name)
        q = QUERIES['security.icon']
        self.assertEqual((q.role, q.local_only), ('operator', True))

    def test_never_from_afar(self):
        """ KOORDINATION>SECURITY-146: no network client - not even to unlock; not in NET_COMMANDS """
        from test_ui_port_s2_security import NET_COMMANDS, NET_QUERIES
        for name in NEW_COMMANDS:
            self.assertNotIn(name, NET_COMMANDS)
            self.assertNotIn(name, NET_QUERIES)
        self.assertNotIn('security.icon', NET_QUERIES)
        core = sec_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        for args in ({'on': False}, {'on': True}):
            with self.assertRaises(CommandRefused):
                NetSession(core, 'operator').call('security.remote_lock_set', **args)
            with self.assertRaises(CommandRefused):
                LocalClient(core, role='operator').call('security.remote_lock_set', **args)
        with self.assertRaises(CommandRefused):     # S4 core_only: off only at the core (on from afar: net_admin)
            NetSession(core, 'admin').call('security.remote_lock_set', on=False)
        for mode in ('allow', 'reject'):
            with self.assertRaises(CommandRefused):     # a network admin: net_admin.py (S4 core_only)
                NetSession(core, 'operator').call('security.incoming_set', mode=mode)
            with self.assertRaises(CommandRefused):
                LocalClient(core, role='operator').call('security.incoming_set', mode=mode)
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('security.icon')       # a network admin: net_admin.py (S4)
        with self.assertRaises(CommandRefused):           # strict types of the framework: 1 is no bool
            LocalClient(core, role='admin').call('security.remote_lock_set', on=1)

    def test_local_operator_reads_icon(self):
        core = sec_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        tasker_round(core)                      # a snapshot is built in the core round
        got = thaw(LocalClient(core, role='operator').query('security.icon'))
        self.assertIn(got['incoming'], ('allow', 'ignore', 'reject'))
        self.assertIn('locked', got['remote_lock'])


class TestPureModes(unittest.TestCase):
    NAMES = ('MODE_ALLOW', 'MODE_IGNORE', 'MODE_REJECT', 'MODES', 'DEFAULT_MODE', 'FAIL_MODE', 'PORT_STATE',
             '_FROM_PORT_STATE', '_STRICTNESS', 'norm_mode', 'port_state', 'is_open', 'import_mode')

    def test_old_names_same_objects(self):
        import core.security_modes as modes
        for name in self.NAMES:
            self.assertIs(getattr(incoming, name), getattr(modes, name), name)
        self.assertEqual(modes.FAIL_MODE, 'ignore')
        for name in ('is_remote_locked', 'lock_state', 'set_remote_locked', 'refused', 'lock_generation'):
            self.assertTrue(callable(getattr(remote_lock, name)), name)

    @staticmethod
    def loaded_by(module: str) -> list:
        code = (f"import sys; import {module}; "
                "print(sorted(m for m in sys.modules if m == 'core.security' or m.startswith(('core.security.', "
                "'tkinter', 'cfg.popt_config', 'core.ui_port'))))")
        out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=60)
        if out.returncode:
            raise AssertionError(out.stderr[-2000:])
        return eval(out.stdout.strip().splitlines()[-1])        # noqa: S307 - our own print of a list

    def test_pure_with_counter_check(self):
        self.assertEqual(self.loaded_by('core.security_modes'), [])
        self.assertIn('core.security', self.loaded_by('core.security.incoming'))     # counter-check


if __name__ == '__main__':
    unittest.main()
