import cli  # noqa: F401  (import order: avoids circular imports)
""" Lücken-Audit A11 / PRIO 166 B1 (KOORDINATION>CORE-234): a core-only install (requirements-core.txt, no
python3-tk on a headless Pi) has neither tkinter nor Pillow, matplotlib, networkx or tkintermapview. Every module
outside gui/ (and the GUI tools listed in GUI_TOOLS) must import without them; in a subprocess where they raise
ImportError. Before: fnc/aprs_icon_draw imported Pillow at the top, the web APRS map (ax25aprs/aprs_map.symbol_icon)
broke with it. Lazy imports inside functions are the other way: they are guarded by try (tested by the grep below).
Counter-check: with the top-level Pillow import back, test_every_core_module_imports is red (aprs_icon_draw). """
import os
import re
import subprocess
import sys
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCKED = ('tkinter', '_tkinter', 'PIL', 'matplotlib', 'networkx', 'tkintermapview')
SKIP_DIRS = ('gui', 'tests', 'doc', 'data', 'tools', 'build', 'dist', 'setup_wizard')
GUI_TOOLS = ('fnc.gui_fnc', 'prp.prp_TestAPP.prp_TestAPP')      # Tk helpers / a Tk test program, never in the core

_SCRIPT = textwrap.dedent('''
    import importlib, importlib.abc, os, sys
    BLOCKED, SKIP, ROOT = {blocked!r}, {skip!r}, {root!r}
    class Blocker(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name.split('.')[0] in BLOCKED:
                raise ImportError('core-only: no ' + name)
            return None
    sys.meta_path.insert(0, Blocker())
    sys.path.insert(0, ROOT)
    os.chdir(ROOT)
    import cli  # noqa
    for d, dirs, files in os.walk(ROOT):
        rel = os.path.relpath(d, ROOT)
        if rel != '.' and rel.split(os.sep)[0] in SKIP:
            dirs[:] = []
            continue
        dirs[:] = sorted(x for x in dirs if not x.startswith(('.', '_')))
        if rel == '.':
            continue
        for f in sorted(files):
            if not f.endswith('.py'):
                continue
            mod = (rel.replace(os.sep, '.') + '.' + f[:-3]).replace('.__init__', '')
            try:
                importlib.import_module(mod)
            except ImportError as ex:
                if 'core-only: no ' in str(ex):
                    print('BAD', mod, ex)
            except BaseException:       # other start-up needs of a module are not this test's business
                pass
    from ax25aprs.aprs_map import symbol_icon
    print('ICON', symbol_icon(('/', '>')), symbol_icon(('5', '#')))
''')


class TestCoreOnly(unittest.TestCase):
    def test_every_core_module_imports(self):
        script = _SCRIPT.format(blocked=BLOCKED, skip=SKIP_DIRS, root=ROOT)
        out = subprocess.run([sys.executable, '-c', script], cwd=ROOT, capture_output=True, text=True,
                             timeout=600)
        bad = [ln for ln in out.stdout.splitlines() if ln.startswith('BAD ')
               and ln.split()[1] not in GUI_TOOLS]
        self.assertEqual(bad, [], out.stderr[-2000:])
        icon = [ln for ln in out.stdout.splitlines() if ln.startswith('ICON ')]
        self.assertEqual(len(icon), 1, out.stderr[-2000:])
        self.assertIn("'0-", icon[0])               # the web map's symbol names work without Pillow

    def test_lazy_gui_imports_are_guarded(self):
        """ an import of a blocked library inside a function outside gui/ stands in a try block """
        pat = re.compile(r'^(\s+)(import|from) (tkinter|PIL|matplotlib|networkx|tkintermapview)\b')
        found = []
        for d, dirs, files in os.walk(ROOT):
            rel = os.path.relpath(d, ROOT)
            if rel != '.' and rel.split(os.sep)[0] in SKIP_DIRS + ('prp',):
                dirs[:] = []
                continue
            dirs[:] = [x for x in dirs if not x.startswith(('.', '_'))]
            for f in files:
                if not f.endswith('.py'):
                    continue
                path = os.path.join(d, f)
                with open(path, encoding='utf-8', errors='replace') as fh:
                    lines = fh.read().splitlines()
                for i, ln in enumerate(lines):
                    m = pat.match(ln)
                    if not m:
                        continue
                    indent = len(m.group(1))
                    guarded = any(re.match(r'\s*try:\s*$', prev) and len(prev) - len(prev.lstrip()) < indent
                                  for prev in lines[max(0, i - 6):i])
                    if not guarded:
                        found.append(f'{os.path.relpath(path, ROOT)}:{i + 1}')
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
