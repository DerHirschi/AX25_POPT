import cli  # noqa: F401  (import order: avoids circular imports)
"""
P9 (gap audit R42 part 3, KOORDINATION>CONFIG-43): text files are UTF-8 on every system. open() without encoding
uses the locale, cp1252 on Windows (the exe is built there): UTF-8 station texts and beacon files read as garbage,
characters outside cp1252 stopped the save with UnicodeEncodeError.

Guard: no open()/io.open()/codecs.open()/os.fdopen() in text mode and no Path.read_text()/write_text() without
encoding in the code (tests excluded). Places of other owners that are reported and not fixed yet are in KNOWN
(file -> count); the list may only shrink. cfg/ and fnc/file_fnc.py are fixed here.
fnc/file_fnc: UTF-8 written, UTF-8 (with or without BOM) read, an old cp1252 file of an earlier PoPT on Windows
stays readable.
"""
import ast
import os
import unittest

from cfg import cfg_fnc
from cfg_tmpdir import TmpDataDirMixin
from fnc import file_fnc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {'.git', 'tests', 'data', '__pycache__', 'venv', '.venv', 'build', 'dist'}

# reported to the owners (P9, CONFIG>...): remove an entry when its place is fixed
KNOWN = {
    'automation/sensors.py': 1,                     # DEV-Plan-Automation (sysfs/1-wire, ASCII)
    'core/headless_status.py': 1,                   # DEV-Core
    'core/routing/ip/ip_kernel.py': 1,              # DEV-NetRom (/proc, ASCII)
    'poptGPIO/gpio_backend.py': 4,                  # DEV-GPIO (sysfs, ASCII)
    'poptGPIO/gpio_fnc.py': 1,                      # DEV-GPIO (sysfs, ASCII)
    'prp/prp_admin/prp_admin_modules/prpAdminMod_system.py': 2,     # DEV-PRP
    # reviewed: the text branch passes encoding (mode is a variable; binary branch without encoding)
    'cfg/log_files.py': 1,
}
_OPEN = {'open', 'io.open', 'codecs.open', 'os.fdopen'}


def _name(func) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id + '.' + func.attr
    return ''


def _modes(node):
    """ constant mode strings of the call; None if the mode is not a constant (or an if-else of constants) """
    mode = node.args[1] if len(node.args) > 1 else None
    for kw in node.keywords:
        if kw.arg == 'mode':
            mode = kw.value
    if mode is None:
        return ['r']
    if isinstance(mode, ast.IfExp):
        parts = (mode.body, mode.orelse)
    else:
        parts = (mode,)
    if all(isinstance(p, ast.Constant) and isinstance(p.value, str) for p in parts):
        return [p.value for p in parts]
    return None


def text_opens_without_encoding(source: str) -> list:
    """ line numbers of text mode opens without encoding """
    hits = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or any(kw.arg == 'encoding' for kw in node.keywords):
            continue
        name = _name(node.func)
        if isinstance(node.func, ast.Attribute) and node.func.attr in ('read_text', 'write_text'):
            if len(node.args) < (1 if node.func.attr == 'read_text' else 2):
                hits.append(node.lineno)
            continue
        if name not in _OPEN:
            continue
        modes = _modes(node)
        if modes is None or any('b' not in m for m in modes):
            hits.append(node.lineno)
    return hits


def scan(root=ROOT) -> dict:
    found = {}
    for directory, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith('.py'):
                path = os.path.join(directory, name)
                with open(path, encoding='utf-8') as file:
                    try:
                        hits = text_opens_without_encoding(file.read())
                    except SyntaxError:
                        continue
                if hits:
                    found[os.path.relpath(path, root).replace(os.sep, '/')] = hits
    return found


class GuardTest(unittest.TestCase):
    def test_no_new_text_open_without_encoding(self):
        found = scan()
        new = {path: lines for path, lines in found.items() if len(lines) > KNOWN.get(path, 0)}
        self.assertEqual(new, {}, 'text mode open without encoding (UTF-8 on every system, P9)')

    def test_known_list_only_shrinks(self):
        found = scan()
        stale = {path: count for path, count in KNOWN.items() if len(found.get(path, ())) < count}
        self.assertEqual(stale, {}, 'fixed: lower or remove the entry in KNOWN')

    def test_detector(self):
        self.assertEqual(text_opens_without_encoding("open(p)\nopen(p, 'w')\nopen(p, 'rb')\n"
                                                     "open(p, 'r', encoding='utf-8')\nos.fdopen(fd, m)\n"
                                                     "os.fdopen(fd, 'wb' if b else 'w')\nx.read_text()\n"
                                                     "x.read_text('utf-8')\nio.open(p, mode='rb')\n"), [1, 2, 5, 6, 7])


class TextFileTest(TmpDataDirMixin, unittest.TestCase):
    TEXT = 'Grüße € Ω – 73 de MD1ABC 🙂\nzweite Zeile\n'

    def test_utf8_round_trip(self):
        self.assertTrue(file_fnc.save_str_to_file('data/t.txt', self.TEXT))
        with open('data/t.txt', 'rb') as file:
            self.assertEqual(file.read().replace(b'\r\n', b'\n'), self.TEXT.encode('utf-8'))
        self.assertEqual(file_fnc.get_str_fm_file('data/t.txt'), self.TEXT)

    def test_old_cp1252_file_stays_readable(self):
        with open('data/old.txt', 'wb') as file:
            file.write(b'Gr\xfc\xdfe aus K\xf6ln, 5 \x80 \x84quoted\x93\n')       # cp1252
        self.assertEqual(file_fnc.get_str_fm_file('data/old.txt'), 'Grüße aus Köln, 5 € \u201equoted\u201c\n')

    def test_bom_dropped_and_missing_file(self):
        with open('data/bom.txt', 'wb') as file:
            file.write(b'\xef\xbb\xbfText')
        self.assertEqual(file_fnc.get_str_fm_file('data/bom.txt'), 'Text')
        self.assertIsNone(file_fnc.get_str_fm_file('data/none.txt'))

    def test_atomic_text_is_utf8(self):
        cfg_fnc.write_file_atomic('data/a.txt', lambda file: file.write('Ω'), binary=False)
        with open('data/a.txt', 'rb') as file:
            self.assertEqual(file.read(), 'Ω'.encode('utf-8'))


if __name__ == '__main__':
    unittest.main()
