"""R67 (KOORDINATION, stale copies): the security lines of the system schema built from the security window's
snapshot used the GUI computer's POPT_CFG 'security' - with a remote GUI the wrong rules and whitelist. Now
FacadeSource asks the core's security config (DEV-Security's query security.cfg, read only) without waiting and
uses it; before the answer no config, never the file.

tests/core_cfg_world: the core's config and the GUI computer's file differ; real LocalClient, the real security.cfg
handler, the real collector. Invented values only. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

import core.security.security_ui_window  # noqa: F401  (registers security.cfg)
from core_cfg_world import CoreCfgWorld
from fake_ui_client import FakeUiClient
from gui.schema import sources as src
from core.security.rules import RULE_DEFS
from log_assert import assert_no_logs

SNAP = {'status': {'running': True, 'enabled': True, 'events_1h': 0, 'bans': 0},
        'services': [{'service': 'telnet', 'port_id': 3, 'proto': 'tcp', 'local': ('192.0.2.5', 10093)}]}
CORE_SEC = {'enabled': True, 'whitelist': {'telnet': {'enabled': True, 'entries': ['192.0.2.0/24']}}}
# the file: every rule off (line 'empty'); no config (factory modes): 'half'; the core: whitelist on ('full')
FILE_SEC = {'enabled': True, 'rules': {rule_id: {'mode': 'off'} for rule_id in RULE_DEFS}}


class TestSchemaSecurityCfg(unittest.TestCase):

    def setUp(self):
        self.world = CoreCfgWorld(self, {'security': dict(CORE_SEC)}, gui={'security': dict(FILE_SEC)})
        self.sec_cfg = dict(CORE_SEC)
        admin = SimpleNamespace(get_cfg=lambda: dict(self.sec_cfg))
        self.world.core.get_security = lambda: SimpleNamespace(admin=admin)
        self.ui = FakeUiClient(queries={'schema.state': lambda: {'security_lines': None}})
        self.root_win = SimpleNamespace(get_ui_client=lambda: self.ui, _root_win=self.world.main)

    def lines(self, cfg):
        return src.security_lines(SNAP, cfg)[0]

    def test_counter_check_core_and_file_differ(self):
        """ precondition: the file's config, no config and the core's give three different pictures """
        level = {name: self.lines(cfg)[0]['level'] for name, cfg in (('core', CORE_SEC), ('none', {}),
                                                                      ('file', FILE_SEC))}
        self.assertEqual(level, {'core': 'full', 'none': 'half', 'file': 'empty'})

    def test_snapshot_lines_use_the_cores_security_config(self):
        source = src.facade_source(self.root_win)
        first = source(sec_snap=SNAP)['security']
        self.assertEqual(first, self.lines({}))                     # before the answer: no config, not the file's
        self.assertNotEqual(first, self.lines(FILE_SEC))
        self.assertTrue(self.world.drain(lambda: source._sec_cfg is not None))
        self.assertEqual(source(sec_snap=SNAP)['security'], self.lines(CORE_SEC))

    def test_renewed_after_a_while_not_every_tick(self):
        source = src.facade_source(self.root_win)
        source(sec_snap=SNAP)
        self.assertTrue(self.world.drain(lambda: source._sec_cfg is not None))
        self.sec_cfg = dict(FILE_SEC)                               # the core's config changed
        source(sec_snap=SNAP)
        self.world.drain(lambda: False, budget=0.3)
        self.assertEqual(source(sec_snap=SNAP)['security'], self.lines(CORE_SEC))     # not asked again yet
        with mock.patch.object(src.time, 'monotonic', return_value=src.time.monotonic() + src.SEC_CFG_RENEW_S):
            source(sec_snap=SNAP)
        self.assertTrue(self.world.drain(lambda: source._sec_cfg == FILE_SEC))

    def test_without_a_client_no_config_never_the_file(self):
        source = src.FacadeSource(self.ui, SimpleNamespace())
        with assert_no_logs(self, 'PoPT', level='ERROR'):
            for _ in range(3):
                self.assertEqual(source(sec_snap=SNAP)['security'], self.lines({}))
        self.assertIsNone(source._sec_cfg)

    def test_facade_rows_need_no_config(self):
        """ schema.state with security_lines: no security.cfg asked """
        self.ui.queries['schema.state'] = lambda: {'security_lines': [], 'security_system': None}
        source = src.facade_source(self.root_win)
        source(sec_snap=SNAP)
        self.assertFalse(source._sec_busy)
        self.assertEqual(source._sec_asked, 0.0)


if __name__ == '__main__':
    unittest.main()
