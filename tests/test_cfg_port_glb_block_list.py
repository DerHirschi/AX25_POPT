import cli  # noqa: F401
"""
R62b (KOORDINATION>CONFIG-104 SOLL, RECHTE>KOORDINATION-81): cfg.set and cfg.set_many on glb_rights keep the core's
block_list and ignore the one sent; the block list changes only through rights.block_list_set. Inventions only.
"""
import copy
import unittest
from unittest import mock

from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port import cfg_port
from core.ui_port.jobs import JobFailed
from log_assert import assert_no_logs


class TestGlbBlockList(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda *a, **k: None
        p = mock.patch.object(cfg_port, '_cfg', lambda: self.cfg)
        p.start()
        self.addCleanup(p.stop)

    def block(self, calls):
        """ what rights.block_list_set does to the config: the core's own write """
        glb = copy.deepcopy(self.cfg.global_rights)
        glb['block_list'] = list(calls)
        self.cfg.set_global_rights(glb)

    def window(self):
        """ the window's copy of the area: (version, value) """
        return self.cfg.get_area('glb_rights')

    def test_race_keeps_the_new_block(self):
        _v, form = self.window()                            # the window opened before the block
        self.block(['MD2XYZ'])
        version, _now = self.window()                       # its mirror knows the new version, its form not
        form = dict(form, default_level='extended')
        with assert_no_logs(self, 'PoPT', 'INFO'):
            cfg_port._cfg_set(None, 'glb_rights', form, version)
        self.assertEqual(self.cfg.global_rights['block_list'], ['MD2XYZ'])
        self.assertEqual(self.cfg.global_rights['default_level'], 'extended')

    def test_sent_block_list_ignored(self):
        self.block(['MD2XYZ'])
        version, value = self.window()
        for calls in ([], ['MD3ABC'], None):
            with self.subTest(calls=calls):
                value = dict(value, block_list=calls)
                version = self.window()[0]
                cfg_port._cfg_set(None, 'glb_rights', value, version)
                self.assertEqual(self.cfg.global_rights['block_list'], ['MD2XYZ'])
        value = dict(value)
        value.pop('block_list')                             # left out: the core's stays too
        cfg_port._cfg_set(None, 'glb_rights', value, self.window()[0])
        self.assertEqual(self.cfg.global_rights['block_list'], ['MD2XYZ'])

    def test_set_many_and_other_keys(self):
        self.block(['MD2XYZ'])
        version, value = self.window()
        pv, prp = self.cfg.get_area('prp_cfg')
        cfg_port._cfg_set_many(None, [{'area': 'glb_rights', 'value': dict(value, block_list=[],
                                                                             default_level='extended'),
                                       'base_version': version},
                                      {'area': 'prp_cfg', 'value': prp, 'base_version': pv}])
        self.assertEqual(self.cfg.global_rights['block_list'], ['MD2XYZ'])
        self.assertEqual(self.cfg.global_rights['default_level'], 'extended')     # the other keys are set
        with self.assertRaises(JobFailed):                                         # a stale area still is one
            cfg_port._cfg_set(None, 'glb_rights', value, version)

    def test_counter_check_without_the_rule(self):
        """ the same race without CORE_FIELDS frees the call again (what this fixes) """
        _v, form = self.window()
        self.block(['MD2XYZ'])
        with mock.patch.object(cfg_port, 'CORE_FIELDS', {}):
            cfg_port._cfg_set(None, 'glb_rights', form, self.window()[0])
        self.assertEqual(self.cfg.global_rights.get('block_list') or [], [])

    def test_debug_line_without_calls(self):
        self.block(['MD2XYZ'])
        version, value = self.window()
        with self.assertLogs('PoPT', 'DEBUG') as logs:
            cfg_port._cfg_set(None, 'glb_rights', dict(value, block_list=['MD3ABC']), version)
        text = ' '.join(logs.output)
        self.assertIn('glb_rights.block_list', text)
        self.assertNotIn('MD2XYZ', text)
        self.assertNotIn('MD3ABC', text)


if __name__ == '__main__':
    unittest.main()
