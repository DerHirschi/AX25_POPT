"""Schema of the routing settings (cfg/schema/routing.py, SC2 of B-0241): limits from the routing
modules, every key described, nothing remote, defaults valid. Invented calls only."""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import unittest

from cfg.schema import routing as R
from core.routing.bridge import CLASSES, getNew_bridge_cfg
from core.routing.config import (AUTO_LIMITS, AUTO_SWITCHES, CHECK_LIMITS, CHECK_SWITCHES,
                                 getNew_routing_cfg, normalize_routing_cfg)
from core.routing.constants import DEFAULT_PARAMS, PARAM_LIMITS
from core.routing.debug_log import DEBUG_LIMITS, DEBUG_SWITCHES
from core.routing.ip.ip_config import LIMITS_RANGE

try:
    from cfg import cfg_schema
except ImportError:         # SC1 collecting module (feature/config) not merged yet
    cfg_schema = None

BY_PATH = {e['path']: e for e in R.ENTRIES}
# config keys without a schema entry: tables (DEV-Config) and internal values
NOT_DESCRIBED = ('routing.version', 'routing.cli_rights', 'routing.params_rev', 'routing.links', 'routing.local', 'routing.check.blocked',
                 'routing.route_quality', 'routing.auto.ports', 'routing.reach.ports', 'routing.auto.ctext_hold', 'routing.ip.routes', 'routing.ip.arp', 'routing.ip.ports',
                 'routing.ip.servers')


def _leaves(value, prefix):
    if isinstance(value, dict) and value:
        for key, sub in value.items():
            yield from _leaves(sub, f'{prefix}.{key}')
    else:
        yield prefix


def _get(cfg, path):
    for key in path.split('.')[1:]:
        cfg = cfg[key]
    return cfg


class TestRanges(unittest.TestCase):
    def _range(self, path):
        return tuple(BY_PATH[path]['range'])

    def test_params(self):
        self.assertEqual(set(DEFAULT_PARAMS), {p.split('.')[-1] for p in BY_PATH if p.startswith('routing.params.')})
        for key, rng in PARAM_LIMITS.items():
            self.assertEqual(self._range(f'routing.params.{key}'), tuple(rng), key)

    def test_auto_check_debug(self):
        for section, limits, switches in (('auto', AUTO_LIMITS, AUTO_SWITCHES), ('check', CHECK_LIMITS, CHECK_SWITCHES),
                                          ('debug', DEBUG_LIMITS, DEBUG_SWITCHES)):
            for key, (_default, low, high) in limits.items():
                self.assertEqual(self._range(f'routing.{section}.{key}'), (low, high), key)
            for key in switches:
                self.assertEqual(BY_PATH[f'routing.{section}.{key}']['type'], 'bool', key)

    def test_ip_limits(self):
        for key, rng in LIMITS_RANGE.items():
            self.assertEqual(self._range(f'routing.ip.limits.{key}'), tuple(rng), key)

    def test_bridge(self):
        expected = {f'routing.bridge.{s}.{d}' for s in CLASSES for d in getNew_bridge_cfg()[s]}
        self.assertEqual(expected, {p for p in BY_PATH if p.startswith('routing.bridge.')})


class TestCover(unittest.TestCase):
    def test_every_default_key_is_described(self):
        cfg = normalize_routing_cfg(getNew_routing_cfg())
        leaves = set(_leaves(cfg, 'routing'))
        missing = {p for p in leaves if p not in BY_PATH and not p.startswith(NOT_DESCRIBED)}
        self.assertEqual(missing, set())
        # entries with '*' and the server names (PRIO 105) are no default leaf: checked with filled values below
        self.assertEqual({p for p in BY_PATH if p not in leaves and '*' not in p.split('.')
                          and not p.startswith('routing.ip.servers.')}, set())

    def test_servers_described_per_name(self):
        """ PRIO 105: every server name of ip_config has on/port in the schema; web.gui / web.sys none """
        from cfg.schema.lookup import find_in
        from core.routing.ip.ip_config import SERVER_NAMES
        cfg = normalize_routing_cfg(dict(getNew_routing_cfg(), ip=dict(servers={
            name: dict(on=True, port=10093) for name in SERVER_NAMES + ('telnet.0', 'telnet.12')})))
        names = sorted(cfg['ip']['servers'])
        self.assertEqual(len(names), len(SERVER_NAMES) + 2)
        for name in names:
            for field, typ in (('on', 'bool'), ('port', 'int')):
                entry = find_in(R.ENTRIES, f'routing.ip.servers.{name}.{field}')
                self.assertIsNotNone(entry, (name, field))
                self.assertEqual(entry['type'], typ)
                if typ == 'int':
                    self.assertEqual(tuple(entry['range']), (0, 65535))
        # the schema gives the form only: the names decides ip_config (web.gui / web.sys / unknown: dropped, N184)
        cfg = normalize_routing_cfg(dict(getNew_routing_cfg(), ip=dict(servers={
            name: dict(on=True, port=10093) for name in ('web.gui', 'web.sys', 'ftpx')})))     # ftp: PRIO 145
        self.assertEqual(cfg['ip']['servers'], {})
        doc = R.D.DOC['ip.servers.*.on']
        self.assertIn('plain text', doc.advice[1])

    def test_texts_from_param_doc(self):
        """PRIO 40: one source - label, help and unit are those of core/routing/param_doc."""
        from core.routing import param_doc as D
        for entry in R.ENTRIES:
            key = entry['path'][len('routing.'):]
            if key.startswith('ip.servers.'):
                key = 'ip.servers.*.' + key.rsplit('.', 1)[1]       # PRIO 105: one text for every server name
            doc = D.DOC[key]
            self.assertEqual(entry['label'], doc.name, entry['path'])
            self.assertEqual(entry['help'], doc.short, entry['path'])
            self.assertEqual(entry['unit'], doc.unit, entry['path'])

    def test_local_only(self):
        for entry in R.ENTRIES:
            self.assertFalse(entry['remote'], entry['path'])
            self.assertFalse(entry['secret'], entry['path'])
            self.assertIn(entry['group'], R.GROUPS)
            self.assertEqual(entry['owner'], 'DEV-NetRom')
            self.assertTrue(all(entry['label']), entry['path'])


@unittest.skipIf(cfg_schema is None, 'cfg.cfg_schema (SC1) not in this tree')
class TestValidate(unittest.TestCase):
    def test_defaults_valid_and_unchanged(self):
        if 'routing' not in cfg_schema.AREAS:
            self.skipTest('routing not in AREAS yet')
        cfg = normalize_routing_cfg(getNew_routing_cfg())
        for path in BY_PATH:
            if '*' in path.split('.'):
                continue        # PRIO 105: per server name, no default value (checked with values below)
            default = _get(cfg, path)
            ok, value, error = cfg_schema.validate(path, default)
            self.assertTrue(ok, (path, error))
            self.assertEqual(value, default, path)
        for path, value, good in (('routing.ip.servers.pop3.on', True, True),
                                  ('routing.ip.servers.web.bbs.port', 10093, True),
                                  ('routing.ip.servers.telnet.3.port', 70000, False)):
            self.assertEqual(cfg_schema.validate(path, value)[0], good, path)

    def test_examples(self):
        if 'routing' not in cfg_schema.AREAS:
            self.skipTest('routing not in AREAS yet')
        self.assertEqual(cfg_schema.validate('routing.node_call', 'md1nod-5')[1], 'MD1NOD-5')
        self.assertFalse(cfg_schema.validate('routing.params.l3_max_lt', 51)[0])
        self.assertFalse(cfg_schema.validate('routing.debug.categories', ['l3', 'nope'])[0])
        self.assertFalse(cfg_schema.remote_writable('routing.enabled'))


if __name__ == '__main__':
    unittest.main()
