"""
Testwache R73 (KOORDINATION, from Security/Web): structure guard. A validation with re.match / re.search (or a
compiled pattern's .match / .search) whose pattern ends with '$' lets a trailing '\\n' through; right is fullmatch
or \\Z. The guard scans every .py except tests/ and tools/exe (and data/) with the AST; the cases known in R72 are the baseline
(by file and pattern, not line), only NEW cases are red. A fixed case may leave the baseline (the stale check says
so).
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = ('tests', os.path.join('tools', 'exe'))     # KOORDINATION: every versioned .py except tests/ and tools/exe


_VERBOSE_FLAGS = ('X', 'VERBOSE')


def _strip_verbose(pat):
    """ re.X: blanks and '# ...' comments do not count; an escaped or classed '#' / blank is kept as text """
    out, i, in_class = [], 0, False
    while i < len(pat):
        ch = pat[i]
        if ch == '\\' and i + 1 < len(pat):
            out.append(pat[i:i + 2])
            i += 2
            continue
        if in_class:
            in_class = ch != ']'
        elif ch == '[':
            in_class = True
        elif ch.isspace():
            i += 1
            continue
        elif ch == '#':
            while i < len(pat) and pat[i] != '\n':
                i += 1
            continue
        out.append(ch)
        i += 1
    return ''.join(out)


def ends_dollar(s, verbose=False):
    if verbose or s.startswith('(?x)'):
        s = _strip_verbose(s)
    return s.endswith('$') and not s.endswith('\\$')


def _is_verbose(node):
    """ re.X / re.VERBOSE in the flags (also in a | combination), positional or flags= """
    flags = list(node.args[1:2]) + [k.value for k in node.keywords if k.arg == 'flags']
    for f in flags:
        for sub in ast.walk(f):
            if isinstance(sub, ast.Attribute) and sub.attr in _VERBOSE_FLAGS:
                return True
    return False


def _fold(node, env):
    """ the pattern as text: literals (implicitly joined too), '+' of literals and module/class names bound to a
    folded text; an f-string or any other expression gives None (not judged) """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _fold(node.left, env), _fold(node.right, env)
        return None if left is None or right is None else left + right
    if isinstance(node, ast.Name):
        return env.get(node.id)
    return None


def scan_file(path):
    src = open(path, encoding='utf-8', errors='replace').read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    env = {}                         # names bound once to a foldable text (module and class level, in order)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            val = _fold(node.value, env)
            if val is not None:
                env[node.targets[0].id] = val
    out, compiled = [], {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            c = node.value
            f = c.func
            if isinstance(f, ast.Attribute) and f.attr == 'compile' and c.args:
                pat = _fold(c.args[0], env)
                if pat is not None and ends_dollar(pat, _is_verbose(c)):
                    for t in node.targets:
                        name = t.id if isinstance(t, ast.Name) else getattr(t, 'attr', None)
                        if name:
                            compiled[name] = (node.lineno, pat)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        f = node.func
        if f.attr in ('match', 'search') and isinstance(f.value, ast.Name) and f.value.id == 're' and node.args:
            a = node.args[0]
            pat = _fold(a, env)
            if isinstance(a, ast.Name) and a.id in compiled:
                out.append((node.lineno, f're.{f.attr}(<{a.id}>)', compiled[a.id][1]))
            elif pat is not None and ends_dollar(pat, _is_verbose(type('C', (), {'args': node.args[1:],
                                                                                'keywords': node.keywords})())):
                out.append((node.lineno, f're.{f.attr}', pat))
        elif f.attr in ('match', 'search'):
            base = f.value
            name = base.id if isinstance(base, ast.Name) else getattr(base, 'attr', None)
            if name in compiled:
                out.append((node.lineno, f'{name}.{f.attr}', compiled[name][1]))
    return out


def scan():
    found = set()
    for dp, dn, fns in os.walk(ROOT):
        rel = os.path.relpath(dp, ROOT)
        dn[:] = [d for d in dn if not d.startswith('.') and d not in ('__pycache__', 'data')
                 and os.path.normpath(os.path.join(rel, d)) not in SKIP]
        for fn in fns:
            if fn.endswith('.py'):
                p = os.path.join(dp, fn)
                for _ln, _how, pat in scan_file(p):
                    found.add((os.path.relpath(p, ROOT).replace(os.sep, '/'), pat))
    return found


BASELINE = frozenset({
    ('cfg/converse_cfg.py', '^(?=.*[a-z])[a-z0-9.\\-]{4,9}$'),
    ('cfg/converse_cfg.py', '^(?=.{1,253}$)[a-z0-9]([a-z0-9\\-]{0,61}[a-z0-9])?(\\.[a-z0-9]([a-z0-9\\-]{0,61}[a-z0-9])?)*$'),
    ('cfg/converse_cfg.py', '^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$'),
    ('cfg/converse_cfg.py', '^[a-z0-9.\\-]{1,15}$'),
    ('cfg/converse_cfg.py', '^[a-z0-9]{1,15}$'),
    ('cfg/db_cfg.py', '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
    ('cfg/printer_cfg.py', '^[A-Za-z0-9_.-]*$'),
    ('cfg/printer_cfg.py', '^\\s*(?:[0-9A-Fa-f]{2}\\s*)+$'),
    ('games/lobby.py', '^[A-Z0-9]{3,6}(-([0-9]|1[0-5]))?$'),
})


class ReDollarGuard(unittest.TestCase):
    def test_no_new_match_with_dollar(self):
        new = sorted(scan() - BASELINE)
        self.assertEqual(new, [], "re.match/search with a pattern ending in '$': use fullmatch or \\Z")

    def test_baseline_not_stale(self):
        """ R73: strict - a fixed pair must leave the baseline in the same change """
        gone = sorted(BASELINE - scan())
        self.assertEqual(gone, [], 'fixed: take these pairs out of BASELINE (it stays strict)')

    def test_scanner_catches(self):
        """ counter-check: the scanner finds the patterns it is made for, and not fullmatch or \\Z """
        import tempfile
        src = ("import re\nA = re.compile(r'^[a-z]+$')\ndef f(x):\n    return A.match(x)\n"
               "def g(x):\n    return re.match(r'^[0-9]+$', x)\n"
               "B = re.compile(r'^[a-z]+\\Z')\ndef h(x):\n    return B.match(x) or A.fullmatch(x)\n")
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as fh:
            fh.write(src)
        try:
            pats = sorted(p for _l, _h, p in scan_file(fh.name))
        finally:
            os.remove(fh.name)
        self.assertEqual(pats, ['^[0-9]+$', '^[a-z]+$'])

    def test_scanner_catches_joined_and_verbose(self):
        """ R73 (DEV-Direwolf rx_quality _LEVEL_RE): '+' with names, implicit joins, re.X with blanks/comments;
        an f-string is not judged; re.X with an escaped '\\$' or '$' in a class is no case """
        import tempfile
        src = ("import re\nP = r'[A-Z]+'\n"
               "A = re.compile(r'^(' + P + r') '\n               r'x$', re.ASCII)\n"
               "B = re.compile(r\"\"\"^ [a-z]+ $   # end\n  \"\"\", re.X)\n"
               "C = re.compile(r'^a$ ', re.VERBOSE | re.I)\n"
               "D = re.compile(r'^a\\$ ', re.X)\n"
               "E = re.compile(r'^a[$] ', re.X)\n"
               "F = re.compile(f'^{P}$')\n"
               "def f(x):\n    return A.match(x) or B.match(x) or C.search(x) or D.match(x) or E.match(x) or F.match(x)\n")
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as fh:
            fh.write(src)
        try:
            pats = sorted(p for _l, _h, p in scan_file(fh.name))
        finally:
            os.remove(fh.name)
        self.assertEqual(len(pats), 3, pats)
        self.assertIn('^([A-Z]+) x$', pats)


if __name__ == '__main__':
    unittest.main()
