"""
B34 T1 (lücken-audit group B, PRIO 166 sketch DEV-Plan-Headless/berichte/SKIZZE_R80_P166_PAKETE_TRENNEN.md §1.3 and
T1, user 29.12.: before the release): the core chain never imports gui/, tkinter, PIL, matplotlib, networkx or
tkintermapview - neither at module level nor lazily inside a function.

Static: an AST walk from core.popt_core and core.headless over every import of the repo's modules (module level
and in functions), relative imports resolved; `from gui import X` counts as gui.X (not gui/__init__ with its
__getattr__). Allowed are only
  (a) an import of a forbidden package inside try/except ImportError (optional: the core goes on without it), and
  (b) the places in KNOWN, which only shrink (B1, DEV-Core / DEV-BBS / DEV-APRS move them out).
What the static walk cannot see (importlib, __import__) the runtime test T2 measures. Tk-free, < 2 s.
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOTS = ('core.popt_core', 'core.headless')
FORBIDDEN = ('gui', 'tkinter', '_tkinter', 'PIL', 'matplotlib', 'networkx', 'tkintermapview')
# (file, imported module) still on the core chain - only shrinks (B1)
KNOWN = {
    ('bbs/mail_server/maildrop.py', 'gui.bbs_gui.bbs_MSGcenter_gui.msg_charset'):
        'B1 (DEV-BBS): msg_charset to bbs/, gui re-exports',
    ('fnc/aprs_icon_draw.py', 'PIL'):
        'B1 (DEV-APRS): ax25aprs/aprs_map.py:52 needs only icon_file_name/normalize_key - to a module without PIL',
}


def module_file(name: str):
    path = os.path.join(ROOT, *name.split('.'))
    for cand in (path + '.py', os.path.join(path, '__init__.py')):
        if os.path.isfile(cand):
            return cand
    return None


def _optional(parents) -> bool:
    """ the import sits in a try whose handlers take ImportError (also as Exception or a bare except) """
    for node in parents:
        if isinstance(node, ast.Try):
            for handler in node.handlers:
                if handler.type is None:
                    return True
                types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
                if any(isinstance(t, ast.Name) and t.id in ('ImportError', 'ModuleNotFoundError', 'Exception',
                                                            'BaseException') for t in types):
                    return True
    return False


def imports(path: str, name: str) -> list:
    """ [(imported module, line, optional)] of one file, module level and lazy """
    with open(path, encoding='utf-8') as fh:
        tree = ast.parse(fh.read(), path)
    package = name.split('.') if path.endswith('__init__.py') else name.split('.')[:-1]
    out = []

    def walk(node, parents):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Import):
                out.extend((a.name, child.lineno, _optional(parents)) for a in child.names)
            elif isinstance(child, ast.ImportFrom):
                base = child.module or ''
                if child.level:
                    base = '.'.join(package[:len(package) - child.level + 1] + ([base] if base else []))
                for alias in child.names:
                    full = f'{base}.{alias.name}'
                    # 'from pkg import mod' imports pkg.mod; 'from mod import name' imports mod
                    sub = full if module_file(full) or base.split('.')[0] in FORBIDDEN else base
                    if base.split('.')[0] in FORBIDDEN and not module_file(full):
                        sub = full if base == 'gui' else base
                    out.append((sub, child.lineno, _optional(parents)))
            walk(child, parents + [child])
    walk(tree, [])
    return out


def scan():
    """ ({(file, forbidden module): first line}, number of core modules, {module: importer}) """
    seen, todo, hits, via = set(), list(ROOTS), {}, {}
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        path = module_file(name)
        if not path:
            continue
        rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
        for target, line, optional in imports(path, name):
            if target.split('.')[0] in FORBIDDEN:
                if not optional:
                    key = (rel, target.rsplit('.', 1)[0] if module_file(target.rsplit('.', 1)[0]) and
                           not module_file(target) and target.startswith('gui.') else target)
                    hits.setdefault(key, line)
                continue
            for cand in (target, target.rsplit('.', 1)[0]):
                if module_file(cand):
                    via.setdefault(cand, f'{rel}:{line}')
                    todo.append(cand)
                    break
    return hits, len(seen), via


class TestCoreChainWithoutGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hits, cls.count, cls.via = scan()

    def test_the_walk_covers_the_core(self):
        self.assertGreater(self.count, 500, 'the walk found too few modules - is ROOTS still right?')
        for name in ('core.popt_core', 'bbs.bbs_main', 'ax25aprs.aprs_station', 'core.ui_port.queries'):
            with self.subTest(name=name):
                self.assertTrue(name in self.via or name in ROOTS, name)

    def test_no_new_gui_import(self):
        new = {f'{f}:{line} {mod}' for (f, mod), line in self.hits.items() if (f, mod) not in KNOWN}
        self.assertEqual(set(), new, 'the core chain reaches a GUI package (move it out of the core, or make an '
                                     'optional package try/except ImportError)')

    def test_known_only_shrinks(self):
        gone = sorted(k for k in KNOWN if k not in self.hits)
        self.assertEqual([], gone, 'fixed - take it out of KNOWN (the list only shrinks)')

    def test_counter_sample(self):
        """ the walk sees a lazy gui import, a module-level PIL import and leaves a try/except ImportError alone """
        import tempfile
        src = ('import os\ntry:\n    import tkinter\nexcept ImportError:\n    tkinter = None\n'
               'try:\n    import matplotlib\nexcept ValueError:\n    pass\n'
               'from PIL import Image\n\ndef f():\n    from gui import rights_block_list\n'
               '    from gui.guiMain import guiMain\n')
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as fh:
            fh.write(src)
        try:
            found = {(mod, optional) for mod, _line, optional in imports(fh.name, 'x')}
        finally:
            os.unlink(fh.name)
        self.assertIn(('tkinter', True), found)
        self.assertIn(('matplotlib', False), found)           # a handler that does not take ImportError
        self.assertIn(('PIL', False), found)
        self.assertIn(('gui.rights_block_list', False), found)
        self.assertIn(('gui.guiMain.guiMain', False), found)


if __name__ == '__main__':
    unittest.main()
