"""
Fern-GUI S2 ratchet, extension (KOORDINATION, proposal of DEV-GUI-2): handing the live config on also counts as
access. In gui/, POPT_CFG (or an import alias / a local name bound to it) as an argument of a call, or bound to an
attribute (self.cfg = POPT_CFG), gives the window direct access under another name - the counters of
tests/test_ui_port_arch_s2 ('POPT_CFG_read' / '_write') do not see what the window does with it later.

HANDED_ALLOWED: the known places of R67 (13 in 6 files), per file the exact count. Expires with R67: DEV-GUI-2
is rebuilding them on the config mirror; then the list is empty. The ratchet only goes down: a new place, or
one more in a listed file, fails; a listed file with fewer places fails too, until its entry is lowered.
Independent test of DEV-Testwache. AST only, no import of gui/.
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# file -> places (R67, 255c38828); expires with R67 (KOORDINATION): to be emptied by DEV-GUI-2's rebuild
# R67 end (DEV-GUI-2): empty. The one deliberate way left is not a handing on: gui/settings/cfg_write._local_mirror
# takes the POPT_CFG of the calling window module for tests and windows without any main window (a test puts its
# own Main_CFG there); in PoPT (a main window with a UiClient registered) it no longer writes a core area
# (tests/test_gui_cfg_write_no_core_way_r67.py). The 6 counts there were the old alias 'cfg' (2 of them a
# parameter of the same name).
HANDED_ALLOWED = {}


def _names(tree) -> set:
    """ POPT_CFG and every name bound to it: import aliases and plain assignments (cfg = POPT_CFG) """
    names = {'POPT_CFG'}
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    if a.name.split('.')[-1] == 'POPT_CFG' and a.asname and a.asname not in names:
                        names.add(a.asname)
                        changed = True
            elif isinstance(node, ast.Assign) and _is_cfg(node.value, names):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id not in names:
                        names.add(t.id)
                        changed = True
    return names


def _is_cfg(node, names) -> bool:
    return (isinstance(node, ast.Name) and node.id in names) or \
        (isinstance(node, ast.Attribute) and node.attr == 'POPT_CFG')


def handed(source: str) -> list:
    """ (line, kind) of every place the live config is handed on: 'arg' (call argument, also keyword and *x),
    'attr' (bound to an attribute, also in a tuple target or an annotated assignment) """
    tree = ast.parse(source)
    names = _names(tree)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for a in list(node.args) + [k.value for k in node.keywords]:
                a = a.value if isinstance(a, ast.Starred) else a
                if _is_cfg(a, names):
                    out.append((node.lineno, 'arg'))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and _is_cfg(node.value, names):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                elts = t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t]
                if any(isinstance(e, ast.Attribute) for e in elts):
                    out.append((node.lineno, 'attr'))
    return sorted(out)


def scan_gui() -> dict:
    found = {}
    for root, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
        for fn in files:
            if fn.endswith('.py'):
                path = os.path.join(root, fn)
                with open(path, encoding='utf-8') as f:
                    hits = handed(f.read())
                if hits:
                    found[os.path.relpath(path, ROOT).replace(os.sep, '/')] = hits
    return found


class TestCfgHandedOn(unittest.TestCase):
    def test_no_new_place(self):
        found = scan_gui()
        over = {f: hits for f, hits in found.items() if len(hits) > HANDED_ALLOWED.get(f, 0)}
        self.assertEqual(over, {}, 'POPT_CFG handed on in gui/ (argument / attribute): use the config mirror '
                                   '(ui_access.mirror_of(owner)) - places per file')

    def test_ratchet_goes_down(self):
        found = scan_gui()
        stale = {f: (n, len(found.get(f, ()))) for f, n in HANDED_ALLOWED.items() if len(found.get(f, ())) < n}
        self.assertEqual(stale, {}, 'fewer places than HANDED_ALLOWED: lower the entry (allowed, found)')


class TestScanner(unittest.TestCase):
    """ the scanner itself: each form counted, plain reads not """
    def n(self, src):
        return [k for _l, k in handed(src)]

    def test_forms(self):
        self.assertEqual(self.n('from cfg.popt_config import POPT_CFG\nWin(POPT_CFG)'), ['arg'])
        self.assertEqual(self.n('from cfg.popt_config import POPT_CFG as C\nWin(cfg=C)'), ['arg'])
        self.assertEqual(self.n('from cfg import popt_config\nWin(popt_config.POPT_CFG)'), ['arg'])
        self.assertEqual(self.n('from cfg.popt_config import POPT_CFG\nc = POPT_CFG\nd = c\nf(*[d])'), [])
        self.assertEqual(self.n('from cfg.popt_config import POPT_CFG\nc = POPT_CFG\nf(*c)'), ['arg'])
        self.assertEqual(self.n('from cfg.popt_config import POPT_CFG\nclass W:\n def __init__(s):\n'
                                '  s.cfg = POPT_CFG'), ['attr'])
        self.assertEqual(self.n('from cfg.popt_config import POPT_CFG\ns.a, s.b = POPT_CFG, 1'), [])
        self.assertEqual(self.n('from cfg.popt_config import POPT_CFG\ns.cfg: object = POPT_CFG'), ['attr'])

    def test_reads_do_not_count(self):
        self.assertEqual(self.n('from cfg.popt_config import POPT_CFG\nx = POPT_CFG.get_x()\nf(POPT_CFG.get_y())'),
                         [])


if __name__ == '__main__':
    unittest.main()
