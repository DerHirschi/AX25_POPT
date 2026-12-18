"""Phase 6: validation of routing config drafts and RoutingAdmin.apply_config()."""
import copy
import unittest
from unittest.mock import MagicMock

from core.routing.admin import RoutingAdmin, AdminValidationError
from core.routing.config import normalize_routing_cfg, getNew_routing_cfg, getNew_link_cfg
from core.routing.config_check import validate, has_errors, diff_configs, ERROR, WARNING


def keys(problems, level=None):
    return {p.key for p in problems if level is None or p.level == level}


def draft(**changes):
    cfg = normalize_routing_cfg(getNew_routing_cfg())
    cfg.update(enabled=True, node_call='MD1TES', alias='TESTN')
    cfg['links'] = [dict(getNew_link_cfg(), call='TEST01', typ='I', port_id=2),
                    dict(getNew_link_cfg(), call='CB0SAW', typ='I', port_id=2, no_export_via=['TEST01'])]
    cfg.update(changes)
    return cfg


class ValidateTest(unittest.TestCase):
    def test_valid_draft(self):
        problems = validate(draft(), ports={2}, node_stations=['MD1TES'])
        self.assertEqual(problems, [])

    def test_node(self):
        self.assertIn('rt_val_no_node_call', keys(validate(draft(node_call=''))))
        self.assertIn('rt_val_node_not_node_station', keys(validate(draft(), node_stations=['OTHER'])))
        self.assertIn('rt_val_alias', keys(validate(draft(alias='TOO LONG!'))))

    def test_links(self):
        cfg = draft()
        cfg['links'].append(dict(getNew_link_cfg(), call='TEST01', typ='X', port_id=2, digis=['A1', 'B2', 'C3'],
                                 axip_ip='192.168.1.169', axip_port=0, no_export_via=['TEST09']))
        found = keys(validate(cfg, ports={2}))
        for key in ('rt_val_link_type', 'rt_val_link_duplicate', 'rt_val_digis', 'rt_val_axip_half',
                    'rt_val_export_unknown'):
            self.assertIn(key, found)
        self.assertIn('rt_val_port_missing', keys(validate(draft(), ports={0})))
        self.assertIn('rt_val_link_call', keys(validate(draft(links=[dict(getNew_link_cfg(), call='TOOLONGCALL')]))))

    def test_export_filter_is_only_a_warning(self):
        cfg = draft()
        cfg['links'][1]['no_export_via'] = ['TEST09']
        problems = validate(cfg)
        self.assertEqual(keys(problems), {'rt_val_export_unknown'})
        self.assertFalse(has_errors(problems))

    def test_params(self):
        cfg = draft()
        cfg['params']['autoipr'] = 7
        cfg['params']['min_quality'] = 'x'
        problems = [p for p in validate(cfg) if p.key == 'rt_val_param_range']
        self.assertEqual(len(problems), 2)
        self.assertIn('0..3', problems[0].text(lambda k: '{name}: {low}..{high}') + problems[1].text(
            lambda k: '{name}: {low}..{high}'))

    def test_ip(self):
        cfg = draft()
        cfg['ip'] = dict(my_ip='10.91.4.1', my_bits=24,
                         routes=[dict(dest='10.91.4.1', bits=24, iface='NETROM'),
                                 dict(dest='10.91.0.0', bits=16, iface='NETROM', gateway='10.91.x.1')],
                         arp=[dict(ip='10.91.1.1', iface='NETROM', call='TEST01', mode=5)],
                         kernel=dict(enabled=True, dev='popt0', ip='10.91.4.1', bits=32),
                         limits=dict(arp_per_min=0), no_ip_links=['NOLINK'], ports={7: dict(ip=False)})
        found = keys(validate(cfg, ports={2}, platform='linux'))
        for key in ('rt_val_route_unmasked', 'rt_val_ip_invalid', 'rt_val_arp_mode', 'rt_val_kernel_same_ip',
                    'rt_val_param_range', 'rt_val_export_unknown', 'rt_val_port_missing'):
            self.assertIn(key, found)

    def test_ip_routes_without_own_ip_and_windows_kernel(self):
        cfg = draft()
        cfg['ip'] = dict(my_ip='', routes=[dict(dest='10.91.0.0', bits=16, iface='NETROM')],
                         kernel=dict(enabled=True, ip=''))
        problems = validate(cfg, platform='win32')
        self.assertEqual(keys(problems, WARNING), {'rt_val_ip_no_own_ip', 'rt_val_kernel_os', 'rt_val_kernel_no_ip'})
        self.assertEqual(keys(problems, ERROR), set())

    def test_diff(self):
        old = draft()
        new = copy.deepcopy(old)
        new['links'][0]['enabled'] = False
        new['links'].append(dict(getNew_link_cfg(), call='TEST03', port_id=2))
        new['params']['autoipr'] = 2
        self.assertEqual(diff_configs(old, new),
                         ['links[TEST01/2].enabled', 'links[TEST03/2]', 'params.autoipr'])


class FakeCfg:
    def __init__(self, routing):
        self.routing = normalize_routing_cfg(routing)
        self.saved = 0

    def get_routing_cfg(self):
        return copy.deepcopy(self.routing)

    def set_routing_cfg(self, routing):
        self.routing = normalize_routing_cfg(routing)

    def save_MAIN_CFG_to_file(self):
        self.saved += 1


class ApplyConfigTest(unittest.TestCase):
    def setUp(self):
        self.eng = MagicMock()
        self.eng.popt = None
        self.cfg = FakeCfg(draft())
        self.admin = RoutingAdmin(self.eng)
        self.admin._cfg = lambda: self.cfg

    def test_apply_saves_once_and_reloads(self):
        new = self.cfg.get_routing_cfg()
        new['params']['autoipr'] = 2
        result = self.admin.apply_config(new, base=self.cfg.get_routing_cfg())
        self.assertEqual(self.cfg.saved, 1)
        self.eng.reload_config.assert_called_once()
        self.assertEqual(self.cfg.routing['params']['autoipr'], 2)
        self.assertEqual(result['overwritten'], [])

    def test_changes_elsewhere_survive(self):
        base = self.cfg.get_routing_cfg()
        self.admin.link_set('TEST01', 2, enabled=False)        # CLI meanwhile
        new = copy.deepcopy(base)
        new['alias'] = 'NEWAL'
        result = self.admin.apply_config(new, base=base)
        self.assertFalse(self.cfg.routing['links'][0]['enabled'])  # untouched in the editor: kept
        self.assertEqual(self.cfg.routing['alias'], 'NEWAL')
        self.assertEqual(result['overwritten'], [])

    def test_gui_input_wins_and_reports_overwritten(self):
        base = self.cfg.get_routing_cfg()
        self.admin.link_set('TEST01', 2, enabled=False)        # CLI meanwhile
        new = copy.deepcopy(base)
        new['links'][0]['info'] = 'edited in the GUI'           # same link edited in the editor
        result = self.admin.apply_config(new, base=base)
        self.assertTrue(self.cfg.routing['links'][0]['enabled'])  # GUI draft is stored
        self.assertEqual(result['overwritten'], ['links[TEST01/2].enabled'])

    def test_check_switch_of_other_tab_survives(self):
        base = self.cfg.get_routing_cfg()
        self.admin.check_set(effect=True)                       # tab 'Check' meanwhile
        new = copy.deepcopy(base)
        new['alias'] = 'NEWAL'
        result = self.admin.apply_config(new, base=base)
        self.assertTrue(self.cfg.routing['check']['effect'])
        self.assertEqual(result['overwritten'], [])

    def test_errors_block_apply(self):
        new = self.cfg.get_routing_cfg()
        new['links'][0]['typ'] = 'Q'
        with self.assertRaises(AdminValidationError) as ctx:
            self.admin.apply_config(new)
        self.assertIn('rt_val_link_type', keys(ctx.exception.problems))
        self.assertEqual(self.cfg.saved, 0)

    def test_link_update(self):
        self.assertTrue(self.admin.link_update('TEST01', 2, no_export_via=['cb0saw'], hidden=True, bogus=1))
        link = self.cfg.routing['links'][0]
        self.assertEqual((link['no_export_via'], link['hidden']), (['CB0SAW'], True))
        self.assertFalse(self.admin.link_update('NONE', 2, hidden=True))


if __name__ == '__main__':
    unittest.main()
