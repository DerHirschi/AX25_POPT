"""Rule: the mouse wheel goes through gui/gui_classes/guiCL_wheel.py only (user bug R38).

bind_all()/unbind_all() for wheel events anywhere else replace or remove the wheel of every window (an inner
list's <Leave> left the page around it dead; two handlers scrolled two areas at once). Scroll areas register
with guiCL_wheel.register(widget, scroll) instead; a list that binds the wheel on its own widgets is fine.
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED = {os.path.join('gui', 'gui_classes', 'guiCL_wheel.py')}
CALLS = {'bind_all', 'unbind_all', 'bind_all_owned'}
WHEEL = ('MouseWheel', 'Button-4', 'Button-5')


def wheel_bind_all_calls(path: str, source: str) -> list:
    """ [(line, call)] of bind_all-like calls for wheel events; a sequence given by a name counts when the file
    mentions wheel events at all (loops over ('<MouseWheel>', '<Button-4>', ...)) """
    found = []
    mentions_wheel = any(w in source for w in WHEEL)
    for node in ast.walk(ast.parse(source, path)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', '')
        if name not in CALLS:
            continue
        args = list(node.args)
        if name == 'bind_all_owned':
            args = args[1:]             # bind_all_owned(owner, seq, fnc)
        seq = args[0] if args else None
        if isinstance(seq, ast.Constant) and isinstance(seq.value, str):
            if any(w in seq.value for w in WHEEL):
                found.append((node.lineno, name))
        elif seq is not None and mentions_wheel:
            found.append((node.lineno, name))
    return found


class TestWheelRule(unittest.TestCase):
    def test_no_wheel_bind_all_outside_guiCL_wheel(self):
        bad = []
        for folder, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
            for fname in files:
                if not fname.endswith('.py'):
                    continue
                path = os.path.join(folder, fname)
                rel = os.path.relpath(path, ROOT)
                if rel in ALLOWED:
                    continue
                with open(path, encoding='utf-8') as fh:
                    source = fh.read()
                bad += [f'{rel}:{line} {call}' for line, call in wheel_bind_all_calls(path, source)]
        self.assertEqual(bad, [], 'wheel through guiCL_wheel.register(), not bind_all/unbind_all')

    def test_the_check_finds_the_old_patterns(self):
        old = ("for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):\n"
               "    self.unbind_all(seq)\n"
               "self.bind_all('<Button-4>', lambda _e: self._scroll(-1))\n"
               "canvas.bind_all(\"<MouseWheel>\", f)\n"
               "bind_all_owned(canvas, '<Button-5>', wheel)\n"
               "w.bind_all('<Control-q>', f)\n")
        self.assertEqual(sorted(line for line, _c in wheel_bind_all_calls('x.py', old)), [2, 3, 4, 5])

    def test_other_keys_without_wheel_are_fine(self):
        self.assertEqual(wheel_bind_all_calls('x.py', "w.bind_all('<Control-q>', f)\n"), [])


if __name__ == '__main__':
    unittest.main()
