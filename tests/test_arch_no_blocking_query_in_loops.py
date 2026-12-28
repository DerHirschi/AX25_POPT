"""
Arch test (KOORDINATION>TESTWACHE-122/124, audit DEV-Koordination/berichte/AUDIT_BLOCKIERENDE_ABFRAGEN_R79.md, after
PRIO 167: the routing network list asked userdb.locations once per row in the Tk thread - 17 s, over the remote GUI
refused every time): no blocking core query inside a loop in gui/.

Static (AST), no Tk. Counted as blocking: ui_access.core_query / core_query_why and aprs_ui.query / query_paged -
called directly, through a helper of the same file (self.x() / x() whose own body - not a nested def or lambda, those
are callbacks - asks blocking, also over further helpers), or through a method of a facade in gui/ whose name is
defined at most twice there. Inside a loop: the body of for / while and of comprehensions (not the iterable, it is
read once). Not blocking: core_query_then / core_query_async / aprs_ui.kept and other ways that do not wait.

RATCHET: ALLOWED holds the places open at the audit (key: file, function, what it calls - no line numbers, they
move). A new place fails the test: ask asynchronously (core_query_async / aprs_ui.kept / a mirror), once for all rows,
or ask before the loop. A place in ALLOWED that is gone fails too: take it out of the list - it only shrinks.
Not seen by this test: a blocking callable handed in as a parameter (e.g. mh_facade.conn_hist_seq(ask) - audit B1).
"""
import ast
import collections
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI = os.path.join(ROOT, 'gui')

DIRECT = {'core_query', 'core_query_why'}
ATTR = {('aprs_ui', 'query'), ('aprs_ui', 'query_paged')}
# facade names too general to follow across files (a dict's get, a widget's update ...)
GENERIC = {'get', 'query', 'run', 'call', 'update', 'set', 'items', 'values', 'keys', 'read', 'load', 'refresh',
           'show', 'close', 'fill', 'build', 'value', 'state', 'name', 'tasker', 'apply', 'save', 'check', 'open',
           'text', 'rows', 'data', 'page', 'list', '_ask', '_query', '_get', 'ask', 'get_entry'}

# audit R79 (AUDIT_BLOCKIERENDE_ABFRAGEN_R79.md): (file, function with the loop, what it calls) -> audit item
ALLOWED = {
    ('gui/guiNewConnWin.py', '__init__', '_stat_calls'): 'A2 ports per port',
    ('gui/guiMain/ui_streams_tk.py', '_read', 'core_query_why'): 'C paging',
    ('gui/guiMain/ui_streams_tk.py', 'qso_entries', '_read'): 'A3 qso per channel and round',
    ('gui/guiMain/frames/guiMain_MonTreeFrame.py', 'batch_lookups', 'core_query'): 'B5 userdb.distance per 200',
    ('gui/aprs/wx_stats_client.py', '_poll', '_ask_again'): 'B7',
    ('gui/aprs/wx_stats_client.py', 'stats_ready', '_ask_again'): 'B7',
    ('gui/aprs/guiAPRS_Monitor/guiAPRSmon.py', '_fill_round', '_rx_page'): 'C paging',
    ('gui/aprs/guiAPRS_Monitor/guiAPRSmon.py', '_fill_round', '_station_page'): 'C paging',
    ('gui/routing/routing_window.py', 'fetch_frames', 'core_query'): 'C paging',
    ('gui/routing/tab_network.py', '_drop_unlocated', '_location'): 'A1 P167',
    ('gui/routing/tab_network.py', '_fetch_places', 'core_query'): 'A1 P167',
    ('gui/routing/tab_network.py', '_fill_list', '_location'): 'A1 P167',
    ('gui/routing/tab_network.py', '_fill_list', '_locator'): 'A1 P167',
    ('gui/routing/tab_network.py', '_update_map', '_location'): 'A1 P167',
    ('gui/bbs_gui/guiBBS_fwd_q.py', '_read_conn_his', 'core_query'): 'C paging',
    ('gui/UserDB/userdb_access.py', '_pages', '_query'): 'C paging',
    ('gui/UserDB/userdb_access.py', 'symbols', 'core_query'): 'C',
    ('gui/guiMain/frames/guiMain_TabbedSideFrame.py', '_entry_selected', 'preset_ent'): 'once per double click',
    ('gui/prp/admin/admin_window.py', '_pull_monitor', 'mon_text_since'): 'C paging',
}


def _own_nodes(fn):
    """ the nodes of fn, without nested defs / lambdas / classes (they run later: callbacks) """
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        yield node
        stack.extend(c for c in ast.iter_child_nodes(node)
                     if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)))


def _direct(call):
    f = call.func
    if isinstance(f, ast.Name) and f.id in DIRECT:
        return f.id
    if isinstance(f, ast.Attribute):
        base = f.value.id if isinstance(f.value, ast.Name) else None
        if f.attr in DIRECT and base == 'ui_access':
            return f.attr
        if (base, f.attr) in ATTR:
            return f'{base}.{f.attr}'
    return None


def _local_callee(call):
    f = call.func
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in ('self', 'cls'):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return None


def _parse_all():
    trees = {}
    for folder, _dirs, files in os.walk(GUI):
        for name in files:
            if name.endswith('.py'):
                path = os.path.join(folder, name)
                with open(path, encoding='utf-8') as fh:
                    trees[os.path.relpath(path, ROOT).replace(os.sep, '/')] = ast.parse(fh.read(), path)
    return trees


def _blocking_fns(tree) -> set:
    """ names of the functions of one file that ask blocking (directly or over same-file helpers) """
    fns = collections.defaultdict(list)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fns[node.name].append(node)
    blocking = {name for name, defs in fns.items()
                if any(isinstance(n, ast.Call) and _direct(n) for fn in defs for n in _own_nodes(fn))}
    changed = True
    while changed:
        changed = False
        for name, defs in fns.items():
            if name in blocking:
                continue
            if any(isinstance(n, ast.Call) and _local_callee(n) in blocking - {name}
                   for fn in defs for n in _own_nodes(fn)):
                blocking.add(name)
                changed = True
    return blocking


class _LoopVisitor(ast.NodeVisitor):
    def __init__(self, local, facade):
        self.local, self.facade = local, facade
        self.loop, self.fn, self.hits = 0, [], []

    def visit_FunctionDef(self, node):
        saved, self.loop = self.loop, 0
        self.fn.append(node.name)
        self.generic_visit(node)
        self.fn.pop()
        self.loop = saved

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        saved, self.loop = self.loop, 0
        self.generic_visit(node)
        self.loop = saved

    def visit_While(self, node):
        self.loop += 1
        self.generic_visit(node)
        self.loop -= 1

    def visit_For(self, node):
        self.visit(node.iter)                   # read once
        self.visit(node.target)
        self.loop += 1
        for child in node.body + node.orelse:
            self.visit(child)
        self.loop -= 1

    visit_AsyncFor = visit_For

    def _comp(self, node):
        gens = node.generators
        self.visit(gens[0].iter)                # read once
        self.loop += 1
        for gen in gens:
            if gen is not gens[0]:
                self.visit(gen.iter)
            for cond in gen.ifs:
                self.visit(cond)
        for attr in ('elt', 'key', 'value'):
            if getattr(node, attr, None) is not None:
                self.visit(getattr(node, attr))
        self.loop -= 1

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _comp

    def visit_Call(self, node):
        if self.loop:
            fn = self.fn[-1] if self.fn else '<module>'
            what = _direct(node)
            if what is None:
                callee = _local_callee(node)
                if callee in self.local and callee != fn:
                    what = callee
                f = node.func
                if what is None and isinstance(f, ast.Attribute) and f.attr in self.facade and not (
                        isinstance(f.value, ast.Name) and f.value.id in ('self', 'cls')):
                    what = f.attr
            if what is not None:
                self.hits.append((fn, what, node.lineno))
        self.generic_visit(node)


def find_places() -> dict:
    """ {(file, function, callee): [lines]} of blocking queries inside loops in gui/ """
    trees = _parse_all()
    local = {path: _blocking_fns(tree) for path, tree in trees.items()}
    defined = collections.Counter(node.name for tree in trees.values() for node in ast.walk(tree)
                                  if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))
    facade = {name for names in local.values() for name in names
              if defined[name] <= 2 and name not in GENERIC and not name.startswith('__')}
    found = collections.defaultdict(list)
    for path, tree in trees.items():
        visitor = _LoopVisitor(local[path], facade)
        visitor.visit(tree)
        for fn, what, line in visitor.hits:
            found[(path, fn, what)].append(line)
    return dict(found)


class TestNoBlockingQueryInLoops(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = find_places()

    def test_no_new_place(self):
        new = {key: lines for key, lines in self.found.items() if key not in ALLOWED}
        self.assertEqual({}, new, 'a blocking core query inside a loop in the Tk thread (PRIO 167): ask before the '
                                  'loop, once for all rows, or asynchronously (core_query_async / aprs_ui.kept)')

    def test_list_only_shrinks(self):
        gone = sorted(key for key in ALLOWED if key not in self.found)
        self.assertEqual([], gone, 'fixed - take these out of ALLOWED (the list only shrinks)')

    def test_detects_the_pattern(self):
        """ counter-check: the P167 shape is seen, the iterable and a callback are not """
        src = ('from gui.guiMain.ui_access import core_query\n'
               'class W:\n'
               '    def _place(self, c):\n'
               '        return core_query(self, "userdb.locations", calls=[c])\n'
               '    def fill(self, rows):\n'
               '        for r in rows:\n'
               '            self._place(r)\n'
               '        for x in core_query(self, "ports") or []:\n'
               '            pass\n'
               '        for r in rows:\n'
               '            self.after(10, lambda: core_query(self, "ports"))\n'
               '        return [core_query(self, "userdb.entry", call=r) for r in rows]\n')
        tree = ast.parse(src)
        visitor = _LoopVisitor(_blocking_fns(tree), set())
        visitor.visit(tree)
        self.assertEqual([('fill', '_place', 7), ('fill', 'core_query', 12)], visitor.hits)


if __name__ == '__main__':
    unittest.main()
