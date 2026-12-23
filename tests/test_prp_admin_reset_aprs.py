"""
Gap audit R42 B12 (KOORDINATION>PRP-37): PRP admin RESET aprs_node_tab must empty the running APRS node and
IGate tables. Since autosave V2 they live in the APRS runtime store (aprs_runtime), not in POPT_CFG._config:
the old reset wrote the config default (None) there and the running table stayed.
"""
import json
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25aprs import aprs_runtime
from cfg.popt_config import Main_CFG
from prp.prp_admin.prp_admin_modules import prpAdminMod_config
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import AdminConfigModule


class TestResetAprsNodeTab(unittest.TestCase):

    def setUp(self):
        self.cfg = Main_CFG()
        self.save = mock.Mock()
        for target, name, value in ((prpAdminMod_config, 'POPT_CFG', self.cfg),
                                    (self.cfg, 'save_MAIN_CFG_to_file', self.save)):
            p = mock.patch.object(target, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        handler = mock.Mock(prp_root=mock.Mock(prp_rights=None, port_handler=None), uid='A:B',
                            has_admin_access=True, remote_logged_in=True)
        self.mod = AdminConfigModule(handler)

    def _reset(self, key):
        return json.loads(self.mod._handle_reset({'key': key}).decode('utf-8'))

    def test_aprs_node_tab_resets_runtime_tables(self):
        with mock.patch.object(aprs_runtime, 'reset_node_tabs', return_value=7) as reset:
            res = self._reset('aprs_node_tab')
        reset.assert_called_once_with()
        self.assertEqual(res, {'status': 'ok', 'reset': 'aprs_node_tab', 'dropped': 7})
        self.assertNotIn('aprs_node_tab', self.cfg._config)      # no stale key in the main config
        self.save.assert_not_called()                           # the runtime store saves itself

    def test_reset_failure_is_error_not_ok(self):
        """ fail closed (B-0318): an error is reported, never 'ok' """
        with mock.patch.object(aprs_runtime, 'reset_node_tabs', side_effect=OSError('disk')):
            with self.assertLogs(level='WARNING'):
                res = self._reset('aprs_node_tab')
        self.assertEqual(res['status'], 'error')

    def test_config_keys_still_reset_in_config(self):
        self.cfg._config['conn_history'] = [{'x': 1}]
        with mock.patch.object(aprs_runtime, 'reset_node_tabs') as reset:
            res = self._reset('conn_history')
        reset.assert_not_called()
        self.assertEqual(res, {'status': 'ok', 'reset': 'conn_history'})
        self.assertEqual(self.cfg._config['conn_history'], [])
        self.save.assert_called_once_with()

    def test_unknown_key_refused(self):
        self.assertEqual(self._reset('beacon_tasks')['status'], 'error')


if __name__ == '__main__':
    unittest.main()
