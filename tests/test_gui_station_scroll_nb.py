"""GUI-2-154 / GUI-295: both notebooks of the station settings (one tab per station, the text tabs C-Text ...
WinSTOP) are a ScrollNotebook - too many tabs page with arrows instead of being cut (clam +10 %: 5 px, live).
Source guard (no Tk): a plain ttk.Notebook there again is red; a renamed station relays the row."""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, 'gui', 'settings', 'guiStationSettings.py')


def notebook_calls():
    with open(PATH, encoding='utf-8') as fh:
        tree = ast.parse(fh.read(), PATH)
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and target.attr in ('_textTab', '_tabControl'):
                    f = node.value.func
                    out[target.attr] = f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', '')
    return out


class TestStationNotebooks(unittest.TestCase):
    def test_both_scroll(self):
        self.assertEqual(notebook_calls(), {'_textTab': 'ScrollNotebook', '_tabControl': 'ScrollNotebook'})

    def test_rename_relays_the_row(self):
        with open(PATH, encoding='utf-8') as fh:
            text = fh.read()
        at = text.index('self._tabControl.tab(self._tab_list.index(el), text=call)')
        self.assertIn('self._tabControl.relayout_soon()', text[at:at + 200])


if __name__ == '__main__':
    unittest.main()
