""" R44 (KOORDINATION>DOKU-33, LOGS-82): no row of the STR_TABLE literal in cfg/string_tab.py has an empty language
field DE..UA (index 0-9). Read with ast, so the check also sees rows that a later update() would hide. """
import ast
import os
import unittest

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cfg', 'string_tab.py')
LANGS = 10      # DE EN NL FR CZ PL PT IT RU UA; ES (10) comes from string_tab_SP


def empty_fields(source: str) -> list:
    """ (key, index) of every empty or blank string in a language field of the STR_TABLE literal """
    tree = ast.parse(source)
    table = next(n.value for n in tree.body
                 if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'STR_TABLE')
    found = []
    for key, row in zip(table.keys, table.values):
        if not isinstance(row, ast.Tuple):
            continue
        for i, elt in enumerate(row.elts[:LANGS]):
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str) and not elt.value.strip():
                found.append((key.value, i))
    return found


class TestNoEmptyLanguageField(unittest.TestCase):
    def test_string_tab_has_no_empty_field(self):
        with open(PATH, encoding='utf-8') as f:
            self.assertEqual(empty_fields(f.read()), [])

    def test_counter_check_finds_an_empty_field(self):
        src = ("STR_TABLE = {\n"
               "    'a': ('de', 'en', '', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua'),\n"
               "    'b': ('de', 'en', 'nl', 'fr', ' ', 'pl', 'pt', 'it', 'ru', 'ua'),\n"
               "    'c': ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua'),\n"
               "}\n")
        self.assertEqual(empty_fields(src), [('a', 2), ('b', 4)])

    def test_rows_filled_in_r44(self):
        with open(PATH, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        table = next(n.value for n in tree.body
                     if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'STR_TABLE')
        rows = {k.value: v for k, v in zip(table.keys, table.values)}
        for key in ('port_cfg_std_parm', 'scrolling', 'connection_history', 'cmd_help_set_http'):
            self.assertGreaterEqual(len(rows[key].elts), LANGS, key)


if __name__ == '__main__':
    unittest.main()
