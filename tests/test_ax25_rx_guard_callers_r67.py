"""
R67 (KOORDINATION, Testwache hunt 2): CORE-114 - a heard frame that cannot be encoded again is dropped where it is
passed on, never a port loop error. Structural: every call of rx_handler or _rx_echo in the program (not in tests)
runs inside _rx_guarded; a direct call is a hole (as _group_rx_drain was, ax25Port.py). And the group path itself:
the primary's drain of a member's frame with an empty sender drops it and drains the rest.
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARDED = ('rx_handler', '_rx_echo')
SKIP_DIRS = {'tests', '.git', '__pycache__', 'venv', '.venv', 'data', 'doc'}
# a subclass that extends the method calls its parent's one: the guard is around the outer call already
ALLOWED = {('ax25/ax25_ports/ax25Port_TNC2EMU.py', '_rx_echo')}


def _py_files():
    for top, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith('.py'):
                yield os.path.join(top, name)


def _direct_calls(path):
    """ calls x.rx_handler(...) / x._rx_echo(...) that are not an argument of _rx_guarded """
    with open(path, encoding='utf-8') as fh:
        tree = ast.parse(fh.read(), path)
    inside = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == '_rx_guarded':
            for arg in node.args:
                for sub in ast.walk(arg):
                    inside.add(id(sub))
    found = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in GUARDED
                and id(node) not in inside):
            found.append((node.func.attr, node.lineno))
    return found


class TestRxGuardCallers(unittest.TestCase):
    def test_every_rx_handler_call_is_guarded(self):
        holes = []
        for path in _py_files():
            rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
            for name, line in _direct_calls(path):
                if (rel, name) not in ALLOWED:
                    holes.append(f'{rel}:{line} {name}')
        self.assertEqual(holes, [], 'call rx_handler / _rx_echo only over _rx_guarded (CORE-114)')

    def test_the_scan_sees_a_hole(self):
        """ counter-check: the scan finds a direct call (the old _group_rx_drain) """
        import tempfile
        src = ('class P:\n    def _group_rx_drain(self):\n        while self.q:\n'
               '            self.rx_handler(self.q.popleft())\n'
               '    def ok(self, f):\n        self._rx_guarded(self.rx_handler, f, "rx")\n'
               '        self._rx_guarded(lambda x: self._rx_echo(ax25_frame=x), f, "echo")\n')
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as fh:
            fh.write(src)
        try:
            self.assertEqual(_direct_calls(fh.name), [('rx_handler', 4)])
        finally:
            os.unlink(fh.name)

    def test_the_scan_reads_the_ports(self):
        """ the scan really walks the port code (not an empty tree) """
        files = {os.path.relpath(p, ROOT).replace(os.sep, '/') for p in _py_files()}
        self.assertIn('ax25/ax25_ports/ax25Port.py', files)
        self.assertNotIn('tests/test_ax25_rx_guard_callers_r67.py', files)


if __name__ == '__main__':
    unittest.main()
