import cli  # noqa: F401
"""
R60 plan 2 (KOORDINATION>CONFIG-99): cfg/schema/lookup.py holds the lookup and check rules of the config schema;
cfg/cfg_schema.py uses them over the whole schema, the port settings models over cfg/schema/ax25.ENTRIES without
loading every schema module. Same answers as cfg_schema for every path the models ask.
"""
import ast
import os
import unittest

from cfg import cfg_schema
from cfg.schema import ax25 as schema_ax25
from cfg.schema import lookup
from gui.settings.port_settings import model, protocol_model
from log_assert import assert_no_logs

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


class TestLookup(unittest.TestCase):
    def paths(self):
        out = ['port_cfgs.0.' + key for key in model.T1_KEYS.values()]
        out += [protocol_model._PATH.replace('*', '0') + key for key in protocol_model.KEY_OF.values()]
        return out

    def test_same_entry_as_cfg_schema(self):
        paths = self.paths()
        self.assertGreater(len(paths), 5)
        with assert_no_logs(self):
            for path in paths:
                with self.subTest(path):
                    got = lookup.find_in(schema_ax25.ENTRIES, path)
                    self.assertIsNotNone(got)
                    full = cfg_schema.find(path)
                    self.assertEqual(dict(got, area='ax25'), full)          # cfg_schema adds only the area

    def test_unknown_and_wildcard(self):
        self.assertIsNone(lookup.find_in(schema_ax25.ENTRIES, 'port_cfgs.0.no_such_key'))
        self.assertIsNone(cfg_schema.find('port_cfgs.0.no_such_key'))
        key = next(iter(model.T1_KEYS.values()))
        self.assertIsNone(lookup.find_in(schema_ax25.ENTRIES, f'port_cfgs..{key}'))     # '*' needs a part
        self.assertIsNotNone(lookup.find_in(schema_ax25.ENTRIES, f' port_cfgs . 7 . {key} '))

    def test_validate_same_rules(self):
        for path in self.paths():
            entry = cfg_schema.find(path)
            samples = {'list': (['MD1ABC', 'md2xyz'], ['bad call!'], 'x'), 'bool': (True, 'ja', 'vielleicht'),
                       'int': (3, '7', 'x', 10 ** 9), 'float': (1.5, '2,5', 'x'), 'choice': ('x', 0)}
            for value in samples.get(entry['type'], ('text', 5)):
                with self.subTest(path=path, value=value):
                    self.assertEqual(lookup.validate_entry(entry, value, 0), cfg_schema.validate(path, value, 0))
        self.assertEqual(cfg_schema.validate('no.such.path', 1)[2][0], 'cfg_sch_err_unknown')   # counter-check

    def test_helper_is_no_area(self):
        self.assertNotIn('lookup', cfg_schema.AREAS)
        self.assertFalse(hasattr(lookup, 'ENTRIES'))

    def test_models_do_not_import_cfg_schema(self):
        for rel in ('gui/settings/port_settings/model.py', 'gui/settings/port_settings/protocol_model.py'):
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                tree = ast.parse(f.read())
            with self.subTest(rel):
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.module == 'cfg':
                        self.assertNotIn('cfg_schema', [a.name for a in node.names])
                    if isinstance(node, ast.Import):
                        self.assertNotIn('cfg.cfg_schema', [a.name for a in node.names])


if __name__ == '__main__':
    unittest.main()
