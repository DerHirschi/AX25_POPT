"""
R63 S2 guiMain (DEV-GUI, plan PLAN_R63_GUIMAIN_S2.md): what the main window no longer reads from the core.
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _functions(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    return {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


class TestMainWindowWithoutGetConn(unittest.TestCase):
    """ R63 step 1: get_conn() read the live connections of the handler; nothing in gui/ called it """

    def test_gone(self):
        names = _functions('gui', 'guiMain', 'guiMain.py')
        self.assertNotIn('get_conn', names)
        self.assertIn('get_ch_var', names)


if __name__ == '__main__':
    unittest.main()
