"""
PRIO 176 (A) register (KOORDINATION>TESTWACHE-130, no Tk, no core, < 1 s): every query registered in the code
(@query / @snapshot with a fixed name) has its test arguments in tests/gui_compare/iface_args.QUERY_ARGS - a new
query without them fails here; a name that is gone must leave the register. Names built at run time are checked by
test_gui_iface_p176 against the core's QUERIES.
"""
import ast
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from gui_compare.iface_args import QUERY_ARGS  # noqa: E402


def registered_names() -> set:
    names = set()
    for folder, _dirs, files in os.walk(ROOT):
        rel = os.path.relpath(folder, ROOT)
        if rel.split(os.sep)[0] in ('tests', '.git', 'data') or '/.' in '/' + rel:
            continue
        for name in files:
            if not name.endswith('.py'):
                continue
            with open(os.path.join(folder, name), encoding='utf-8', errors='replace') as fh:
                try:
                    tree = ast.parse(fh.read())
                except SyntaxError:
                    continue
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for d in node.decorator_list:
                        if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant) and \
                                str(getattr(d.func, 'id', None) or getattr(d.func, 'attr', None)).endswith(('query', 'snapshot', '_read')) \
                                and isinstance(d.args[0].value, str):
                            names.add(d.args[0].value)
    return names


class TestRegister(unittest.TestCase):
    def test_every_query_has_test_arguments(self):
        names = registered_names()
        self.assertGreater(len(names), 200)
        self.assertEqual([], sorted(names - set(QUERY_ARGS)), 'add to tests/gui_compare/iface_args.QUERY_ARGS')

    def test_entries_are_arguments_or_skip(self):
        for name, entry in QUERY_ARGS.items():
            self.assertTrue(isinstance(entry, dict) or (isinstance(entry, tuple) and entry[0] == 'SKIP' and entry[1]),
                            name)


if __name__ == '__main__':
    unittest.main()
