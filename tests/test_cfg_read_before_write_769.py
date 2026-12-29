"""
SECURITY-769 (KOORDINATION): from the net cfg.set, cfg.patch and cfg.set_many take only an area the same client
read with cfg.get in this core process. The epoch is one for all areas and the versions start at 0 after a
start: version 0 with the epoch read from another area fitted an area the client never saw. Local clients are
unchanged. Calls MD<n>xxx; nothing is written to data/.
"""
import copy
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import cfg_port, net_admin
from core.ui_port.client import NetSession
from test_cfg_set_epoch_prio172 import DIGI, LOCAL_FILE, _VCfg
from test_ui_port_net_admin_r69 import Base

EPOCH = 'c0ffee00aa11'


class ReadBeforeWrite(Base):
    def setUp(self):
        from cfg import log_helpers
        self.addCleanup(log_helpers._THROTTLE.reset)
        super().setUp()
        cfg_port._read_by.clear()
        self.addCleanup(cfg_port._read_by.clear)
        self.cfg = _VCfg({'digi_cfg': DIGI, 'beacon_tasks': {'b': 1}}, epoch=EPOCH)
        p = mock.patch('core.ui_port.cfg_port._cfg', lambda: self.cfg)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(net_admin, '_stored', lambda area: copy.deepcopy(self.cfg.areas.get(area, [0, {}])[1]))
        p.start()
        self.addCleanup(p.stop)
        self.core.ui_tasker_thread = threading.current_thread()

    def area(self, name):
        return self.cfg.areas[name]

    def test_set_of_an_area_never_read(self):
        """ the found way: epoch read from beacon_tasks, digi_cfg never read, version 0 = 0 """
        self.assertEqual(self.adm.query('cfg.get', area='beacon_tasks')['epoch'], EPOCH)
        self.adm.call('cfg.set', area='digi_cfg', value=LOCAL_FILE, base_version=0, epoch=EPOCH)
        self.run_jobs()
        self.assertEqual(self.area('digi_cfg'), [0, DIGI])
        self.assertEqual(self.cfg.saved, 0)

    def test_patch_of_an_area_never_read(self):
        self.adm.query('cfg.get', area='beacon_tasks')
        self.adm.call('cfg.patch', area='digi_cfg', changes={'MD1DIG': {'digi': False}}, base_version=0,
                      epoch=EPOCH)
        self.run_jobs()
        self.assertEqual(self.area('digi_cfg'), [0, DIGI])

    def test_set_many_needs_every_area_read(self):
        self.adm.query('cfg.get', area='beacon_tasks')
        items = [{'area': 'digi_cfg', 'value': LOCAL_FILE, 'base_version': 0},
                 {'area': 'beacon_tasks', 'value': {'b': 2}, 'base_version': 0}]
        self.adm.call('cfg.set_many', items=items, epoch=EPOCH)
        self.run_jobs()
        self.assertEqual((self.area('digi_cfg'), self.area('beacon_tasks')), ([0, DIGI], [0, {'b': 1}]))

    def test_read_by_another_client_does_not_count(self):
        other = NetSession(self.core, 'admin', 'MD3ADM')
        other.query('cfg.get', area='digi_cfg')
        self.adm.call('cfg.set', area='digi_cfg', value=LOCAL_FILE, base_version=0, epoch=EPOCH)
        self.run_jobs()
        self.assertEqual(self.area('digi_cfg'), [0, DIGI])

    def test_read_then_write_goes(self):
        got = self.adm.query('cfg.get', area='digi_cfg')
        new = copy.deepcopy(got['value'])
        new['MD1DIG']['max_buff'] = 12
        self.adm.call('cfg.set', area='digi_cfg', value=new, base_version=got['version'], epoch=got['epoch'])
        self.run_jobs()
        self.assertEqual(self.area('digi_cfg')[0], 1)

    def test_local_needs_no_read(self):
        self.loc.call('cfg.set', area='beacon_tasks', value={'b': 3}, base_version=0)
        self.run_jobs()
        self.assertEqual(self.area('beacon_tasks'), [1, {'b': 3}])
        self.assertEqual(cfg_port._read_by, {})           # a local read or write notes nothing

    def test_refusal_names_the_area(self):
        with self.assertRaises(ValueError) as cm, mock.patch('core.ui_port.commands.current_origin',
                                                             return_value='net'):
            cfg_port._check_read('net9', ['digi_cfg'])
        self.assertEqual(type(cm.exception).__name__, 'StaleVersion')
        self.assertIn('digi_cfg', str(cm.exception))

    def test_ids_of_gone_clients_are_dropped(self):
        cfg_port._read_by.update({f'gone{i}': {'x'} for i in range(cfg_port._READ_MAX)})
        self.adm.query('cfg.get', area='digi_cfg')
        self.assertLessEqual(len(cfg_port._read_by), 2)
        self.assertIn('digi_cfg', cfg_port._read_by[self.adm.client_id])

    def test_drop_forgets_the_reads(self):
        """ KANN 1: a client that leaves takes its reads along """
        from core.ui_port.clients import registry
        self.adm.query('cfg.get', area='digi_cfg')
        self.assertIn(self.adm.client_id, cfg_port._read_by)
        registry(self.core).drop(self.adm.client_id)
        self.assertNotIn(self.adm.client_id, cfg_port._read_by)

    def test_failed_get_notes_nothing(self):
        """ KANN 2: an unknown area and a GUI area are not noted """
        from cfg.cfg_mirror import GUI_AREAS
        for area in ('no_such_area', sorted(GUI_AREAS)[0]):
            with self.subTest(area), self.assertRaises(Exception):
                self.adm.query('cfg.get', area=area)
        self.assertEqual(cfg_port._read_by.get(self.adm.client_id, set()), set())
        low = NetSession(self.core, 'viewer', 'MD4USR')       # role too low: refused before the read
        with self.assertRaises(Exception):
            low.query('cfg.get', area='digi_cfg')
        self.assertNotIn(low.client_id, cfg_port._read_by)


if __name__ == '__main__':
    unittest.main()
