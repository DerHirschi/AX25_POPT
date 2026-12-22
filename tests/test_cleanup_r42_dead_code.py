""" R42 cleanup: methods/helpers without any caller (left over after R40/R41 reworks) were removed.
They must not come back by accident, and no code may still use them. """
import ast
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REMOVED = {
    'bbs/bbs_main.py': ('get_hold_msg_fm_BID', 'unhold_msg_by_BID'),      # R41: tab Hold uses bbs_hold
    'ax25/ax25_ports/mesh/text_bridge.py': ('sender_allowed',),          # R41 S6: callers use _refusal
    'fnc/file_fnc.py': ('check_file',),                                  # R40: old AX25Pipe gone
}


def _defined_names(path):
    with open(os.path.join(ROOT, path), encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    return {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}


class RemovedR42Test(unittest.TestCase):
    def test_not_defined_any_more(self):
        for path, names in REMOVED.items():
            defined = _defined_names(path)
            for name in names:
                self.assertNotIn(name, defined, f'{path}: {name}')

    def test_neighbours_stay(self):
        self.assertIn('get_trash_msg_fm_BID', _defined_names('bbs/bbs_main.py'))
        self.assertIn('_refusal', _defined_names('ax25/ax25_ports/mesh/text_bridge.py'))
        self.assertIn('get_bin_fm_file', _defined_names('fnc/file_fnc.py'))

    def test_no_code_refers_to_them(self):
        pattern = re.compile(r'\b(' + '|'.join(n for names in REMOVED.values() for n in names) + r')\b')
        me = os.path.abspath(__file__)
        hits = []
        for folder, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for name in files:
                path = os.path.join(folder, name)
                if not name.endswith('.py') or path == me:
                    continue
                with open(path, encoding='utf-8', errors='replace') as fh:
                    for nr, line in enumerate(fh, 1):
                        if pattern.search(line):
                            hits.append(f'{os.path.relpath(path, ROOT)}:{nr}')
        self.assertEqual([], hits)


if __name__ == '__main__':
    unittest.main()
