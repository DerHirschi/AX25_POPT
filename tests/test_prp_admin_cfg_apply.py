import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 17 P2: a remote SET_CONFIG reaches the running program (apply hook) or answers honestly that
it needs a restart; list paths, int keys, state/runtime keys and the autosave write-back.
"""
import copy
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from prp.prp_admin import cfg_apply
from prp.prp_admin.prp_admin_modules import prpAdminMod_config
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import AdminConfigModule, _cfg_encode


class _Rec:
    """ service stand-in: records method calls """
    def __init__(self, **methods):
        self.calls = []
        for name, ret in methods.items():
            setattr(self, name, self._rec(name, ret))

    def _rec(self, name, ret):
        def fnc(*args):
            self.calls.append((name, args))
            if isinstance(ret, Exception):
                raise ret
            return ret(*args) if callable(ret) else ret
        return fnc


class _MH:
    """ like MHList: alarm values checked and kept in its own attributes """
    def __init__(self):
        self.alarm = None

    def set_alarm_cfg(self, cfg):
        if int(cfg.get('parm_distance_alarm', 0)) < 0:
            return False
        self.alarm = dict(cfg)
        return True


class PRPAdminCfgApplyTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        patcher = patch.object(prpAdminMod_config, 'POPT_CFG', self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.aprs_done = threading.Event()
        self.mcast = _Rec(reinit_mcast_cfgs=None)
        self.routing = _Rec(reload_config=None)
        self.gpio = _Rec(reinit_gpio=None)
        self.bbs = _Rec(set_pms_cfg=None)
        self.mh = _MH()
        self.sec_admin = _Rec(set_cfg=[])
        self.aprs = _Rec(reinit=lambda: self.aprs_done.set())
        self.core = _Rec(reinit_beacon_task=None)
        self.core.get_mcast_server = lambda: self.mcast
        self.core.get_routing_engine = lambda: self.routing
        self.core.get_GPIO = lambda: self.gpio
        self.core.get_bbs = lambda: self.bbs
        self.core.get_MH = self.mh                     # a property in PoPT core
        self.core.get_security = lambda: SimpleNamespace(admin=self.sec_admin)
        self.core.get_aprs_ais = lambda: self.aprs
        self.core.get_loConverse = lambda: None        # not running here
        root = SimpleNamespace(prp_rights=None, port_handler=self.core)
        handler = SimpleNamespace(prp_root=root, uid='TEST1:TEST2', has_admin_access=True,
                                  remote_logged_in=True)
        self.mod = AdminConfigModule(handler)

    def _req(self, **req):
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def _set(self, key, value):
        return self._req(op='set', key=key, value=_cfg_encode(value))

    # -- live and hooks -------------------------------------------------------
    def test_live_section(self):
        ret = self._set('digi_cfg', {'MD1XXX': {'digi_enabled': True}})
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'live'))

    def test_mcast_hook_runs_so_autosave_keeps_the_change(self):
        ret = self._set('mcast_cfg.mcast_default_ch', 3)
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'live'))
        self.assertEqual(self.mcast.calls, [('reinit_mcast_cfgs', ())])
        self.assertEqual(self.cfg.get_MCast_CFG()['mcast_default_ch'], 3)

    def test_gpio_and_routing_local_only(self):
        ret = self._set('routing', self.cfg.get_routing_cfg())         # L17: local only
        self.assertEqual(ret['status'], 'error')
        self.assertEqual(self.routing.calls, [])
        ret = self._set('gpio_cfg', self.cfg.get_gpio_cfg())           # SECURITY-58 L3: local only
        self.assertEqual(ret['status'], 'error')
        self.assertIn('not writable remotely', ret['reason'])
        self.assertEqual(self.gpio.calls, [])

    def test_bbs_hook_and_note(self):
        ret = self._set('bbs_main', self.cfg.get_BBS_cfg())
        self.assertEqual(ret['apply'], 'live')
        self.assertIn('forward', ret['note'])
        self.assertEqual(self.bbs.calls, [('set_pms_cfg', ())])

    def test_aprs_reinit_runs_in_own_thread(self):
        ret = self._set('aprs_digi', self.cfg.get_CFG_aprs_digi())
        self.assertEqual(ret['apply'], 'live')
        self.assertTrue(self.aprs_done.wait(5))

    def test_service_not_running_answers_restart(self):
        ret = self._set('converse', self.cfg.get_converse_cfg())
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'restart'))
        self.assertIn('not running', ret['note'])

    def test_failing_hook_answers_restart(self):
        self.bbs.set_pms_cfg = _Rec(x=OSError('bbs busy')).x
        ret = self._set('bbs_main', self.cfg.get_BBS_cfg())
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'restart'))
        self.assertIn('failed', ret['note'])

    def test_ports_answer_restart_without_a_port_manager(self):
        ret = self._set('port_cfgs.0.parm_T2', 1700)
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'restart'))

    # -- mh_cfg: checked by the MH list, runtime sub keys stay local ------------
    def test_mh_alarm_goes_to_the_mh_list(self):
        self.cfg.get_CFG_MH()['dx_alarm_hist'] = ['LOCAL']
        new = dict(self.cfg.get_CFG_MH(), parm_distance_alarm=120, dx_alarm_hist=['REMOTE'])
        ret = self._set('mh_cfg', new)
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'live'))
        self.assertEqual(self.mh.alarm['parm_distance_alarm'], 120)
        self.assertEqual(self.cfg.get_CFG_MH()['dx_alarm_hist'], ['LOCAL'])

    def test_whole_section_set_keeps_every_runtime_subkey(self):
        """ KOORDINATION R83: cfg_apply takes the runtime sub keys from cfg/schema RUNTIME_SUBKEYS (one table with
            the config import); a PRP SET of a whole section keeps each of them local, whatever the request sends.
            Counter-check: a normal key of the same request (mh_cfg.parm_distance_alarm) is stored """
        from cfg.schema import RUNTIME_SUBKEYS
        self.assertIs(cfg_apply.RUNTIME_SUBKEYS, RUNTIME_SUBKEYS)
        for top, subs in sorted(RUNTIME_SUBKEYS.items()):
            local = {sub: ['LOCAL', sub] for sub in subs}
            remote = {sub: ['REMOTE', sub] for sub in subs}
            self.assertEqual(cfg_apply.keep_runtime_subkeys(top, dict(remote, other=1), dict(local, other=0)),
                             dict(local, other=1), top)
            self.assertEqual(cfg_apply.keep_runtime_subkeys(top, dict(remote), {}), {}, top)  # none locally: none
            section = self.cfg.get_CFG_by_key(top)
            self.assertIsInstance(section, dict, top)
            section.update(local)
            ret = self._set(top, dict(copy.deepcopy(section), **remote))
            stored = self.cfg.get_CFG_by_key(top)
            for sub in subs:
                self.assertEqual(stored.get(sub), ['LOCAL', sub], (top, sub, ret.get('status')))
        self.assertIn('aprs_msgwin_layout', RUNTIME_SUBKEYS['aprs_ais'])        # those the old copy lacked
        self.assertIn('alarm_v2', RUNTIME_SUBKEYS['mh_cfg'])
        self.assertIn('hidden', RUNTIME_SUBKEYS['route_audit_cfg'])
        mh = copy.deepcopy(self.cfg.get_CFG_MH())
        mh.update(parm_distance_alarm=150, alarm_v2=['REMOTE'], last_alive=['REMOTE'])
        self.cfg.get_CFG_MH().update(alarm_v2=['LOCAL'], last_alive=['LOCAL'])
        ret = self._set('mh_cfg', mh)
        self.assertEqual(ret['status'], 'ok')
        self.assertEqual(self.mh.alarm['parm_distance_alarm'], 150)
        self.assertEqual((self.cfg.get_CFG_MH()['alarm_v2'], self.cfg.get_CFG_MH()['last_alive']),
                         (['LOCAL'], ['LOCAL']))

    def test_invalid_mh_alarm_changes_nothing(self):
        before = dict(self.cfg.get_CFG_MH())
        ret = self._set('mh_cfg.parm_distance_alarm', -5)
        self.assertEqual(ret['status'], 'error')
        self.assertEqual(self.cfg.get_CFG_MH(), before)

    # -- security: local only (SECURITY>PRP-2/-3) ----------------------------------
    def test_security_not_writable_remotely(self):
        before = self.cfg.get_security_cfg()
        for key, value in (('security', dict(before)), ('security.enabled', False)):
            ret = self._set(key, value)
            self.assertEqual(ret['status'], 'error', key)
        self.assertEqual(self.cfg.get_security_cfg(), before)
        self.assertEqual(self.sec_admin.calls, [])

    # -- list sections ---------------------------------------------------------
    def test_list_path_keeps_the_other_fields(self):
        self.cfg.set_Beacon_tasks([{'is_enabled': False, 'text': 'hallo', 'port_id': 0}])
        ret = self._set('beacon_tasks.0.is_enabled', True)
        self.assertEqual(ret['apply'], 'live')
        self.assertEqual(self.cfg.get_Beacon_tasks(), [{'is_enabled': True, 'text': 'hallo', 'port_id': 0}])
        self.assertEqual(self.core.calls, [('reinit_beacon_task', ())])

    def test_list_index_out_of_range_is_an_error(self):
        self.cfg.set_Beacon_tasks([{'is_enabled': False}])
        ret = self._set('beacon_tasks.5.is_enabled', True)
        self.assertEqual(ret['status'], 'error')
        self.assertEqual(self.cfg.get_Beacon_tasks(), [{'is_enabled': False}])

    def test_beacons_are_not_resettable(self):
        self.cfg.set_Beacon_tasks([{'is_enabled': True}])
        ret = self._req(op='reset', key='beacon_tasks')
        self.assertEqual(ret['status'], 'error')
        self.assertEqual(self.cfg.get_Beacon_tasks(), [{'is_enabled': True}])

    # -- int keys of whole sections ---------------------------------------------
    def test_whole_port_section_keeps_int_ids_and_saves(self):
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_PortName='P0')
        self.cfg.set_port_CFG_fm_id(0, port)
        ports = self.cfg.get_port_CFGs()
        ret = self._set('port_cfgs', {str(k): v for k, v in ports.items()})
        self.assertEqual(ret['status'], 'ok', ret)
        self.assertTrue(all(isinstance(k, int) for k in self.cfg.get_port_CFGs()))

    def test_restore_int_keys(self):
        current = {0: {'a': 1}, 'name': {'x': 1}}
        self.assertEqual(cfg_apply.restore_int_keys({'0': {'a': 2}, '7': {}, 'name': {'5': 1}}, current),
                         {0: {'a': 2}, 7: {}, 'name': {'5': 1}})

    def test_set_path_does_not_change_the_live_object(self):
        live = {'a': [{'b': 1}], 't': (1, 2)}
        new = cfg_apply.set_path(live, ['a', '0', 'b'], 2)
        new = cfg_apply.set_path(new, ['t', '1'], 9)
        self.assertEqual(live, {'a': [{'b': 1}], 't': (1, 2)})
        self.assertEqual(new, {'a': [{'b': 2}], 't': (1, 9)})
        with self.assertRaises(KeyError):
            cfg_apply.set_path(live, ['a', '0', 'b', 'c'], 1)

    # -- refused keys -------------------------------------------------------------
    def test_state_and_runtime_keys_are_refused(self):
        for key, value in (('first_setup', False), ('cfg_schema', 0), ('cli_rights', 0),
                           ('conn_history', []), ('netplan.x', 1), ('bbs_fwd_statistics', {})):
            before = self.cfg.get_CFG_by_key(key.split('.')[0])
            ret = self._set(key, value)
            self.assertEqual(ret['status'], 'error', key)
            self.assertEqual(self.cfg.get_CFG_by_key(key.split('.')[0]), before, key)

    def test_every_runtime_section_is_refused(self):
        """ KOORDINATION R83: PRP SET_CONFIG refuses each section of the shared table cfg/schema RUNTIME_SECTIONS
            (txlock_cfg, cfg_steps_done, popt_ver among them), the whole section and a path in it; nothing is
            stored. Counter-check: a normal section of the same request goes through """
        from cfg.schema import RUNTIME_SECTIONS
        self.assertIs(cfg_apply.RUNTIME_KEYS, RUNTIME_SECTIONS)
        self.assertTrue({'txlock_cfg', 'cfg_steps_done', 'popt_ver'} <= RUNTIME_SECTIONS)
        for key in sorted(RUNTIME_SECTIONS):
            self.assertTrue(cfg_apply.refused_reason(key), key)
            for path, value in ((key, {}), (key + '.rules', [])):
                before = self.cfg.get_CFG_by_key(key)
                ret = self._set(path, value)
                self.assertEqual(ret['status'], 'error', path)
                self.assertEqual(self.cfg.get_CFG_by_key(key), before, path)
        rules = [{'ports': [1, 2], 'on': True}]
        ret = self._set('txlock_cfg', {'rules': rules})
        self.assertEqual(ret['status'], 'error')
        self.assertIn('runtime data', json.dumps(ret))
        self.assertNotEqual(self.cfg.get_CFG_by_key('txlock_cfg'), {'rules': rules})
        self.assertIsNone(cfg_apply.refused_reason('digi_cfg'))
        ret = self._set('digi_cfg', {'MD1XXX': {'digi_enabled': True}})
        self.assertEqual((ret['status'], ret['apply']), ('ok', 'live'))

    def test_wrong_section_type_is_refused(self):
        ret = self._set('beacon_tasks', {'x': 1})
        self.assertEqual(ret['status'], 'error')


if __name__ == '__main__':
    unittest.main()
