"""Config bug hunt R42 (finding 1): a routing config without 'version' but with the v2 keys was taken for the
WIP v1 schema and lost node_call, alias and every link without a word. Calls invented (MD<n>xxx)."""
import unittest

from core.routing import config as rc


def _v2(**extra):
    cfg = dict(version=rc.CFG_VERSION, enabled=True, node_call='MD1NOD', alias='NODEA',
               links=[dict(call='MD2NOD', alias='NODEB', typ='N', port_id=1, enabled=True)])
    cfg.update(extra)
    return cfg


class TestVersionMissing(unittest.TestCase):
    def test_v2_without_version_keeps_call_alias_links(self):
        cfg = _v2()
        del cfg['version']
        with self.assertLogs('PoPT', level='WARNING') as log:
            res = rc.normalize_routing_cfg(cfg)
        self.assertEqual((res['node_call'], res['alias']), ('MD1NOD', 'NODEA'))
        self.assertEqual([l['call'] for l in res['links']], ['MD2NOD'])
        self.assertNotIn('migrated_from', res)
        self.assertIn('version', log.output[0])

    def test_v2_with_version_unchanged(self):
        res = rc.normalize_routing_cfg(_v2())
        self.assertEqual([l['call'] for l in res['links']], ['MD2NOD'])

    def test_wip_v1_still_migrated(self):
        old = dict(netrom=dict(node_call='MD1NOD', alias='NODEA',
                               neighbors=[dict(call='MD2NOD', port_id=1)]))
        res = rc.normalize_routing_cfg(old)
        self.assertEqual(res['node_call'], 'MD1NOD')
        self.assertEqual(res.get('migrated_from'), 1)
        self.assertFalse(res['links'][0]['enabled'])

    def test_explicit_old_version_still_migrated(self):
        res = rc.normalize_routing_cfg(dict(version=1, netrom=dict(node_call='MD1NOD')))
        self.assertEqual(res.get('migrated_from'), 1)


if __name__ == '__main__':
    unittest.main()
