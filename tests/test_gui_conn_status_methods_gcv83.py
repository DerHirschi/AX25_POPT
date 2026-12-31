"""
GCV-83 (A, KOORDINATION>PLAN-AUTOMATION-60): at the pick of GCV-55 ConnStatusBar.update_history (A12, the remote
GUI's history load) was lost while update_next still called it - a tasker error every second in the real GUI. Every
self.<name>(...) call of the class names an attribute it has; update_next calls both the history and the charset
note. Read from the source (no Tk) and on the class.
"""
import ast
import inspect
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from gui.guiMain.frames import guiMain_ConnStatusFrame as csf


class TestMethods(unittest.TestCase):
    def test_every_self_call_exists(self):
        tree = ast.parse(inspect.getsource(csf))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'ConnStatusBar')
        src = inspect.getsource(csf.ConnStatusBar)
        missing = set()
        for node in ast.walk(cls):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == 'self':
                name = node.func.attr        # a method of the class or of ttk.Frame, or an attribute set in it
                if not hasattr(csf.ConnStatusBar, name) and f'self.{name} ' not in src \
                        and f'self.{name}=' not in src:
                    missing.add(name)
        self.assertEqual(missing, set())

    def test_update_next_shows_history_and_charset(self):
        src = inspect.getsource(csf.ConnStatusBar.update_next)
        self.assertIn('self.update_history(', src)
        self.assertIn('self.update_charset_note(', src)
        self.assertTrue(callable(getattr(csf.ConnStatusBar, 'update_history', None)))
        self.assertTrue(callable(getattr(csf.ConnStatusBar, 'update_charset_note', None)))


if __name__ == '__main__':
    unittest.main()
