"""
PRP-Admin side of the remote allow list (pilot mh_cfg, berichte/TESTMATRIX_FREIGABELISTE_MH.md).

cfg_schema.check_remote_set and cfg/schema REMOTE_ALLOWLIST_AREAS come from DEV-Config (step 1,
CONFIG>PRP-14). Until they are in the tree, the tests put a stand-in with the agreed signature
check_remote_set(top_key, new_value, current_value, extra_local=None) -> (allowed, refused_paths, errors).
"""
import copy
import json
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import cfg.schema as cfg_schema_areas
from cfg import cfg_schema
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from prp.prp_admin.prp_admin_modules import prpAdminMod_config
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import AdminConfigModule, _cfg_encode


class _AllowListBase(TmpDataDirMixin, unittest.TestCase):
    AREAS = frozenset({'mh_cfg'})

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        for target, name, value in ((prpAdminMod_config, 'POPT_CFG', self.cfg),
                                    (cfg_schema_areas, 'REMOTE_ALLOWLIST_AREAS', self.AREAS)):
            p = mock.patch.object(target, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.check = mock.Mock(side_effect=self._pass_through)
        p = mock.patch.object(cfg_schema, 'check_remote_set', self.check, create=True)
        p.start()
        self.addCleanup(p.stop)
        handler = mock.Mock(prp_root=mock.Mock(prp_rights=None, port_handler=None), uid='A:B',
                            has_admin_access=True, remote_logged_in=True)
        self.mod = AdminConfigModule(handler)

    @staticmethod
    def _pass_through(top_key, new_value, current_value, extra_local=None):
        return new_value, [], []

    def _req(self, req):
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def _set(self, key, value):
        return self._req({'op': 'set', 'key': key, 'value': _cfg_encode(value)})

    def _mh(self):
        return copy.deepcopy(self.cfg.get_CFG_by_key('mh_cfg'))


class TestAllowListArea(_AllowListBase):

    def test_allowed_change_is_stored(self):
        """ A1: a released leaf with a valid value -> stored """
        res = self._set('mh_cfg.parm_distance_alarm', 300)
        self.assertEqual(res.get('status'), 'ok', res)
        self.assertEqual(self._mh()['parm_distance_alarm'], 300)
        top_key, new, current = self.check.call_args[0]
        self.assertEqual(top_key, 'mh_cfg')
        self.assertEqual(new['parm_distance_alarm'], 300)
        self.assertNotEqual(current.get('parm_distance_alarm'), 300)
        self.assertIsNone(self.check.call_args[1].get('extra_local'))

    def test_stores_the_value_the_check_allows(self):
        """ B10 / runtime keys: the normalized section of check_remote_set is stored, not the request """
        def normalize(top_key, new_value, current_value, extra_local=None):
            allowed = copy.deepcopy(new_value)
            allowed['parm_distance_alarm'] = 50
            return allowed, [], []
        self.check.side_effect = normalize
        res = self._set('mh_cfg.parm_distance_alarm', 50.0)
        self.assertEqual(res.get('status'), 'ok', res)
        self.assertIs(type(self._mh()['parm_distance_alarm']), int)

    def test_refused_paths_are_named_without_values(self):
        """ A12/B9/C6: an unreleased leaf refuses the whole SET; the answer names the path, not the value """
        before = self._mh()
        self.check.side_effect = lambda *a, **kw: (a[1], ['mh_cfg.parm_secret_x'], [])
        section = dict(before, parm_distance_alarm=777, parm_secret_x='geheim-wert')
        res = self._set('mh_cfg', section)
        self.assertEqual(res.get('status'), 'error')
        self.assertIn('mh_cfg.parm_secret_x', res['reason'])
        self.assertNotIn('geheim-wert', res['reason'])
        self.assertNotIn('777', res['reason'])
        self.assertEqual(self._mh(), before)

    def test_value_errors_as_english_text(self):
        """ A3/A5: schema value error (text key, params) -> English text, nothing stored """
        before = self._mh()
        self.check.side_effect = lambda *a, **kw: (
            a[1], [], [('mh_cfg.parm_distance_alarm', ('cfg_err_number', ('Distance', 0, 20000)))])
        res = self._set('mh_cfg.parm_distance_alarm', 99999)
        self.assertEqual(res.get('status'), 'error')
        self.assertIn('mh_cfg.parm_distance_alarm', res['reason'])
        self.assertIn('20000', res['reason'])
        self.assertNotIn('99999', res['reason'])
        self.assertEqual(self._mh(), before)

    def test_unknown_error_shape_is_still_refused(self):
        self.check.side_effect = lambda *a, **kw: (a[1], [], ['something odd'])
        res = self._set('mh_cfg.parm_distance_alarm', 1)
        self.assertEqual(res.get('status'), 'error')
        self.assertIn('something odd', res['reason'])

    def test_index_below_a_list_leaf_refused(self):
        """ A11 (CONFIG>PRP-12): a list leaf is one leaf, set as a whole only """
        before = self._mh()
        self.assertIsNotNone(cfg_schema.find('mh_cfg.parm_alarm_ports'))
        res = self._set('mh_cfg.parm_alarm_ports.0', 3)
        self.assertEqual(res.get('status'), 'error')
        self.assertIn('mh_cfg.parm_alarm_ports', res['reason'])
        self.check.assert_not_called()
        self.assertEqual(self._mh(), before)

    def test_whole_list_leaf_goes_to_the_check(self):
        res = self._set('mh_cfg.parm_alarm_ports', [0, 1])
        self.assertEqual(res.get('status'), 'ok', res)
        self.check.assert_called_once()

    def test_fail_closed_without_the_check(self):
        """ an area in the allow list, but no check_remote_set (older cfg): refuse """
        before = self._mh()
        with mock.patch.object(cfg_schema, 'check_remote_set', None):
            res = self._set('mh_cfg.parm_distance_alarm', 300)
        self.assertEqual(res.get('status'), 'error')
        self.assertIn('allow list', res['reason'])
        self.assertEqual(self._mh(), before)

    def test_raising_check_refuses_and_logs(self):
        """ B-0318: an exception in check_remote_set refuses, logs and does not echo the value """
        before = self._mh()
        self.check.side_effect = ValueError('bad value 4711')
        with self.assertLogs(prpAdminMod_config.logger, level='ERROR') as logs:
            res = self._set('mh_cfg.parm_distance_alarm', 4711)
        self.assertEqual(res.get('status'), 'error')
        self.assertIn('check failed', res['reason'])
        self.assertNotIn('4711', res['reason'])
        self.assertNotIn('4711', '\n'.join(logs.output))
        self.assertEqual(self._mh(), before)

    def test_get_unchanged(self):
        """ C8: reading is not touched by the allow list """
        res = self._req({'op': 'get', 'key': 'mh_cfg'})
        self.assertEqual(res.get('status'), 'ok', res)
        self.check.assert_not_called()


class TestAllowListOtherAreas(_AllowListBase):

    def test_area_not_in_the_list_skips_the_check(self):
        """ C2: other areas keep the old rules """
        res = self._set('digi_cfg', self.cfg.get_CFG_by_key('digi_cfg'))
        self.assertEqual(res.get('status'), 'ok', res)
        self.check.assert_not_called()

    def test_local_only_check_still_runs_first(self):
        """ R17b locks stay in front of the allow list (pipe paths, whole section local only) """
        res = self._set('gpio_cfg', {})
        self.assertEqual(res.get('status'), 'error')
        self.check.assert_not_called()


class TestAllowListEmpty(_AllowListBase):
    AREAS = frozenset()

    def test_empty_list_changes_nothing(self):
        """ C3: step 1 ships with an empty list: no area is checked """
        res = self._set('mh_cfg.parm_distance_alarm', 300)
        self.assertEqual(res.get('status'), 'ok', res)
        self.check.assert_not_called()
        self.assertEqual(self._mh()['parm_distance_alarm'], 300)


class TestAllowListPRPExtras(_AllowListBase):
    AREAS = frozenset({'bbs_main'})

    def test_prp_additions_go_to_the_check(self):
        """ skizze §10: the PRP additions are passed as extra_local """
        self.check.side_effect = lambda *a, **kw: (a[1], [], [])
        self._set('bbs_main', self.cfg.get_CFG_by_key('bbs_main'))
        self.assertEqual(self.check.call_args[1].get('extra_local'),
                         frozenset({'conn_script', 'web_bl_dist', 'guest_sp_sysop', 'udb_get_enabled'}))


if __name__ == '__main__':
    unittest.main()
