import cli  # noqa: F401  (import order: avoids circular imports)
"""
R43 K10 (KOORDINATION>CONFIG-52, Plan-Headless LUECKEN_PI_KNOTEN K5-K10): the templates in doc/vorlagen for a Pi node
without a screen. Every template must load, import without errors (console --dry-run and a real --local import into
a fresh config) and hold example values only (calls MD<n>xxx, addresses from RFC 5737 or loopback).
"""
import io
import ipaddress
import json
import os
import re
import unittest

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core import console_cfg as C

DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'doc', 'vorlagen')
EXAMPLE_NETS = [ipaddress.ip_network(n) for n in ('192.0.2.0/24', '198.51.100.0/24', '203.0.113.0/24', '127.0.0.0/8')]
_IP = re.compile(r'\b\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?\b')
_CALL_KEYS = ('own_call', 'ais_call', 'node_call', 'call')


class _Tty(io.StringIO):
    def isatty(self):
        return True


def templates():
    return sorted(name for name in os.listdir(DIR) if name.endswith('.json'))


def _walk(value, path=()):
    if isinstance(value, dict):
        for key, sub in value.items():
            yield from _walk(sub, path + (str(key),))
    elif isinstance(value, list):
        for sub in value:
            yield from _walk(sub, path)
    else:
        yield path, value


def _dict_leaves(value, path=()):
    """ leaves reached through dicts only (no list on the way), with their values """
    if isinstance(value, dict):
        for key, sub in value.items():
            yield from _dict_leaves(sub, path + (key,))
    elif path:
        yield path, value


def _get(value, path):
    for key in path:
        value = value[key]
    return value


def _has(value, path):
    try:
        _get(value, path)
        return True
    except (KeyError, TypeError):
        return False


class Templates(TmpDataDirMixin, unittest.TestCase):

    def test_there_are_templates(self):
        self.assertGreaterEqual(len(templates()), 5)
        self.assertTrue(all(name.startswith('pi_knoten_') for name in templates()), templates())

    def test_example_values_only(self):
        for name in templates():
            with open(os.path.join(DIR, name), encoding='utf-8') as f:
                text = f.read()
            for found in _IP.findall(text):
                net = ipaddress.ip_network(found, strict=False)
                self.assertTrue(any(net.subnet_of(ex) for ex in EXAMPLE_NETS), (name, found))
            raw = json.loads(text)
            self.assertFalse(raw['with_secrets'], name)
            for path, value in _walk(raw['sections']):
                if path and path[-1] in _CALL_KEYS and value:
                    self.assertRegex(str(value), r'^MD\d[A-Z]{1,3}(-\d{1,2})?$', (name, path))
                if path and path[-1] == 'port' and isinstance(value, int):
                    self.assertGreaterEqual(value, 10093, (name, path))
            for call in T.load_export(os.path.join(DIR, name))['sections'].get('digi', {}).get('digi_cfg', {}):
                self.assertRegex(call, r'^MD\d[A-Z]{1,3}(-\d{1,2})?$', name)

    def test_console_dry_run(self):
        for name in templates():
            cfg, lines = Main_CFG(), []
            rc = C.import_cfg(cfg, os.path.join(DIR, name), dry_run=True, local=True, out=lines.append)
            self.assertEqual(rc, C.EXIT_OK, (name, lines))
            self.assertFalse([line for line in lines if 'rror' in line or 'Fehler' in line], (name, lines))

    def test_local_import_sets_the_values(self):
        for name in templates():
            cfg = Main_CFG()
            doc = T.load_export(os.path.join(DIR, name))
            for section in doc['sections'].values():
                for key in section:
                    cfg.set_CFG_by_key(key, cfg.get_default_CFG_by_key(key))   # fresh: the template alone counts
            rc = C.import_cfg(cfg, os.path.join(DIR, name), local=True, ask=lambda q: 'yes',
                              out=lambda line: None, stdin=_Tty())
            self.assertEqual(rc, C.EXIT_OK, name)
            for section in doc['sections'].values():
                for key, value in section.items():
                    stored = cfg.get_CFG_by_key(key)
                    for path, leaf in _dict_leaves(value):
                        self.assertEqual(_get(stored, path), leaf, (name, key, path))
                    for path, _leaf in _walk(value):          # inside lists: the field must exist
                        self.assertIn(path, set(p for p, _v in _walk(stored)), (name, key, path))

    def test_nothing_that_sends_is_switched_on(self):
        # PLAN-HEADLESS>CONFIG-7: an import of a template never starts sending (beacon off, digi off); the
        # operator switches it on after putting in the own call
        sending = {('beacons', 'is_enabled'), ('digi', 'digi_enabled'), ('aprs', 'aprs_beacon'),
                   ('aprs', 'digi_on'), ('aprs', 'gate_on'), ('aprs', 'tx_enabled')}
        for name in templates():
            doc = T.load_export(os.path.join(DIR, name))
            for section, payload in doc['sections'].items():
                for path, leaf in _walk(payload):
                    leaf_key = str(path[-1]) if path else ''
                    if (section, leaf_key) in sending:
                        self.assertIsNot(leaf, True, (name, path))

    def test_values_valid_for_the_schema(self):
        # the import does not check every value (digi, beacon): the template must be right by itself
        from cfg import cfg_schema
        for name in templates():
            for section in T.load_export(os.path.join(DIR, name))['sections'].values():
                for key, value in section.items():
                    for path, leaf in _dict_leaves(value):
                        dotted = '.'.join((key,) + tuple(str(p) for p in path))
                        if cfg_schema.find(dotted) is not None:
                            ok, _norm, error = cfg_schema.validate(dotted, leaf)
                            self.assertTrue(ok, (name, dotted, error))

    def test_value_types_like_the_factory(self):
        from cfg.default_config import getNew_BEACON_cfg, getNew_digi_cfg, getNew_gpio_pin_cfg
        factories = {'beacon_tasks': getNew_BEACON_cfg(), 'digi_cfg': getNew_digi_cfg(),
                     'gpio_cfg': getNew_gpio_pin_cfg(1)[1]}
        cfg = Main_CFG()
        for name in templates():
            for section in T.load_export(os.path.join(DIR, name))['sections'].values():
                for key, value in section.items():
                    if key in factories:
                        items = value if isinstance(value, list) else list(value.values())
                        default = factories[key]
                    else:
                        items, default = [value], cfg.get_default_CFG_by_key(key)
                    for item in items:
                        for path, leaf in _dict_leaves(item):
                            try:
                                expected = _get(default, path)
                            except (KeyError, TypeError):
                                # below an open dict of the factory ({} per service, port ...): nothing to compare
                                open_dict = any(_get(default, path[:n]) == {} for n in range(len(path))
                                                if _has(default, path[:n]))
                                self.assertTrue(open_dict, '{}: {}.{} is not a key of the factory'.format(
                                    name, key, path))
                                continue
                            if expected is None or leaf is None:
                                continue
                            self.assertIsInstance(leaf, type(expected), (name, key, path))

    def test_templates_cover_the_pi_report(self):
        # LUECKEN_PI_KNOTEN K5 beacon, K6 digi, K7 GPIO, K8 protection, K9 APRS
        sections = set()
        for name in templates():
            sections.update(T.load_export(os.path.join(DIR, name))['sections'])
        self.assertTrue({'beacons', 'digi', 'gpio', 'security', 'aprs'} <= sections, sections)


if __name__ == '__main__':
    unittest.main()
