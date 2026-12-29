""" PRIO 172 (KOORDINATION>CORE-193, SECURITY>KOORDINATION-738 MUSS 2): a version from another process never fits.
The area versions count from 0 in every process: a remote GUI that saved what its own computer's file holds, with
version 0 on both sides, replaced the core's area. cfg.get gives the epoch of the core's versions; cfg.set and
cfg.set_many from the net need it, missing or another one is StaleVersion (nothing written); a local client may
leave it out; cfg.patch checks it when given. An area read from the core is always taken (no new lock).
Calls MD<n>xxx, addresses RFC 5737; nothing is written to data/.
"""
import copy
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import cfg_port, net_admin
from test_cfg_patch_web_core158 import _Cfg
from test_ui_port_net_admin_r69 import Base

DIGI = {'MD1DIG': {'digi': True, 'max_buff': 10}}
LOCAL_FILE = {'MD1DIG': {'digi': False, 'max_buff': 99}}    # what the GUI computer's own file holds


class _VCfg(_Cfg):
    def __init__(self, areas, epoch='c0ffee00aa11'):
        super().__init__(areas)
        for item in self.areas.values():
            item[0] = 0                         # just started: version 0, as the remote GUI's own process
        self.versions = SimpleNamespace(epoch=epoch)
        self._cfg_lock = threading.RLock()      # cfg.set_many without set_areas holds it (cfg_port)


class TestEpoch(Base):
    def setUp(self):
        from cfg import log_helpers
        self.addCleanup(log_helpers._THROTTLE.reset)
        super().setUp()
        cfg_port._read_by.clear()
        self.addCleanup(cfg_port._read_by.clear)
        self.cfg = _VCfg({'digi_cfg': DIGI, 'beacon_tasks': {'b': 1}})
        p = mock.patch('core.ui_port.cfg_port._cfg', lambda: self.cfg)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(net_admin, '_stored', lambda area: copy.deepcopy(self.cfg.areas.get(area, [0, {}])[1]))
        p.start()
        self.addCleanup(p.stop)
        self.core.ui_tasker_thread = threading.current_thread()

    def area(self, name):
        return self.cfg.areas[name]

    def test_get_gives_the_epoch(self):
        got = self.adm.query('cfg.get', area='digi_cfg')
        self.assertEqual((got['version'], got['epoch']), (0, 'c0ffee00aa11'))
        self.assertEqual(self.loc.query('cfg.get', area='digi_cfg')['epoch'], 'c0ffee00aa11')

    def test_net_set_without_epoch_writes_nothing(self):
        """ the found way: version 0 = 0, the GUI computer's values - refused now """
        self.adm.call('cfg.set', area='digi_cfg', value=LOCAL_FILE, base_version=0)
        self.run_jobs()
        self.assertEqual(self.area('digi_cfg'), [0, DIGI])
        self.assertEqual(self.cfg.saved, 0)

    def test_net_set_other_epoch_writes_nothing(self):
        self.adm.call('cfg.set', area='digi_cfg', value=LOCAL_FILE, base_version=0, epoch='0123456789ab')
        self.run_jobs()
        self.assertEqual(self.area('digi_cfg'), [0, DIGI])

    def test_net_set_with_the_core_epoch_goes(self):
        """ counter-check: read from the core, sent back with its version and epoch - always taken """
        got = self.adm.query('cfg.get', area='digi_cfg')
        new = copy.deepcopy(got['value'])
        new['MD1DIG']['max_buff'] = 12
        self.adm.call('cfg.set', area='digi_cfg', value=new, base_version=got['version'], epoch=got['epoch'])
        self.run_jobs()
        self.assertEqual(self.area('digi_cfg'), [1, {'MD1DIG': {'digi': True, 'max_buff': 12}}])

    def test_refusal_text_says_read_again(self):
        with self.assertRaises(ValueError) as cm, mock.patch('core.ui_port.commands.current_origin',
                                                             return_value='net'):
            cfg_port._check_epoch(self.cfg, None)
        self.assertTrue(str(cm.exception).startswith('the config was not read from this station'))
        self.assertEqual(type(cm.exception).__name__, 'StaleVersion')   # the GUI reads again on this name

    def test_set_many_from_the_net(self):
        items = [{'area': 'digi_cfg', 'value': LOCAL_FILE, 'base_version': 0},
                 {'area': 'beacon_tasks', 'value': {'b': 2}, 'base_version': 0}]
        self.adm.call('cfg.set_many', items=items)
        self.run_jobs()
        self.assertEqual((self.area('digi_cfg'), self.area('beacon_tasks')), ([0, DIGI], [0, {'b': 1}]))
        for area in ('digi_cfg', 'beacon_tasks'):
            self.adm.query('cfg.get', area=area)       # SECURITY-769: read before write
        self.adm.call('cfg.set_many', items=items, epoch='c0ffee00aa11')
        self.run_jobs()
        self.assertEqual(self.area('beacon_tasks'), [1, {'b': 2}])

    def test_local_may_leave_it_out(self):
        self.loc.call('cfg.set', area='beacon_tasks', value={'b': 3}, base_version=0)
        self.run_jobs()
        self.assertEqual(self.area('beacon_tasks'), [1, {'b': 3}])

    def test_local_wrong_epoch_refused(self):
        self.loc.call('cfg.set', area='beacon_tasks', value={'b': 3}, base_version=0, epoch='0123456789ab')
        self.run_jobs()
        self.assertEqual(self.area('beacon_tasks'), [0, {'b': 1}])

    def test_patch_needs_it_from_the_net(self):
        self.adm.call('cfg.patch', area='beacon_tasks', changes={'b': 4}, base_version=0, epoch='0123456789ab')
        self.run_jobs()
        self.assertEqual(self.area('beacon_tasks'), [0, {'b': 1}])
        self.adm.call('cfg.patch', area='beacon_tasks', changes={'b': 4}, base_version=0)     # missing: the same
        self.run_jobs()
        self.assertEqual(self.area('beacon_tasks'), [0, {'b': 1}])
        self.adm.query('cfg.get', area='beacon_tasks')     # SECURITY-769: read before write
        self.adm.call('cfg.patch', area='beacon_tasks', changes={'b': 4}, base_version=0, epoch='c0ffee00aa11')
        self.run_jobs()
        self.assertEqual(self.area('beacon_tasks'), [1, {'b': 4}])
        self.loc.call('cfg.patch', area='beacon_tasks', changes={'b': 5}, base_version=1)     # local: may lack it
        self.run_jobs()
        self.assertEqual(self.area('beacon_tasks'), [2, {'b': 5}])

    def test_patch_from_the_net_with_epoch_and_audit(self):
        """ KOORDINATION>CORE-195: the remote writer - cfg.patch(area, {path: value}, version, epoch); the audit
        line names the area and the paths, never a value; '***' is no value """
        lines = []
        sec = SimpleNamespace(audit=lambda *a, **k: lines.append((a, k)))
        got = self.adm.query('cfg.get', area='digi_cfg')
        with mock.patch('core.security.get_security', lambda: sec):
            self.adm.call('cfg.patch', area='digi_cfg', changes={'MD1DIG.max_buff': 77, 'MD1DIG.pw': '***'},
                          base_version=got['version'], epoch=got['epoch'])
            self.run_jobs()
            self.assertEqual(self.area('digi_cfg'), [0, DIGI])              # the mark: nothing written
            self.adm.call('cfg.patch', area='digi_cfg', changes={'MD1DIG.max_buff': 77},
                          base_version=got['version'], epoch=got['epoch'])
            self.run_jobs()
        self.assertEqual(self.area('digi_cfg')[1]['MD1DIG']['max_buff'], 77)
        lines = [line for line in lines if line[0][:2] == ('cfg', 'area_set')]     # the facade has its own
        self.assertEqual(len(lines), 1)
        args, kw = lines[0]
        self.assertEqual((args, kw['area'], kw['keys'], kw['paths']), (('cfg', 'area_set'), 'digi_cfg',
                                                                       ['MD1DIG'], ['MD1DIG.max_buff']))
        self.assertNotIn('77', repr(lines))

    def test_audit_path_without_addresses(self):
        """ SECURITY>CORE-148: a path part that is an address or a host name is '***' in the audit """
        for path, shown in (('blk.2001:db8::7.why', 'blk.***.why'), ('srv.localhost', 'srv.***'),
                            ('gui.host', 'gui.host'),
                            ('MD1DIG.max_buff', 'MD1DIG.max_buff'), ('l.1.x', 'l.1.x')):
            with self.subTest(path=path):
                self.assertEqual(cfg_port._audit_path(path), shown)
        # a dotted address key is no part of a path: refused before anything is written or audited
        self.cfg.areas['beacon_tasks'][1]['203.0.113.5'] = 1
        with self.assertRaises(cfg_port.PatchError):
            cfg_port.apply_patch(self.cfg.areas['beacon_tasks'][1], {'203.0.113.5': 2})

    def test_config_without_versions_not_checked(self):
        cfg = SimpleNamespace()
        with mock.patch('core.ui_port.commands.current_origin', return_value='net'):
            self.assertIsNone(cfg_port._check_epoch(cfg, None))

    def test_real_config_has_an_epoch(self):
        from cfg.popt_config import POPT_CFG
        self.assertRegex(cfg_port._epoch_now(POPT_CFG), r'^[0-9a-f]{12}$')


if __name__ == '__main__':
    unittest.main()
