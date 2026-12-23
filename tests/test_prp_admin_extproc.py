"""
PRP-Admin: managed external programs from remote (DEV-Direwolf S5, plan P-11).

extproc_list (SYS_INFO) and extproc_start/stop/restart (RESTART_POPT) by name only, through the
remote facade core/ext_process/remote.py. Only for admin rights AND after PRP login; status without
paths; actions answer at once. Tests use DEV-Direwolf's FakeExtManager (tests/ext_process_mgr_fake.py).
Until feature/direwolf (bce8c1c8) is in, only the 'no facade' tests run.
"""
import json
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin.prpAdmin_handler import PRPAdminHandler, ADMIN_SUB_OP, NO_LOGIN_OPS, SUB_OP_OPS
from prp.prp_admin.prp_admin_modules import prpAdminMod_system
from tests.test_prp_phase1 import _AdminRoot, _last_response

try:
    from core.ext_process import remote as ext_remote
    from tests.ext_process_mgr_fake import FakeExtManager, run_inline
except ImportError:         # feature/direwolf not merged yet
    ext_remote = None

needs_facade = unittest.skipIf(ext_remote is None, 'core/ext_process/remote.py missing (feature/direwolf S5)')

SYS_INFO = ADMIN_SUB_OP['SYS_INFO']
RESTART  = ADMIN_SUB_OP['RESTART_POPT']


class _Core:
    def __init__(self, mgr):
        self._mgr = mgr

    def get_ext_process(self):
        return self._mgr


def _admin(mgr=None, logged_in=True, admin_ok=True):
    root = _AdminRoot(admin_ok=admin_ok)
    root.prp_state_manager = SimpleNamespace(get_own=lambda k: logged_in if k == 'login_ok' else None)
    root.prp_auth = SimpleNamespace(login_valid=lambda: logged_in)     # P5/P6: asked instead of login_ok
    root.port_handler = _Core(mgr)
    return PRPAdminHandler(root), root


def _ask(admin, root, sub_op, req, seq=1):
    admin.execute_sub_op('u', sub_op, json.dumps(req).encode('utf-8'), request_seq=seq)
    return _last_response(root)


class _InlineFacade:
    """ One ExtProcessRemote per test whose actions run at once (no thread) """

    def __init__(self, mgr):
        self.rem = ext_remote.ExtProcessRemote(mgr, spawn=run_inline)
        self._patch = mock.patch.object(ext_remote, 'get_remote', side_effect=self._get)

    def _get(self, mgr):
        return self.rem if mgr is self.rem._mgr else ext_remote.ExtProcessRemote(mgr)

    def __enter__(self):
        self._patch.start()
        return self.rem

    def __exit__(self, *exc):
        self._patch.stop()


class TestOpTable(unittest.TestCase):
    def test_ops_belong_to_existing_sub_ops(self):
        # no new sub-op (protocol): older stations answer "op not allowed"
        self.assertIn('extproc_list', SUB_OP_OPS[SYS_INFO][1])
        for op in ('extproc_start', 'extproc_stop', 'extproc_restart'):
            self.assertIn(op, SUB_OP_OPS[RESTART][1])
        self.assertEqual(SUB_OP_OPS[SYS_INFO][0], 'sysinfo')
        self.assertEqual(SUB_OP_OPS[RESTART][0], 'restart')

    def test_none_without_login(self):
        for pair in NO_LOGIN_OPS:
            self.assertFalse(pair[1].startswith('extproc'), pair)
        for op in ('extproc_list', 'extproc_start', 'extproc_stop', 'extproc_restart'):
            self.assertIn(op, prpAdminMod_system.AdminSystemModule.OPS_LOGIN_REQUIRED)

    def test_no_op_for_a_leftover_instance(self):
        ops = set(SUB_OP_OPS[SYS_INFO][1]) | set(SUB_OP_OPS[RESTART][1])
        self.assertEqual({o for o in ops if o.startswith('extproc')},
                         {'extproc_list', 'extproc_start', 'extproc_stop', 'extproc_restart'})


class TestWithoutFacade(unittest.TestCase):
    """ PoPT without core/ext_process/remote.py or without a manager """

    def _no_import(self):
        real_import = __import__

        def _imp(name, *a, **kw):
            if name == 'core.ext_process.remote':
                raise ImportError(name)
            return real_import(name, *a, **kw)
        return mock.patch('builtins.__import__', side_effect=_imp)

    def test_list_unavailable(self):
        admin, root = _admin(mgr=None)
        with self._no_import():
            resp = _ask(admin, root, SYS_INFO, {'op': 'extproc_list'})
        self.assertEqual(resp['json'], {'status': 'ok', 'available': False, 'extproc': []})

    def test_control_unavailable(self):
        admin, root = _admin(mgr=None)
        with self._no_import():
            resp = _ask(admin, root, RESTART, {'op': 'extproc_stop', 'name': 'dw1'})
        self.assertEqual(resp['json'], {'status': 'error', 'reason': 'unavailable'})

    @needs_facade
    def test_no_manager(self):
        admin, root = _admin(mgr=None)
        self.assertEqual(_ask(admin, root, SYS_INFO, {'op': 'extproc_list'})['json']['available'], False)
        resp = _ask(admin, root, RESTART, {'op': 'extproc_start', 'name': 'dw1'}, seq=2)
        self.assertEqual(resp['json']['reason'], 'unavailable')


@needs_facade
class TestAccess(unittest.TestCase):
    def test_list_needs_login(self):
        mgr = FakeExtManager({'dw1': 'running'})
        admin, root = _admin(mgr, logged_in=False)
        with mock.patch('core.security.report_conn') as rep:
            resp = _ask(admin, root, SYS_INFO, {'op': 'extproc_list'})
        self.assertEqual(resp['json'], {'status': 'error', 'reason': 'login required'})
        rep.assert_called_once()

    def test_control_needs_login(self):
        mgr = FakeExtManager({'dw1': 'running'})
        admin, root = _admin(mgr, logged_in=False)
        with _InlineFacade(mgr), mock.patch('core.security.report_conn'):
            for seq, op in enumerate(('extproc_start', 'extproc_stop', 'extproc_restart'), 1):
                resp = _ask(admin, root, RESTART, {'op': op, 'name': 'dw1'}, seq=seq)
                self.assertEqual(resp['json']['reason'], 'login required', op)
        self.assertEqual(mgr.calls, [])

    def test_needs_admin_rights(self):
        mgr = FakeExtManager({'dw1': 'running'})
        admin, root = _admin(mgr, admin_ok=False)
        with _InlineFacade(mgr):
            resp = _ask(admin, root, RESTART, {'op': 'extproc_stop', 'name': 'dw1'})
        self.assertTrue(resp['nack'])
        self.assertEqual(mgr.calls, [])

    def test_control_not_under_sys_info(self):
        # SYS_INFO stays reading: a control op there is refused, nothing runs
        mgr = FakeExtManager({'dw1': 'running'})
        admin, root = _admin(mgr)
        with _InlineFacade(mgr):
            resp = _ask(admin, root, SYS_INFO, {'op': 'extproc_stop', 'name': 'dw1'})
        self.assertEqual(resp['json']['status'], 'error')
        self.assertIn('not allowed', resp['json']['reason'])
        self.assertEqual(mgr.calls, [])


@needs_facade
class TestList(unittest.TestCase):
    def test_list_fields_without_paths(self):
        mgr = FakeExtManager({'dw1': 'running', 'dw2': 'stopped'})
        mgr.set_text('dw2', last_error="[Errno 2] No such file or directory: '/opt/dw/direwolf'",
                      note=r'conf C:\dw\direwolf.conf read')
        admin, root = _admin(mgr)
        resp = _ask(admin, root, SYS_INFO, {'op': 'extproc_list'})['json']
        self.assertEqual(resp['status'], 'ok')
        self.assertTrue(resp['available'])
        self.assertEqual([st['name'] for st in resp['extproc']], ['dw1', 'dw2'])
        allowed = set(ext_remote.STATUS_FIELDS) | {'busy'}
        for st in resp['extproc']:
            self.assertLessEqual(set(st), allowed)
            for key in ('exe', 'conf', 'argv', 'args', 'path', 'autostart', 'ready_port'):
                self.assertNotIn(key, st)
        raw = json.dumps(resp)
        self.assertNotIn('/opt', raw)
        self.assertNotIn('direwolf.conf', raw)
        self.assertEqual(resp['extproc'][0]['state'], 'running')
        self.assertEqual(resp['extproc'][1]['last_error'], '[Errno 2] No such file or directory:')

    def test_sysinfo_unchanged(self):
        admin, root = _admin(FakeExtManager({'dw1': 'running'}))
        resp = _ask(admin, root, SYS_INFO, {})['json']
        self.assertIn('sysinfo', resp)
        self.assertNotIn('extproc', resp)


@needs_facade
class TestControl(unittest.TestCase):
    def test_actions(self):
        mgr = FakeExtManager({'dw1': 'running'})
        admin, root = _admin(mgr)
        with _InlineFacade(mgr):
            for seq, (op, action) in enumerate((('extproc_stop', 'stop'), ('extproc_start', 'start'),
                                                ('extproc_restart', 'restart')), 1):
                resp = _ask(admin, root, RESTART, {'op': op, 'name': 'dw1'}, seq=seq)
                self.assertEqual(resp['json'], {'status': 'ok', 'action': action, 'name': 'dw1',
                                                'result': 'started'})
        self.assertEqual(mgr.calls, [('stop', 'dw1'), ('start', 'dw1'), ('restart', 'dw1')])

    def test_never_restarts_popt(self):
        mgr = FakeExtManager({'dw1': 'running'})
        admin, root = _admin(mgr)
        with _InlineFacade(mgr), mock.patch.object(admin, 'schedule_after_tx') as sched:
            _ask(admin, root, RESTART, {'op': 'extproc_restart', 'name': 'dw1'})
        sched.assert_not_called()

    def test_name_case_insensitive(self):
        mgr = FakeExtManager({'DW1': 'running'})
        admin, root = _admin(mgr)
        with _InlineFacade(mgr):
            resp = _ask(admin, root, RESTART, {'op': 'extproc_stop', 'name': 'dw1'})
        self.assertEqual(resp['json']['name'], 'DW1')
        self.assertEqual(mgr.calls, [('stop', 'DW1')])

    def test_unknown_names(self):
        mgr = FakeExtManager({'dw1': 'running'})
        admin, root = _admin(mgr)
        with _InlineFacade(mgr):
            for seq, name in enumerate(('dw9', '', None, 5, '/usr/bin/direwolf', '../dw1', 'x' * 500), 1):
                resp = _ask(admin, root, RESTART, {'op': 'extproc_start', 'name': name}, seq=seq)
                self.assertEqual(resp['json'], {'status': 'error', 'reason': 'unknown'}, name)
        self.assertEqual(mgr.calls, [])

    def test_busy(self):
        mgr = FakeExtManager({'dw1': 'running'})
        admin, root = _admin(mgr)
        held = []
        rem = ext_remote.ExtProcessRemote(mgr, spawn=lambda target, name: held.append(target))
        with mock.patch.object(ext_remote, 'get_remote', return_value=rem):
            first = _ask(admin, root, RESTART, {'op': 'extproc_stop', 'name': 'dw1'}, seq=1)
            second = _ask(admin, root, RESTART, {'op': 'extproc_start', 'name': 'dw1'}, seq=2)
            listed = _ask(admin, root, SYS_INFO, {'op': 'extproc_list'}, seq=3)
        self.assertEqual(first['json']['result'], 'started')
        self.assertEqual(second['json'], {'status': 'error', 'reason': 'busy', 'name': 'dw1'})
        self.assertTrue(listed['json']['extproc'][0]['busy'])
        held[0]()
        self.assertEqual(mgr.calls, [('stop', 'dw1')])
        self.assertFalse(rem.is_busy('dw1'))

    def test_answer_does_not_wait(self):
        # the real facade runs the action in a thread: the answer is there before the action ends
        import threading
        gate = threading.Event()
        mgr = FakeExtManager({'dw1': 'running'})
        real_stop = mgr.stop
        mgr.stop = lambda name, timeout=None: (gate.wait(5), real_stop(name))[1]
        admin, root = _admin(mgr)
        rem = ext_remote.ExtProcessRemote(mgr)
        with mock.patch.object(ext_remote, 'get_remote', return_value=rem):
            resp = _ask(admin, root, RESTART, {'op': 'extproc_stop', 'name': 'dw1'})
        self.assertEqual(resp['json']['result'], 'started')
        self.assertEqual(mgr.calls, [])
        gate.set()
        for th in threading.enumerate():
            if th.name.startswith('ext_process-remote-'):
                th.join(5)
        self.assertEqual(mgr.calls, [('stop', 'dw1')])

    def test_no_worker_thread(self):
        mgr = FakeExtManager({'dw1': 'running'})
        admin, root = _admin(mgr)

        def _spawn(target, name):
            raise RuntimeError("can't start new thread")
        rem = ext_remote.ExtProcessRemote(mgr, spawn=_spawn)
        with mock.patch.object(ext_remote, 'get_remote', return_value=rem):
            resp = _ask(admin, root, RESTART, {'op': 'extproc_restart', 'name': 'dw1'})
        self.assertEqual(resp['json'], {'status': 'error', 'reason': 'failed', 'name': 'dw1'})
        self.assertFalse(rem.is_busy('dw1'))


if __name__ == '__main__':
    unittest.main()
