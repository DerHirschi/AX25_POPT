"""
PRIO 166 (B2): requirements.txt (full) = requirements-core.txt + requirements-gui.txt, the core list holds no GUI
package and the GUI list no port package; every file says Python 3.8.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI_ONLY = ('matplotlib', 'networkx', 'pillow', 'tkintermapview')
CORE_ONLY = ('pyserial',)


def _lines(name, commented=False):
    with open(os.path.join(ROOT, name), encoding='utf-8') as f:
        out = []
        for ln in f:
            ln = ln.strip()
            if commented and ln.startswith('# ') and re.match(r'#\s*[A-Za-z][\w.-]*(>=|~=|==|<)', ln):
                out.append(ln[1:].strip())
            elif ln and not ln.startswith('#'):
                out.append(ln)
        return out


def _name(line):
    return re.split(r'[<>=~;\s]', line, 1)[0].lower()


class TestSplit(unittest.TestCase):
    def test_full_is_core_plus_gui(self):
        full = set(_lines('requirements.txt'))
        self.assertEqual(full, set(_lines('requirements-core.txt')) | set(_lines('requirements-gui.txt')))

    def test_optional_lines_kept(self):
        full = set(_lines('requirements.txt', commented=True))
        parts = set(_lines('requirements-core.txt', commented=True)) | set(_lines('requirements-gui.txt',
                                                                                  commented=True))
        self.assertEqual(full, parts)

    def test_core_has_no_gui_package(self):
        names = {_name(ln) for ln in _lines('requirements-core.txt')}
        self.assertFalse(names & set(GUI_ONLY), names)

    def test_gui_has_no_port_package(self):
        names = {_name(ln) for ln in _lines('requirements-gui.txt')}
        self.assertFalse(names & set(CORE_ONLY), names)

    def test_core_needs(self):
        names = {_name(ln) for ln in _lines('requirements-core.txt')}
        self.assertEqual(names, {'pyserial', 'aprslib', 'requests'})

    def test_python_38_header(self):
        for name in ('requirements.txt', 'requirements-core.txt', 'requirements-gui.txt'):
            with open(os.path.join(ROOT, name), encoding='utf-8') as f:
                self.assertIn('Python 3.8 or higher', f.read(600), name)


if __name__ == '__main__':
    unittest.main()
