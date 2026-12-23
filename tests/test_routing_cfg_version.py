"""
KOORDINATION>NETROM-91 (config finding 1): a routing config without 'version' (or with an unreadable one) was taken
for the old schema, and the migration emptied node call, alias and every link without a word. Now only a config
that still holds the old schema (routing['netrom']) is migrated; anything else keeps its fields, with a warning.
"""
import unittest

from core.routing.config import CFG_VERSION, getNew_link_cfg, normalize_routing_cfg
from tests.log_assert import assert_no_logs

LOGGER = 'PoPT'


def v2(**changes):
    cfg = dict(enabled=True, node_call='MD1NOD', alias='NODALI',
               links=[dict(getNew_link_cfg(), call='MD2NBR', typ='I', port_id=1, enabled=True)])
    cfg.update(changes)
    return cfg


class TestVersion(unittest.TestCase):
    def assert_kept(self, result):
        self.assertEqual((result['node_call'], result['alias']), ('MD1NOD', 'NODALI'))
        self.assertEqual([(lk['call'], lk['enabled']) for lk in result['links']], [('MD2NBR', True)])
        self.assertEqual(result['version'], CFG_VERSION)
        self.assertNotIn('migrated_from', result)

    def test_missing_version_kept_with_warning(self):
        with self.assertLogs(LOGGER, 'WARNING') as logs:
            self.assert_kept(normalize_routing_cfg(v2()))
        self.assertIn('nothing removed', logs.output[0])

    def test_unreadable_version_kept(self):
        for bad in ('x', None, '', [2]):
            with self.subTest(version=bad), self.assertLogs(LOGGER, 'WARNING'):
                self.assert_kept(normalize_routing_cfg(v2(version=bad)))

    def test_old_version_number_but_new_fields_kept(self):
        with self.assertLogs(LOGGER, 'WARNING'):
            self.assert_kept(normalize_routing_cfg(v2(version=1)))

    def test_current_version_quiet(self):
        with assert_no_logs(self, LOGGER, level='WARNING'):
            self.assert_kept(normalize_routing_cfg(v2(version=CFG_VERSION)))
            self.assert_kept(normalize_routing_cfg(v2(version=str(CFG_VERSION))))

    def test_real_old_schema_still_migrated(self):
        old = dict(netrom=dict(node_call='MD1OLD', alias='OLDALI',
                               neighbors=[dict(call='MD2NBR', port_id=1, via=[])]))
        for cfg in (old, dict(old, version=1)):
            with self.subTest(cfg=sorted(cfg)):
                result = normalize_routing_cfg(cfg)
                self.assertEqual((result['node_call'], result['alias']), ('MD1OLD', 'OLDALI'))
                self.assertEqual([(lk['call'], lk['enabled']) for lk in result['links']], [('MD2NBR', False)])
                self.assertEqual(result.get('migrated_from'), 1)

    def test_old_and_new_fields_new_wins(self):
        mixed = v2(netrom=dict(node_call='MD1OLD', neighbors=[]))
        with self.assertLogs(LOGGER, 'WARNING'):
            self.assert_kept(normalize_routing_cfg(mixed))

    def test_empty_quiet(self):
        with assert_no_logs(self, LOGGER, level='WARNING'):
            self.assertEqual(normalize_routing_cfg({})['links'], [])
            self.assertEqual(normalize_routing_cfg(dict(enabled=False))['node_call'], '')


if __name__ == '__main__':
    unittest.main()
