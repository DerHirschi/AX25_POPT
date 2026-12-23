"""
A link to one of our own calls is refused (DEV-Security, K1 MUSS; PLAN-HEADLESS>NETROM-5): node call, every
station / port call of this PoPT (exact SSID) and the own alias. A link to ourselves makes a loop, and over AXIP
it binds our own call to a foreign address. Checked in config_check.validate, so GUI, CLI (LINKS +) and the
console all refuse it.
"""
import copy
import unittest
from unittest.mock import MagicMock

from core.routing.admin import AdminError, AdminValidationError, RoutingAdmin
from core.routing.config import get_own_calls, getNew_link_cfg, getNew_routing_cfg, normalize_routing_cfg
from core.routing.config_check import ERROR, validate

OWN = ['MD1NOD', 'MD1BOX-2', 'MD1POR-7']


def draft(*links, alias='NODALI'):
    cfg = normalize_routing_cfg(getNew_routing_cfg())
    cfg.update(enabled=True, node_call='MD1NOD', alias=alias)
    cfg['links'] = [dict(getNew_link_cfg(), call=call, typ='I', port_id=2) for call in links]
    return cfg


def errors(problems):
    return {(p.where, p.key) for p in problems if p.level == ERROR}


class TestValidate(unittest.TestCase):
    def test_foreign_neighbour_ok(self):
        self.assertEqual(errors(validate(draft('MD2NBR'), ports={2}, own_calls=OWN)), set())

    def test_node_call_always(self):
        self.assertIn(('link MD1NOD/2', 'rt_val_link_own_call'), errors(validate(draft('MD1NOD'))))

    def test_own_station_exact_ssid(self):
        found = errors(validate(draft('MD1BOX-2', 'MD1POR-7', 'MD1BOX-3', 'MD1NOD-1'), own_calls=OWN))
        self.assertIn(('link MD1BOX-2/2', 'rt_val_link_own_call'), found)
        self.assertIn(('link MD1POR-7/2', 'rt_val_link_own_call'), found)
        self.assertNotIn(('link MD1BOX-3/2', 'rt_val_link_own_call'), found)        # other SSID: a neighbour
        self.assertNotIn(('link MD1NOD-1/2', 'rt_val_link_own_call'), found)

    def test_ssid_0_same_as_none(self):
        self.assertIn(('link MD1NOD/2', 'rt_val_link_own_call'), errors(validate(draft('MD1NOD-0'))))
        self.assertIn(('link MD1ABC/2', 'rt_val_link_own_call'),
                      errors(validate(draft('MD1ABC'), own_calls=['MD1ABC-0'])))

    def test_own_alias(self):
        self.assertIn(('link NODALI/2', 'rt_val_link_own_alias'), errors(validate(draft('NODALI'))))
        self.assertIn(('link NODALI/2', 'rt_val_link_own_alias'), errors(validate(draft('NODALI', alias='#NODALI'))))

    def test_without_own_calls_only_node_call(self):
        self.assertEqual(errors(validate(draft('MD1BOX-2'))), set())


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

    @staticmethod
    def get_stat_CFGs():
        return {'MD1NOD': {}, 'MD1BOX-2': {}}

    @staticmethod
    def get_all_stationCalls():
        return ['MD1POR-7', 'MD1NOD', 'MD1ABC-0']


class TestOwnCalls(unittest.TestCase):
    def test_stations_and_port_calls(self):
        self.assertEqual(get_own_calls(FakeCfg(draft())), ['MD1ABC', 'MD1BOX-2', 'MD1NOD', 'MD1POR-7'])

    def test_broken_config(self):
        class Broken:
            def get_stat_CFGs(self):
                raise RuntimeError('no config')
        self.assertEqual(get_own_calls(Broken()), [])


class TestAdmin(unittest.TestCase):
    def setUp(self):
        self.eng = MagicMock()
        self.eng.popt = None
        self.cfg = FakeCfg(draft('MD2NBR'))
        self.admin = RoutingAdmin(self.eng)
        self.admin._cfg = lambda: self.cfg

    def test_cli_link_add_own_station_refused(self):
        def add(routing):
            routing['links'].append(dict(getNew_link_cfg(), call='MD1POR-7', typ='I', port_id=2))
        with self.assertRaises(AdminError) as ctx:
            self.admin._change(add)
        self.assertIn('MD1POR-7', str(ctx.exception))
        self.assertEqual(self.cfg.saved, 0)
        self.assertEqual([lk['call'] for lk in self.cfg.routing['links']], ['MD2NBR'])

    def test_gui_apply_refused(self):
        new = self.cfg.get_routing_cfg()
        new['links'].append(dict(getNew_link_cfg(), call='MD1BOX-2', typ='I', port_id=2))
        with self.assertRaises(AdminValidationError):
            self.admin.apply_config(new, base=self.cfg.get_routing_cfg())
        self.assertEqual(self.cfg.saved, 0)

    def test_old_error_does_not_block_other_changes(self):
        self.cfg.routing['links'].append(dict(getNew_link_cfg(), call='MD1BOX-2', typ='I', port_id=2))

        def other(routing):
            routing['alias'] = 'NEWALI'
        self.admin._change(other)
        self.assertEqual(self.cfg.routing['alias'], 'NEWALI')


class TestStrings(unittest.TestCase):
    def test_eleven_languages(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING as tab
        for key in ('rt_val_link_own_call', 'rt_val_link_own_alias'):
            self.assertEqual(len(tab[key]), 11, key)
            self.assertTrue(all('{call}' in text for text in tab[key]), key)


if __name__ == '__main__':
    unittest.main()
