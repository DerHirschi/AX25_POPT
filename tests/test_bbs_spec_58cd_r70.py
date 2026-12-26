"""R70 PRIO 58 rest L1: the constants table of spec bbs_forward.md 3.17-3.19 (network data, suggestions, PN
distribution, bulletin groups) against the code, so the two never drift apart. Every row of the table must name a
constant that exists with that value; every constant the sections name in backticks must be in the table.
"""
import importlib
import os
import re
import unittest

import cli  # noqa: F401

SPEC = os.path.join(os.path.dirname(__file__), '..', 'doc', 'protokolle', 'bbs_forward.md')
ROW = re.compile(r'^\| `(bbs_[a-z_]+)\.([A-Za-z_.]+)` \| ([0-9.]+) \|$')


def sections():
    with open(SPEC, encoding='utf-8') as fh:
        text = fh.read()
    start = text.index('### 3.17 ')
    return text[start:text.index('\n## 4. States', start)]


class SpecConstants(unittest.TestCase):
    def rows(self):
        return [ROW.match(line).groups() for line in sections().splitlines() if ROW.match(line)]

    def test_every_value_as_in_the_code(self):
        rows = self.rows()
        self.assertGreaterEqual(len(rows), 20)
        for module, name, value in rows:
            with self.subTest(f'{module}.{name}'):
                obj = importlib.import_module(f'bbs.{module}')
                for part in name.split('.'):
                    obj = getattr(obj, part)
                self.assertEqual(float(obj), float(value))

    def test_every_constant_named_is_in_the_table(self):
        named = set(re.findall(r'`([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)`', sections()))
        tabled = {name.split('.')[-1] for _m, name, _v in self.rows()}
        self.assertEqual(named - tabled, set())


if __name__ == '__main__':
    unittest.main()
