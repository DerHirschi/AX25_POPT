"""Cleanup AP-6a: Main_CFG lock (DEV-Config K2).

* Every public Main_CFG method that writes into self._config carries @_locked (AST check, so
  new setters of later work packages are not forgotten). __init__, loading and migration are
  private and run before any other thread.
* dump_main_bytes() gives the same bytes as the former pickle.dump into the file.
* save_MAIN_CFG_to_file() writes a consistent snapshot while other threads change the config.
"""
import ast
import os
import pickle
import threading
import time
import unittest

from cfg_tmpdir import TmpDataDirMixin

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, 'cfg', 'popt_config.py')

# calls that change a dict/list in place
_MUTATING = {'pop', 'popitem', 'update', 'clear', 'setdefault', 'append', 'extend', 'insert', 'remove',
             'sort', 'reverse', '__setitem__', '__delitem__'}


def _is_config_based(node, aliases, ref_members=frozenset()) -> bool:
    """ True if node is self._config, a known alias, a member that hands out a reference into
    self._config (ref_members: property or getter without copy), or an item/.get() access of them. """
    while True:
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'self' \
                and (node.attr == '_config' or node.attr in ref_members):
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and isinstance(node.func.value, ast.Name) and node.func.value.id == 'self' \
                and node.func.attr in ref_members:
            return True
        if isinstance(node, ast.Name):
            return node.id in aliases
        if isinstance(node, ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ('get', 'setdefault', 'values', 'items', 'keys'):
            node = node.func.value
        else:
            return False


def _names(target):
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [n for elt in target.elts for n in _names(elt)]
    return []


def _aliases(func, nodes, ref_members) -> set:
    aliases = set()
    for _ in range(2):                  # second pass: aliases defined after first use in loops
        for n in nodes:
            if isinstance(n, ast.Assign) and _is_config_based(n.value, aliases, ref_members):
                for t in n.targets:
                    aliases.update(_names(t))
            elif isinstance(n, ast.For) and _is_config_based(n.iter, aliases, ref_members):
                aliases.update(_names(n.target))
    return aliases


def _sorted_nodes(func):
    return sorted((n for n in ast.walk(func) if hasattr(n, 'lineno')), key=lambda n: (n.lineno, n.col_offset))


def ref_members(cls) -> set:
    """ Methods/properties of cls that return a reference into self._config (no copy). """
    found = set()
    for _ in range(3):                  # getters may build on other getters
        for func in cls.body:
            if not isinstance(func, ast.FunctionDef):
                continue
            nodes = _sorted_nodes(func)
            aliases = _aliases(func, nodes, found)
            if any(isinstance(n, ast.Return) and n.value is not None
                   and _is_config_based(n.value, aliases, found) for n in nodes):
                found.add(func.name)
    return found


def config_writes(func, members=frozenset()) -> list:
    """ How func writes into self._config: [(line, kind)]. Follows simple aliases
    (d = self._config['x']; d['k'] = v) and for-loops over them. """
    nodes = _sorted_nodes(func)
    aliases = _aliases(func, nodes, members)
    writes = []
    for n in nodes:
        if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for t in targets:
                if isinstance(t, ast.Attribute) and t.attr == '_config':
                    writes.append((n.lineno, 'rebind'))
                elif isinstance(t, ast.Subscript) and _is_config_based(t.value, aliases, members):
                    writes.append((n.lineno, 'item'))
        elif isinstance(n, ast.Delete):
            if any(isinstance(t, ast.Subscript) and _is_config_based(t.value, aliases, members) for t in n.targets):
                writes.append((n.lineno, 'del'))
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and n.func.attr in _MUTATING and _is_config_based(n.func.value, aliases, members):
            writes.append((n.lineno, n.func.attr))
    return writes


def _main_cfg_class(tree):
    return next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Main_CFG')


def _decorators(func):
    return {getattr(d, 'id', getattr(d, 'attr', '')) for d in func.decorator_list}     # plain names, Python 3.8


class LockCoverageTest(unittest.TestCase):
    def setUp(self):
        with open(SRC, encoding='utf-8') as f:
            self.cls = _main_cfg_class(ast.parse(f.read()))

    def test_public_writers_are_locked(self):
        missing = []
        members = ref_members(self.cls)
        for func in self.cls.body:
            if not isinstance(func, ast.FunctionDef) or func.name.startswith('_'):
                continue
            if config_writes(func, members) and '_locked' not in _decorators(func):
                missing.append(f'{func.name} (line {func.lineno})')
        self.assertEqual(missing, [], 'Main_CFG methods that write self._config need @_locked')

    def test_checker_finds_alias_and_loop_writes(self):
        src = (
            'class Main_CFG:\n'
            '    def a(self):\n'
            '        d = self._config.get("x", {})\n'
            '        del d["k"]\n'
            '    def b(self):\n'
            '        for k, v in self._config["y"].items():\n'
            '            v["n"] = 1\n'
            '    def c(self):\n'
            '        self._config.setdefault("z", {}).update({})\n'
            '    def d(self):\n'
            '        return dict(self._config)\n'
            '    @property\n'
            '    def tab(self):\n'
            '        return self._config.get("t", {})\n'
            '    def e(self):\n'
            '        t = self.tab\n'
            '        t["x"] = []\n'
            '    def f(self):\n'
            '        self.d()["x"] = 1\n'
        )
        cls = _main_cfg_class(ast.parse(src))
        members = ref_members(cls)
        self.assertEqual(members, {'tab'})
        found = {f.name: bool(config_writes(f, members)) for f in cls.body}
        self.assertEqual(found, {'a': True, 'b': True, 'c': True, 'd': False, 'tab': False, 'e': True, 'f': False})


class DumpAndSaveTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        self.cfg = POPT_CFG
        self.saved = dict(POPT_CFG._config)

    def tearDown(self):
        self.cfg._config.clear()
        self.cfg._config.update(self.saved)
        super().tearDown()

    def test_lock_is_reentrant(self):
        self.assertIsInstance(self.cfg._cfg_lock, type(threading.RLock()))
        with self.cfg._cfg_lock:
            self.cfg.set_first_setup(True)          # locked setter inside the lock
        self.assertTrue(self.cfg.get_first_setup())

    def test_dump_main_bytes_like_former_file(self):
        data = dict(self.cfg._config)
        data['stat_cfgs'] = {}
        data['port_cfgs'] = {}
        self.assertEqual(self.cfg.dump_main_bytes(), pickle.dumps(data, 2))
        self.assertNotEqual(self.cfg._config.get('stat_cfgs'), None)     # live config untouched

    def test_save_writes_dump(self):
        from cfg.constant import CFG_MAIN_data_file
        self.cfg.save_MAIN_CFG_to_file()
        self.assertEqual(self.read_bytes('data/' + CFG_MAIN_data_file), self.cfg.dump_main_bytes())

    def test_save_while_other_thread_changes_config(self):
        # The other thread adds and removes entries inside a section (digi_cfg) while the main
        # thread saves: every file must load and no setter may fail. (Guard: the C pickler keeps
        # the GIL for plain data, so the old code rarely showed the race.)
        from cfg.constant import CFG_MAIN_data_file
        self.cfg.set_CFG_by_key('digi_cfg', {})
        self.cfg.set_CFG_by_key('test_ap6a', 1)
        stop = threading.Event()
        errors = []

        def writer():
            n = 0
            try:
                while not stop.is_set():
                    n += 1
                    call = f'MD{n % 400}XXX'
                    if not self.cfg.del_digi_CFG_fm_call(call):
                        self.cfg.set_digi_CFG_f_call(call, {'n': n})
                    time.sleep(0.0001)  # let the saving thread get the lock
            except Exception as ex:     # reported below
                errors.append(ex)

        thread = threading.Thread(target=writer, daemon=True)
        thread.start()
        try:
            for _ in range(20):
                self.cfg.save_MAIN_CFG_to_file()
                with open('data/' + CFG_MAIN_data_file, 'rb') as f:
                    loaded = pickle.load(f)
                self.assertTrue('test_ap6a' in loaded and 'digi_cfg' in loaded)
        finally:
            stop.set()
            thread.join(5)
        self.assertEqual(errors, [])

    def test_older_snapshot_never_replaces_newer(self):
        from cfg.constant import CFG_MAIN_data_file
        self.cfg.set_CFG_by_key('test_ap6a', 'old')
        old = self.cfg._dump_snapshot()
        self.cfg.set_CFG_by_key('test_ap6a', 'new')
        self.cfg.save_MAIN_CFG_to_file()
        self.assertFalse(self.cfg._write_snapshot(*old))       # older one is skipped
        with open('data/' + CFG_MAIN_data_file, 'rb') as f:
            self.assertEqual(pickle.load(f)['test_ap6a'], 'new')


if __name__ == '__main__':
    unittest.main()
