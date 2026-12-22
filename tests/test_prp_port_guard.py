import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 17 P3: protection of the access port with rollback (prp/prp_admin/port_guard.py and SET_CONFIG).
Confirmation, deadline, restart/crash (data/prp_rollback.json), fail-closed paths, no secrets in file/log.
"""
import json
import os
import shutil
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.port_manager import PORT_DISPLAY_KEYS
from prp.prp_admin import port_guard
from prp.prp_admin.port_guard import (LEVEL_DANGER, LEVEL_FREE, LEVEL_WARN, GuardError, PortGuard, access_level,
                                      access_ports, key_level, port_changes)
from prp.prp_admin.prp_admin_modules import prpAdminMod_config
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import AdminConfigModule, _cfg_encode
from prp.prp_admin.prp_admin_modules.prpAdminMod_files import is_denied
from prp.prp_admin.prpAdmin_handler import SUB_OP_OPS, needs_login


class _Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class _Cfg:
    """ POPT_CFG stand-in for the port part """
    def __init__(self, ports):
        self.ports = {k: dict(v) for k, v in ports.items()}
        self.saved = 0
        self.fail = None
        self.save_fail = None
        self.refuse = set()      # set_port_CFG_fm_id answers False (like POPT_CFG without parm_PortTyp)

    def get_port_CFG_fm_id(self, pid):
        return dict(self.ports.get(pid, {}))

    def set_port_CFG_fm_id(self, pid, cfg):
        if self.fail and pid in getattr(self, 'fail_ports', {pid}):
            raise self.fail
        if pid in self.refuse:
            return False
        self.ports[pid] = dict(cfg)
        return True

    def save_PORT_CFG_to_file(self):
        if self.save_fail:
            err, self.save_fail = self.save_fail, None       # fails once
            raise err
        self.saved += 1


class _PM:
    def __init__(self, result='reinit', groups=None):
        self.result = result
        self.applied, self.reinit = [], []
        self._groups = groups or {}

    def apply_port_cfg(self, pid):
        self.applied.append(pid)
        return self.result

    def reinit_port(self, pid):
        self.reinit.append(pid)

    def get_port_groups(self):
        return self._groups


class _Sec:
    def __init__(self):
        self.audits = []

    def audit(self, *args, **kw):
        self.audits.append((args, kw))


def _core(pm=None):
    sec = _Sec()
    return SimpleNamespace(port_manager=pm or _PM(), get_security=lambda: sec, sec=sec)


class LevelTest(unittest.TestCase):
    def test_free_keys_are_the_display_keys_of_the_port_manager(self):
        self.assertEqual(port_guard.FREE_KEYS, frozenset(PORT_DISPLAY_KEYS))

    def test_levels(self):
        self.assertEqual(key_level('parm_PortName'), LEVEL_FREE)
        for key in ('parm_T2', 'parm_T3', 'parm_N2', 'parm_PacLen', 'parm_MaxFrame', 'parm_TXD'):
            self.assertEqual(key_level(key), LEVEL_WARN, key)
        # every other key, also one added later, is dangerous (fail-closed)
        for key in ('parm_PortTyp', 'parm_PortParm', 'parm_baud', 'parm_kiss_TXD', 'parm_StationCalls',
                    'parm_dama_master', 'parm_new_key_2030'):
            self.assertEqual(key_level(key), LEVEL_DANGER, key)

    def test_every_default_port_key_has_a_level(self):
        for key in getNew_port_cfg():
            self.assertIn(key_level(key), (LEVEL_FREE, LEVEL_WARN, LEVEL_DANGER))

    def test_changes_and_access_level(self):
        cur = {0: {'parm_T2': 1, 'parm_PortName': 'a'}, 1: {'parm_baud': 9600}}
        new = {0: {'parm_T2': 2, 'parm_PortName': 'b'}, 1: {'parm_baud': 1200, 'parm_extra': 1}}
        ch = port_changes(cur, new)
        self.assertEqual(set(ch), {0, 1})
        self.assertEqual(ch[0]['parm_T2'], (1, 2))
        self.assertIs(ch[1]['parm_extra'][0], port_guard._ABSENT)
        self.assertEqual(access_level(ch, {0}), (LEVEL_WARN, ['0.parm_T2']))
        self.assertEqual(access_level(ch, {1})[0], LEVEL_DANGER)
        self.assertEqual(access_level(ch, None)[0], LEVEL_DANGER)          # unknown: every port
        self.assertEqual(access_level(ch, {5}), (LEVEL_FREE, []))
        self.assertEqual(port_changes({'0': {'a': 1}}, {'0': {'a': 1}}), {})


class AccessPortTest(unittest.TestCase):
    def test_unknown_port_is_every_port(self):
        for pid in (None, -1, 'x'):
            self.assertIsNone(access_ports(_core(), pid))

    def test_group_and_multi_ch(self):
        group = SimpleNamespace(members=[2, 3])
        cfgs = {2: {}, 3: {'parm_kiss_multi_ch': True, 'parm_kiss_multi_master': 4},
                4: {}, 5: {'parm_kiss_multi_ch': True, 'parm_kiss_multi_master': 4}, 6: {}}
        cfg = SimpleNamespace(get_port_CFGs=lambda: cfgs)
        with patch('cfg.popt_config.POPT_CFG', cfg):
            self.assertEqual(access_ports(_core(_PM(groups={2: group})), 2), {2, 3, 4, 5})
            self.assertEqual(access_ports(_core(), 6), {6})

    def test_error_is_every_port(self):
        pm = _PM()
        pm.get_port_groups = lambda: 1 / 0
        with self.assertLogs(port_guard.logger, 'WARNING'):
            self.assertIsNone(access_ports(_core(pm), 1))


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'prp_rollback.json')
        self.clock = _Clock()
        self.guard = PortGuard(self.path, clock=self.clock)
        self.cfg = _Cfg({1: {'parm_PortTyp': 'KISSSER', 'parm_baud': 9600, 'parm_T2': 1500, 'parm_kiss_TXD': (1, 2)}})
        self.pm = _PM()
        self.core = _core(self.pm)

    def test_chmod_error_logged(self):
        """ AP-10: a failing chmod is no longer silent (the file itself was created 0600) """
        from prp.prp_admin import port_guard as guard_mod
        with patch.object(guard_mod.os, 'chmod', side_effect=OSError('rights')), \
                patch.object(guard_mod.logger, 'warning') as warn:
            self._change(parm_baud=1200)
        warn.assert_called()
        self.assertIn('0600', warn.call_args[0][0])

    def _change(self, **new):
        """ the remote SET: rollback first, then write """
        old = self.cfg.get_port_CFG_fm_id(1)
        cur = dict(old, **new)
        entry = self.guard.open('MD1ABC-2', 300, port_changes({1: old}, {1: cur}))
        self.cfg.ports[1] = cur
        return entry

    def test_file_mode_content_and_no_values_in_log(self):
        with self.assertLogs(port_guard.logger, 'INFO') as log:
            entry = self._change(parm_baud=38400)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        data = json.load(open(self.path))
        e = data['entries'][entry['id']]
        self.assertEqual((e['call'], e['ports']['1']['parm_baud']), ('MD1ABC', {'old': 9600, 'new': 38400}))
        self.assertNotIn('38400', '\n'.join(log.output))
        self.assertNotIn('9600', '\n'.join(log.output))

    def test_secret_key_never_stored(self):
        with self.assertRaises(GuardError):
            self.guard.open('MD1ABC', 300, {1: {'parm_tnc_password': ('a', 'b')}})
        self.assertFalse(os.path.exists(self.path))

    def test_timeout_range(self):
        for bad in (119, 1801, 'x', None, True):
            with self.assertRaises(GuardError):
                self.guard.open('MD1ABC', bad, {1: {'parm_baud': (1, 2)}})
        self.assertEqual(self.guard.open('MD1ABC', '120', {1: {'parm_baud': (1, 2)}})['timeout'], 120)

    def test_confirm_in_time(self):
        entry = self._change(parm_baud=38400)
        self.assertIn('no open change', self.guard.confirm('MD2XYZ', entry['id']))     # other station
        self.assertIn('no open change', self.guard.confirm('MD1ABC', 'wrong'))
        self.clock.t += 299
        self.assertEqual(self.guard.confirm('MD1ABC-7', entry['id']), '')             # any SSID of the call
        self.assertFalse(os.path.exists(self.path))
        self.clock.t += 1000
        self.assertEqual(self.guard.tick(self.core, self.cfg), [])
        self.assertEqual(self.cfg.ports[1]['parm_baud'], 38400)

    def test_confirm_too_late(self):
        entry = self._change(parm_baud=38400)
        self.clock.t += 301
        self.assertIn('too late', self.guard.confirm('MD1ABC', entry['id']))

    def test_rollback_after_deadline(self):
        entry = self._change(parm_baud=38400, parm_kiss_TXD=(5, 6), parm_new=1)
        self.clock.t += 300
        self.assertEqual(self.guard.tick(self.core, self.cfg), [])           # not yet
        self.clock.t += 1
        with self.assertLogs(port_guard.logger, 'WARNING'):
            self.assertEqual(self.guard.tick(self.core, self.cfg), [entry['id']])
        self.assertEqual(self.cfg.ports[1], {'parm_PortTyp': 'KISSSER', 'parm_baud': 9600, 'parm_T2': 1500,
                                             'parm_kiss_TXD': (1, 2)})          # tuple back, new key gone
        self.assertEqual((self.cfg.saved, self.pm.applied, self.pm.reinit), (1, [1], [1]))
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.core.sec.audits[0][0], ('prp', 'port_rollback'))

    def test_rollback_after_restart(self):
        entry = self._change(parm_baud=38400)
        # PoPT crashes: a new guard reads the file
        self.clock.t += 100
        again = PortGuard(self.path, clock=self.clock)
        self.assertEqual(again.tick(self.core, self.cfg), [])                 # rest of the time runs on
        self.assertEqual(again.pending('MD1ABC')[0]['remaining'], 200)
        self.clock.t += 201
        again2 = PortGuard(self.path, clock=self.clock)                      # restart after the deadline
        with self.assertLogs(port_guard.logger, 'WARNING'):
            self.assertEqual(again2.tick(self.core, self.cfg), [entry['id']])
        self.assertEqual(self.cfg.ports[1]['parm_baud'], 9600)

    def test_confirm_after_restart(self):
        entry = self._change(parm_baud=38400)
        again = PortGuard(self.path, clock=self.clock)
        self.assertEqual(again.confirm('MD1ABC', entry['id']), '')
        self.clock.t += 1000
        self.assertEqual(PortGuard(self.path, clock=self.clock).tick(self.core, self.cfg), [])
        self.assertEqual(self.cfg.ports[1]['parm_baud'], 38400)

    def test_local_change_wins(self):
        self._change(parm_baud=38400)
        self.cfg.ports[1]['parm_baud'] = 19200            # sysop changes the same port locally
        self.clock.t += 301
        with self.assertLogs(port_guard.logger, 'WARNING') as log:
            self.guard.tick(self.core, self.cfg)
        self.assertEqual(self.cfg.ports[1]['parm_baud'], 19200)
        self.assertIn('changed locally', '\n'.join(log.output))
        self.assertEqual(self.pm.reinit, [])
        self.assertFalse(os.path.exists(self.path))

    def test_one_open_change_per_station_and_port(self):
        self._change(parm_baud=38400)
        with self.assertRaises(GuardError):
            self.guard.open('MD1ABC', 300, {2: {'parm_baud': (1, 2)}})       # same station
        with self.assertRaises(GuardError):
            self.guard.open('MD2XYZ', 300, {1: {'parm_T2': (1, 2)}})         # same port
        self.assertTrue(self.guard.open('MD2XYZ', 300, {2: {'parm_T2': (1, 2)}}))

    def test_file_not_writable_refuses(self):
        guard = PortGuard(os.path.join(self.dir, 'missing', 'prp_rollback.json'), clock=self.clock)
        with self.assertLogs(port_guard.logger, 'ERROR'):
            with self.assertRaises(GuardError):
                guard.open('MD1ABC', 300, {1: {'parm_baud': (1, 2)}})
        self.assertEqual(guard.pending('MD1ABC'), [])

    def test_broken_file_kept_and_reported(self):
        with open(self.path, 'w') as f:
            f.write('{broken')
        with self.assertLogs(port_guard.logger, 'ERROR'):
            self.assertEqual(PortGuard(self.path, clock=self.clock).tick(self.core, self.cfg), [])
        self.assertTrue(os.path.exists(self.path + '.bad'))

    def test_failing_rollback_is_tried_again(self):
        entry = self._change(parm_baud=38400)
        self.clock.t += 301
        self.cfg.fail = OSError('disk')
        with self.assertLogs(port_guard.logger, 'ERROR'):
            self.assertEqual(self.guard.tick(self.core, self.cfg), [])
        self.assertTrue(os.path.exists(self.path))
        self.cfg.fail = None
        with self.assertLogs(port_guard.logger, 'WARNING'):
            self.assertEqual(self.guard.tick(self.core, self.cfg), [entry['id']])
        self.assertEqual(self.cfg.ports[1]['parm_baud'], 9600)

    def test_save_failure_in_rollback_is_saved_and_applied_next_tick(self):
        """ SECURITY>PRP-18 MUSS-1: old values already in memory count as rolled back, not as a local change """
        entry = self._change(parm_baud=38400, parm_TXD=5000)
        self.clock.t += 301
        self.cfg.save_fail = OSError('disk')
        with self.assertLogs(port_guard.logger, 'ERROR'):
            self.assertEqual(self.guard.tick(self.core, self.cfg), [])
        self.assertEqual((self.cfg.ports[1]['parm_baud'], self.cfg.saved, self.pm.applied), (9600, 0, []))
        self.assertTrue(os.path.exists(self.path))                         # entry kept
        with self.assertLogs(port_guard.logger, 'WARNING') as log:
            self.assertEqual(self.guard.tick(self.core, self.cfg), [entry['id']])
        self.assertEqual((self.cfg.saved, self.pm.applied, self.pm.reinit), (1, [1], [1]))
        self.assertNotIn('changed locally', '\n'.join(log.output))
        self.assertNotIn('TXD', self.cfg.ports[1])
        self.assertFalse(os.path.exists(self.path))

    def test_error_between_two_ports_rolls_back_both(self):
        self.cfg.ports[2] = {'parm_PortTyp': 'AXIP', 'parm_T2': 1000}
        old = {p: self.cfg.get_port_CFG_fm_id(p) for p in (1, 2)}
        new = {1: dict(old[1], parm_baud=38400), 2: dict(old[2], parm_T2=3000)}
        entry = self.guard.open('MD1ABC', 300, port_changes(old, new))
        self.cfg.ports.update({p: dict(v) for p, v in new.items()})
        self.clock.t += 301
        self.cfg.fail, self.cfg.fail_ports = OSError('x'), {2}               # port 1 set, port 2 throws
        with self.assertLogs(port_guard.logger, 'ERROR'):
            self.assertEqual(self.guard.tick(self.core, self.cfg), [])
        self.cfg.fail = None
        with self.assertLogs(port_guard.logger, 'WARNING'):
            self.assertEqual(self.guard.tick(self.core, self.cfg), [entry['id']])
        self.assertEqual((self.cfg.ports[1]['parm_baud'], self.cfg.ports[2]['parm_T2']), (9600, 1000))
        self.assertEqual(sorted(self.pm.applied), [1, 2])

    def test_failed_rollback_tells_the_gui_once(self):
        msgs = []
        self.core.api = SimpleNamespace(sysmsg_to_gui=msgs.append)
        entry = self._change(parm_baud=38400)
        self.clock.t += 301
        self.cfg.fail = OSError('disk')
        with self.assertLogs(port_guard.logger, 'ERROR'):
            for _ in range(3):
                self.assertEqual(self.guard.tick(self.core, self.cfg), [])
        self.assertEqual(len(msgs), 1)
        self.assertIn('1', msgs[0])
        self.assertNotIn('38400', msgs[0])
        self.cfg.fail = None
        with self.assertLogs(port_guard.logger, 'WARNING'):
            self.assertEqual(self.guard.tick(self.core, self.cfg), [entry['id']])
        self.assertEqual(len(msgs), 2)                                  # then: rolled back

    def test_setter_refusal_is_an_error(self):
        """ NIT-1: set_port_CFG_fm_id -> False keeps the entry """
        entry = self._change(parm_baud=38400)
        self.clock.t += 301
        self.cfg.refuse = {1}
        with self.assertLogs(port_guard.logger, 'ERROR'):
            self.assertEqual(self.guard.tick(self.core, self.cfg), [])
        self.assertEqual(self.guard.pending('MD1ABC')[0]['id'], entry['id'])
        self.cfg.refuse = set()
        with self.assertLogs(port_guard.logger, 'WARNING'):
            self.assertEqual(self.guard.tick(self.core, self.cfg), [entry['id']])

    def test_rollback_file_is_protected_from_file_download(self):
        for name in ('prp_rollback.json', 'prp_rollback.json.bad', 'PRP_ROLLBACK.json'):
            self.assertTrue(is_denied(name), name)


class ServerTest(TmpDataDirMixin, unittest.TestCase):
    """ SET_CONFIG with and without guard, confirm and pending (fail-closed, login) """

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        patcher = patch.object(prpAdminMod_config, 'POPT_CFG', self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.clock = _Clock()
        self.guard = PortGuard(os.path.join(self.dir, 'prp_rollback.json'), clock=self.clock)
        p = patch.object(port_guard, 'GUARD', self.guard)
        p.start()
        self.addCleanup(p.stop)
        for pid in (0, 1):
            port = getNew_port_cfg()
            port.update(parm_PortNr=pid, parm_PortName=f'P{pid}', parm_PortTyp='KISSSER')
            self.cfg.set_port_CFG_fm_id(pid, port)
        self.pm = _PM()
        self.core = _core(self.pm)
        self.deferred = []
        self.conn = SimpleNamespace(port_id=0)
        root = SimpleNamespace(prp_rights=None, port_handler=self.core, connection=self.conn)
        self.handler = SimpleNamespace(prp_root=root, uid='MD1ABC:MD2XYZ', has_admin_access=True,
                                       remote_logged_in=True, remote_key='MD1ABC-1',
                                       schedule_after_tx=lambda name, action: self.deferred.append((name, action)))
        self.mod = AdminConfigModule(self.handler)

    def _req(self, **req):
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def _set(self, key, value, **kw):
        return self._req(op='set', key=key, value=_cfg_encode(value), **kw)

    def test_ops_need_login(self):
        self.assertIn('confirm', SUB_OP_OPS[1][1])
        self.assertTrue(needs_login(1, 'confirm') and needs_login(1, 'pending'))
        self.handler.remote_logged_in = False
        for req in ({'op': 'confirm', 'id': 'x'}, {'op': 'pending'}):
            self.assertEqual(self._req(**req), {'status': 'error', 'reason': 'login required'})

    def test_dangerous_change_without_guard_refused(self):
        before = self.cfg.get_port_CFG_fm_id(0)
        with patch.object(prpAdminMod_config, '_LOCAL_ONLY_FIELDS', {}):       # if a lock is ever lifted
            ret = self._set('port_cfgs.0.parm_dama_master', True)
        self.assertEqual((ret['status'], ret['reason']), ('error', port_guard.GUARD_REQUIRED))
        self.assertEqual(ret['keys'], ['0.parm_dama_master'])
        self.assertEqual(self.cfg.get_port_CFG_fm_id(0), before)
        self.assertEqual(self.pm.applied, [])

    def test_locked_fields_stay_locked_with_guard(self):
        ret = self._set('port_cfgs.0.parm_PortParm', ('/dev/ttyUSB9', 9600), guard={'timeout': 300})
        self.assertEqual(ret['status'], 'error')
        self.assertIn('locally only', ret['reason'])

    def test_unknown_access_port_means_every_port(self):
        self.conn.port_id = -1
        ret = self._set('port_cfgs.1.parm_dama_master', True)
        self.assertEqual(ret['reason'], port_guard.GUARD_REQUIRED)

    def test_other_port_needs_no_guard_and_applies_live(self):
        ret = self._set('port_cfgs.1.parm_dama_master', True)
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'live'))
        self.assertNotIn('guard', ret)
        self.assertEqual(self.pm.applied, [1])
        self.assertEqual([n for n, _a in self.deferred], ['reinit_port_1'])     # restart after the answer
        self.deferred[0][1]()
        self.assertEqual(self.pm.reinit, [1])

    def test_warning_change_without_guard_allowed(self):
        ret = self._set('port_cfgs.0.parm_T2', 1800)
        self.assertEqual(ret['status'], 'ok')
        self.assertEqual(self.cfg.get_port_CFG_fm_id(0)['parm_T2'], 1800)

    def test_guard_confirm_flow(self):
        ret = self._set('port_cfgs.0.parm_dama_master', True, guard={'timeout': 300})
        self.assertEqual(ret['status'], 'ok', ret)
        gid = ret['guard']['id']
        self.assertEqual(ret['guard']['timeout'], 300)
        self.assertTrue(self.cfg.get_port_CFG_fm_id(0)['parm_dama_master'])
        # second change while one is open: busy (also without guard on that port)
        self.assertEqual(self._set('port_cfgs.0.parm_T2', 1900)['reason'], port_guard.GUARD_BUSY)
        pend = self._req(op='pending')
        self.assertEqual((pend['access_ports'], pend['pending'][0]['id']), ([0], gid))
        self.assertEqual(pend['timeout'], {'default': 300, 'min': 120, 'max': 1800})
        # new connection, same station
        self.handler.remote_key = 'MD1ABC-3'
        self.assertEqual(self._req(op='confirm', id=gid), {'status': 'ok', 'confirmed': gid})
        self.clock.t += 1000
        self.guard.tick(self.core, self.cfg)
        self.assertTrue(self.cfg.get_port_CFG_fm_id(0)['parm_dama_master'])

    def test_guard_deadline_rolls_back(self):
        ret = self._set('port_cfgs.0.parm_dama_master', True, guard={'timeout': 120})
        self.clock.t += 121
        with patch('cfg.popt_config.POPT_CFG', self.cfg), self.assertLogs(port_guard.logger, 'WARNING'):
            self.assertEqual(self.guard.tick(self.core), [ret['guard']['id']])
        self.assertFalse(self.cfg.get_port_CFG_fm_id(0)['parm_dama_master'])

    def test_confirm_by_other_station_refused(self):
        gid = self._set('port_cfgs.0.parm_dama_master', True, guard={'timeout': 300})['guard']['id']
        self.handler.remote_key = 'MD3OTH'
        self.assertEqual(self._req(op='confirm', id=gid)['status'], 'error')

    def test_bad_guard_refused(self):
        for guard in ({'timeout': 30}, {'timeout': 'x'}, 'yes', {}):
            ret = self._set('port_cfgs.0.parm_dama_master', True, guard=guard)
            self.assertEqual(ret['status'], 'error', guard)
        self.assertFalse(self.cfg.get_port_CFG_fm_id(0)['parm_dama_master'])

    def test_rollback_not_storable_changes_nothing(self):
        self.guard._path = os.path.join(self.dir, 'missing', 'x.json')
        # (the ERROR line is checked in GuardTest; log_throttled may hold it back here)
        ret = self._set('port_cfgs.0.parm_dama_master', True, guard={'timeout': 300})
        self.assertEqual(ret['status'], 'error')
        self.assertIn('cannot be stored', ret['reason'])
        self.assertFalse(self.cfg.get_port_CFG_fm_id(0)['parm_dama_master'])

    def test_guard_check_error_refuses(self):
        """ B-0318: a throwing stub never leads to 'allowed' """
        with patch.object(port_guard, 'port_changes', side_effect=RuntimeError('boom')), \
                self.assertLogs(prpAdminMod_config.logger, 'ERROR'):
            ret = self._set('port_cfgs.0.parm_T2', 1700)
        self.assertEqual(ret['status'], 'error')
        self.assertNotEqual(self.cfg.get_port_CFG_fm_id(0)['parm_T2'], 1700)

    def test_confirm_error_refuses(self):
        with patch.object(self.guard, 'confirm', side_effect=RuntimeError('boom')), \
                self.assertLogs(prpAdminMod_config.logger, 'ERROR'):
            self.assertEqual(self._req(op='confirm', id='x')['status'], 'error')

    def test_set_holds_the_guard_lock(self):
        """ no tick and no other SET between the check and the stored change """
        seen = []
        orig = self.cfg.save_PORT_CFG_to_file

        def save():
            seen.append(self.guard._lock._is_owned())
            orig()
        with patch.object(self.cfg, 'save_PORT_CFG_to_file', side_effect=save):
            self.assertEqual(self._set('port_cfgs.0.parm_T2', 1700)['status'], 'ok')
        self.assertEqual(seen, [True])

    def test_save_failure_keeps_rollback_and_restores_memory(self):
        """ SECURITY>PRP-18 SOLL-1: written but not saved -> old values back in memory, the rollback stays and
        its tick saves and applies them """
        with patch.object(self.cfg, 'save_PORT_CFG_to_file', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                self.mod._handle_set('port_cfgs.0.parm_dama_master', True, {'timeout': 300})
        self.assertFalse(self.cfg.get_port_CFG_fm_id(0)['parm_dama_master'])
        self.assertEqual(len(self.guard.pending('MD1ABC')), 1)
        self.assertEqual(self.pm.applied, [])
        self.clock.t += 301
        with patch('cfg.popt_config.POPT_CFG', self.cfg), self.assertLogs(port_guard.logger, 'WARNING') as log:
            self.assertEqual(len(self.guard.tick(self.core)), 1)
        self.assertNotIn('changed locally', '\n'.join(log.output))
        self.assertEqual(self.pm.applied, [0])
        self.assertEqual(self.guard.pending('MD1ABC'), [])

    def test_write_failure_before_writing_cancels_the_rollback(self):
        with patch.object(prpAdminMod_config.cfg_apply, 'write_section', side_effect=ValueError('bad')):
            with self.assertRaises(ValueError):
                self.mod._handle_set('port_cfgs.0.parm_dama_master', True, {'timeout': 300})
        self.assertEqual(self.guard.pending('MD1ABC'), [])
        self.assertFalse(self.cfg.get_port_CFG_fm_id(0)['parm_dama_master'])


if __name__ == '__main__':
    unittest.main()
