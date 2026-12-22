"""Rule: a Tk widget subclass must not overwrite Tk's own attributes (DEV-GUI 21.12.).

PipeToolSettings (a tk.Toplevel) set self._root = <main window>; Tk calls self._root() inside many methods,
so they failed with "'...' object is not callable" (found by the fit report of the GUI smoke).
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TK_INTERNALS = {'_root', '_w', 'tk', '_name', 'children', 'widgetName', '_tclCommands',
                '_last_child_ids'}
WIDGET_BASES = {'Tk', 'Toplevel', 'Frame', 'LabelFrame', 'Labelframe', 'Canvas', 'Text', 'Label', 'Button',
                'Entry', 'Listbox', 'Notebook', 'Treeview', 'PanedWindow', 'Panedwindow', 'Scrollbar', 'Menu',
                'PoPTToplevel', 'ScrollFrame', 'Combobox', 'Checkbutton', 'Spinbox'}


def _is_widget_class(node: ast.ClassDef) -> bool:
    for base in node.bases:
        name = base.attr if isinstance(base, ast.Attribute) else getattr(base, 'id', '')
        if name in WIDGET_BASES:
            return True
    return False


def shadowed(source: str, path: str = 'x.py') -> list:
    """ [(line, class, attribute)] of self.<tk internal> = ... in widget subclasses """
    out = []
    for cls in ast.walk(ast.parse(source, path)):
        if not isinstance(cls, ast.ClassDef) or not _is_widget_class(cls):
            continue
        for node in ast.walk(cls):
            targets = node.targets if isinstance(node, ast.Assign) else \
                [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else []
            for t in targets:
                if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == 'self' \
                        and t.attr in TK_INTERNALS:
                    out.append((node.lineno, cls.name, t.attr))
    return out


class TestTkNames(unittest.TestCase):
    def test_no_widget_overwrites_tk_internals(self):
        bad = []
        for folder, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
            for fname in files:
                if fname.endswith('.py'):
                    path = os.path.join(folder, fname)
                    with open(path, encoding='utf-8') as fh:
                        bad += [f'{os.path.relpath(path, ROOT)}:{line} {cls}.{attr}'
                                for line, cls, attr in shadowed(fh.read(), path)]
        self.assertEqual(bad, [], 'Tk uses these names itself - pick another one (e.g. self._gui_main)')

    def test_the_check_finds_the_old_pipe_tool_pattern(self):
        src = ("import tkinter as tk\n"
               "class PipeToolSettings(tk.Toplevel):\n"
               "    def __init__(self, root):\n"
               "        self._root = root\n"
               "class Plain:\n"
               "    def __init__(self, w):\n"
               "        self._root = w\n")
        self.assertEqual(shadowed(src), [(4, 'PipeToolSettings', '_root')])


if __name__ == '__main__':
    unittest.main()
