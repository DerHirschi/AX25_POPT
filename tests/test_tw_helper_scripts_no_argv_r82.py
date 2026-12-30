"""
KOORDINATION>TESTWACHE-184 (R82): no module directly in tests/ reads sys.argv when it is loaded. A group pattern
(suite.sh discover -p '*qso*.py', '*wizard*', '*e2e*', '*instance*' ...) loads every file whose name matches - a
helper script that reads its arguments at import then fails (ValueError, IndexError) or, worse, runs with the
arguments of discover. Such scripts belong in tests/tools (helpers) or tests/soak (long runs): no __init__.py,
discover never looks there. Reading sys.argv inside a function, a class or the if __name__ == '__main__' block is
fine. Static only (ast), nothing is imported.
"""
import ast
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def argv_at_import(path):
    """ the line of the first sys.argv[...] read at module level, outside functions, classes and the main block """
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), path)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, ast.If) and '__main__' in ast.dump(node.test):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Attribute) and \
                    sub.value.attr == 'argv' and isinstance(sub.value.value, ast.Name) and sub.value.value.id == 'sys':
                return sub.lineno
    return None


class TestNoArgvAtImport(unittest.TestCase):
    def test_tests_folder(self):
        found = []
        for name in sorted(os.listdir(HERE)):
            if name.endswith('.py'):
                line = argv_at_import(os.path.join(HERE, name))
                if line:
                    found.append(f'tests/{name}:{line}')
        self.assertEqual(found, [], 'move these scripts to tests/tools or tests/soak')

    def test_helper_folders_not_packages(self):
        for sub in ('tools', 'soak'):
            self.assertTrue(os.path.isdir(os.path.join(HERE, sub)), sub)
            self.assertFalse(os.path.exists(os.path.join(HERE, sub, '__init__.py')), sub)

    def test_detector(self):
        """ the scan itself: top level red, function / main block / string green """
        import tempfile
        cases = {
            'X = sys.argv[1]\n': True,
            'A, B = sys.argv[1], sys.argv[2]\n': True,
            'def f():\n    return sys.argv[1]\n': False,
            "if __name__ == '__main__':\n    X = sys.argv[1]\n": False,
            "MAIN = 'import sys; sys.argv[1:]'\n": False,
        }
        with tempfile.TemporaryDirectory() as tmp:
            for n, (src, red) in enumerate(cases.items()):
                path = os.path.join(tmp, f'm{n}.py')
                with open(path, 'w', encoding='utf-8') as f:
                    f.write('import sys\n' + src)
                self.assertEqual(argv_at_import(path) is not None, red, src)


if __name__ == '__main__':
    unittest.main()
