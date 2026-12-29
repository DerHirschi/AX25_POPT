"""
Config schema of the AX.25 L2 port parameters and port groups (cfg/schema/ax25.py, SC2 of PRIO 17):
every entry matches a default of getNew_port_cfg / default_group_cfg, the default fits the entry, the
limits are those of port_limits / port_group (one source), the group normalizer clamps to them.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

from ax25.ax25_l3.eax_config import EAX_LIMITS
from ax25.ax25_ports import dama_master, dama_slave, port_group as pg
from ax25.ax25_ports.dama_const import DAMA_SLAVE_MAX_KM_RANGE
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from cfg.schema import ax25 as area


# R35: EAX.25 / DAMA limits live in their driver modules (one source)
DRIVER_LIMITS = {key: (low, high) for key, (_d, low, high) in EAX_LIMITS.items()}
DRIVER_LIMITS.update({'parm_' + key: rng for mod in (dama_slave, dama_master) for key, rng in mod.RANGES.items()})
# P181: the distance limit of DAMA slave criterion 3 (dama_const, not in its RANGES yet - KOORDINATION decides)
DRIVER_LIMITS['parm_dama_max_km'] = DAMA_SLAVE_MAX_KM_RANGE


def default_of(path):
    section, _star, key = path.split('.', 2)
    return (getNew_port_cfg() if section == 'port_cfgs' else pg.default_group_cfg())[key]


def fits(entry, value):
    typ, rng = entry['type'], entry['range']
    if typ == 'bool':
        return isinstance(value, bool)
    if typ in ('int', 'port_id'):
        return isinstance(value, int) and not isinstance(value, bool) and (not rng or rng[0] <= value <= rng[1])
    if typ == 'float':      # R35: EAX/DAMA times
        return isinstance(value, float) and (not rng or rng[0] <= value <= rng[1])
    if typ == 'choice':
        return value in [c for c, _l in entry['choices']]
    if typ == 'list':
        return isinstance(value, list)
    if typ == 'str':
        return isinstance(value, str) and len(value) <= (entry['max_len'] or 1024)
    return False


class TestAx25Schema(unittest.TestCase):
    def test_every_entry_has_a_valid_default(self):
        for entry in area.ENTRIES:
            with self.subTest(entry['path']):
                self.assertIn(entry['path'].split('.')[1], ('*',))
                self.assertTrue(fits(entry, default_of(entry['path'])))
                self.assertIn(entry['group'], area.GROUPS)
                self.assertEqual(len(entry['label']), 2)
                self.assertEqual(entry['owner'], 'DEV-AX25')

    def test_limits_from_their_modules(self):
        for entry in area.ENTRIES:
            key = entry['path'].rsplit('.', 1)[1]
            if entry['path'].startswith('port_cfgs.') and entry['type'] in ('int', 'float'):
                self.assertEqual(entry['range'], DRIVER_LIMITS.get(key) or PORT_LIMITS[key])
            if key in pg.GROUP_LIMITS:
                self.assertEqual(entry['range'], pg.GROUP_LIMITS[key])
        described = {e['path'].rsplit('.', 1)[1] for e in area.ENTRIES}
        self.assertTrue(set(PORT_LIMITS) <= described)
        self.assertTrue(set(pg.GROUP_LIMITS) <= described)

    def test_only_the_group_name_is_remote(self):
        self.assertEqual([e['path'] for e in area.ENTRIES if e['remote']], ['portGroup_cfg.*.name'])

    def test_choices_are_the_modes_of_the_group(self):
        modes = {e['path'].rsplit('.', 1)[1]: [c for c, _l in e['choices']] for e in area.ENTRIES if e['choices']}
        self.assertEqual(modes['tx_mode'], list(pg.PORTGROUP_TX_MODES))
        self.assertEqual(modes['distance_fallback'], list(pg.DISTANCE_FALLBACK_MODES))

    def test_group_normalizer_clamps_to_the_limits(self):
        for key, (low, high) in pg.GROUP_LIMITS.items():
            with self.subTest(key):
                self.assertEqual(pg.normalize_group_cfg({key: high})[key], high)
                self.assertEqual(pg.normalize_group_cfg({key: high + 1})[key], high)
                if key != 'echo_ms':        # echo_ms never below dedup_ms
                    self.assertEqual(pg.normalize_group_cfg({key: low - 1})[key], low)
        self.assertEqual(pg.normalize_group_cfg({'dedup_ms': 3000, 'echo_ms': 200})['echo_ms'], 3000)
        self.assertEqual(pg.normalize_group_cfg({'hold_idle_s': 'x'})['hold_idle_s'],
                         pg.default_group_cfg()['hold_idle_s'])


if __name__ == '__main__':
    unittest.main()
