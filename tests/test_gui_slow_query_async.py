""" KOORDINATION>TESTWACHE-56: the GUI asks slow queries (query(..., slow=True), KOORDINATION>CORE-94) only over the
    asynchronous way. A slow query answers a synchronous client.query() with its job id - its answer comes later as
    job_done.result - so core_query() & co. hand the window an int instead of data (R54: the message center
    gui/msgcenter/port_model.py PortRead stayed empty).

    1. static: every call in gui/ that names a query by a fixed string is looked up in the REAL registry
       (core.ui_port.queries.QUERIES after areas.load(): the area modules of AREA_MODULES); a slow name must go
       through an asynchronous helper (ASYNC_CALLEES) or a helper that only asks for the name (NAME_ONLY).
       A slow name as a bare string elsewhere (a table of names, a default argument ...) counts as well: the
       test cannot see the way it takes - except a SLOW_TABLES table, which only marks names slow.
    2. runtime: ui_access.core_query() never hands a job id of a slow query to the window as if it were data -
       it answers None and logs an error (the guard of the synchronous way) """
import ast
import logging
import os
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI = os.path.join(ROOT, 'gui')

# gui/guiMain/ui_access.core_query_then and local aliases of it; ui_access.core_query_async (S3.4c: done follows
# in a later round, the Tk thread never waits - the V1 pager of mh.conn_hist_page, R69)
ASYNC_CALLEES = {'core_query_then', 'query_then', 'core_query_async'}
NAME_ONLY = {'has_query', 'login_offers'}           # asks only whether the name is registered / offered
# a table of names that only marks them slow - the way it takes is the asynchronous one (gui/security/core_link.py
# SLOW_QUERIES, TESTWACHE-140: for a core whose login sends no list of the slow ones)
SLOW_TABLES = {'SLOW_QUERIES'}
# GUI-301: a table window -> the query it needs, read only by login_offers (NAME_ONLY): never asked from there
# (gui/guiMain/guiMain_ToplevelManager.WINDOW_NEEDS, GUI-297). Only the constants in the assignment to it
NAME_TABLES = {'WINDOW_NEEDS'}


def _registry():
    """ the real registry: the core's own queries and those of the area modules """
    from core.ui_port import queries
    try:
        from core.ui_port import areas
    except ImportError:                             # facade before the area modules
        areas = None
    if areas is not None:
        with mock.patch.object(logging.getLogger('PoPT'), 'error'):   # a module that cannot load here
            areas.load()
    return queries.QUERIES


def _callee(node):
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ''


def _docstrings(tree):
    """ the string constants that are docstrings (module, class, function) """
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, 'body', [])
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], 'value', None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


def _slow_tables(tree):
    """ the string constants in an assignment to a SLOW_TABLES name (module or class level) """
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id in SLOW_TABLES | NAME_TABLES for t in targets) \
                    and node.value is not None:
                out.update(id(c) for c in ast.walk(node.value) if isinstance(c, ast.Constant))
    return out


def slow_uses(slow_names, root=GUI):
    """ [(path, line, name, callee or '')] of every use of a slow query name in root that does not go through
        ASYNC_CALLEES / NAME_ONLY; callee '' = a bare string outside a call """
    hits = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d != '__pycache__')
        for fname in sorted(files):
            if not fname.endswith('.py'):
                continue
            path = os.path.join(folder, fname)
            with open(path, encoding='utf-8', errors='replace') as fh:
                tree = ast.parse(fh.read(), path)
            docs = _docstrings(tree) | _slow_tables(tree)
            in_call = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for arg in list(node.args) + [k.value for k in node.keywords]:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            in_call[id(arg)] = _callee(node)
            rel = os.path.relpath(path, ROOT)
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                    continue
                if node.value not in slow_names or id(node) in docs:
                    continue
                callee = in_call.get(id(node), '')
                if callee in ASYNC_CALLEES or callee in NAME_ONLY:
                    continue
                hits.append((rel, node.lineno, node.value, callee))
    return sorted(hits)


class TestScanner(unittest.TestCase):
    """ the scanner itself, on a made-up folder """

    def test_finds_sync_and_bare_uses_only(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, 'win.py'), 'w', encoding='utf-8') as fh:
                fh.write('"""docstring names x.slow"""\n'
                         'def f(owner, ui):\n'
                         '    """ x.slow in a docstring """\n'
                         "    core_query(owner, 'x.slow')\n"
                         "    ui.query('x.slow', a=1)\n"
                         "    self._ask('x.slow')\n"
                         "    core_query_then(owner, 'x.slow', print)\n"
                         "    ui_access.core_query_then(owner, 'x.slow', print)\n"
                         "    has_query('x.slow')\n"
                         "    core_query(owner, 'x.fast')\n"
                         "    NAMES = {'list': 'x.slow'}\n"
                         "SLOW_QUERIES = frozenset(('x.slow',))\n"
                         "WINDOW_NEEDS = {'win': 'x.slow'}\n"
                         "login_offers('x.slow')\n"
                         "core_query(owner, 'x.slow')\n")
            hits = slow_uses({'x.slow'}, root=tmp)
        # GUI-301: the name table and login_offers pass, a real synchronous ask in the same file stays a hit
        self.assertEqual([(h[1], h[3]) for h in hits],
                         [(4, 'core_query'), (5, 'query'), (6, '_ask'), (11, ''), (15, 'core_query')])


class TestGuiAsksSlowQueriesAsync(unittest.TestCase):

    def test_registry_knows_slow_queries(self):
        slow = sorted(n for n, q in _registry().items() if getattr(q, 'slow', False))
        if not slow:
            self.skipTest('no slow query registered (facade before CORE-94)')
        self.assertTrue(all('.' in n for n in slow), slow)

    def test_no_synchronous_use_of_a_slow_query(self):
        slow = {n for n, q in _registry().items() if getattr(q, 'slow', False)}
        if not slow:
            self.skipTest('no slow query registered (facade before CORE-94)')
        hits = slow_uses(slow)
        self.assertEqual([], [f'{p}:{line} {name} ({callee or "bare string"})' for p, line, name, callee in hits],
                         'slow query asked synchronously: its answer is only the job id - use '
                         'ui_access.core_query_then (job_done.result)')


class TestCoreQueryGuard(unittest.TestCase):
    """ the runtime guard: core_query() of a slow name does not hand its job id to the window """

    def test_core_query_of_a_slow_query_is_none_and_logged(self):
        from core.ui_port.client import UiClient
        from gui.guiMain import ui_access
        slow = sorted(n for n, q in _registry().items() if getattr(q, 'slow', False))
        if not slow:
            self.skipTest('no slow query registered (facade before CORE-94)')
        client = mock.create_autospec(UiClient, instance=True)
        client.query.return_value = 7                   # what a slow query answers synchronously: its job id
        owner = mock.Mock(spec=['ui_client'])
        owner.ui_client = client
        with self.assertLogs('PoPT', level=logging.ERROR):
            value = ui_access.core_query(owner, slow[0])
        self.assertIsNone(value, f'{slow[0]}: core_query handed the job id to the window')


if __name__ == '__main__':
    unittest.main()
