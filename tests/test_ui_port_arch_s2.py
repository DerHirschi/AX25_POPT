"""
S2 architecture guard (Fern-GUI, SKIZZE_FERN_GUI §3.4/§7, DEV-Testwache with DEV-Core): direct core access in gui/,
counted per file and category, may only fall (ratchet). A new file with access, or a count above the baseline,
turns the test red; a count below the baseline also turns it red until the baseline is lowered with

    python3 -m tests.test_ui_port_arch_s2 --write-baseline      (only to LOWER it, never to accept a rise)

The scan parses every gui/**.py with ast (comments, docstrings and strings never count) and imports nothing from
PoPT. Categories (names looked up in gui/ on r53, 53ef6f5a5):

- 'get_PH_mainGUI': every use of the name get_PH_mainGUI (calls and references handed on as callback;
  `def get_PH_mainGUI` does not count). The main window's door to the live core handler.
- 'popt_handler': attribute access on the live core handler (PoPT/port handler): `<h>.<x>` and getattr(<h>, 'x')
  where <h> is one of the names used in gui/ for it - popt_handler, _popt_handler, port_handler, _port_handler,
  PORT_HANDLER - or a direct call get_PH_mainGUI() / get_popt_handler() / get_port_handler() / get_PH(), or a
  name the same file binds straight from such a call or name (ph = ...get_PH_mainGUI(); self._core = ...).
- 'get_conn': calls of get_conn(...) (live connection object, art E).
- 'USER_DB': uses of the global USER_DB (also under an import alias); the import line itself does not count.
- 'POPT_CFG_write': writing to the live config (art C), on POPT_CFG or an import alias: calls of methods named
  set_* / save_* / del_* / add_* / merge_* / reset_* / clear_* and request_save (the prefixes CfgMirror refuses,
  plus merge_into_right_level_tab from cfg_versions.WRITER_AREAS); assignment, augmented assignment or del on
  POPT_CFG[...] / POPT_CFG.<x> / POPT_CFG.<x>[...]; in-place mutators (update, append, pop, ...) on
  POPT_CFG.<x>[...] chains without a call in them. Reading (get_*, load_*, properties) does not count.
- 'buffers': the live core buffers the GUI drains or reads itself (art F, §2.1/§3.5 of the sketch):
  rx_tx_buf_guiData (QSO buffer of a connection), get_monitor_data (monitor buffer of the port handler),
  dualPort_monitor_buf (dual-port monitor of a port), ais_rx_buff / del_ais_rx_buff (APRS RX buffer of the AIS
  object, read and cleared by the APRS monitor). GUI-local lists (mon_buf, _port_mon_buf, tx_buff vars) and
  get_tx_buff_len (a number) do not count.

The way out is the facade: core/ui_port queries (client.query) for state, commands (client.call) for actions,
CfgMirror (cfg/cfg_mirror.py) + cfg.set for config, ui_port events/streams for buffers.

Limits (what the scan does not see): aliases across files or handed in as arguments under other names
(def f(core): core.get_all_ports()), aliases from a chain (ports = get_PH_mainGUI().get_all_ports(); ports[0].x),
local `cfg = POPT_CFG`, live objects fetched by other getters (get_all_connections(), get_all_ports() results),
writes through a reference taken by a getter (POPT_CFG.get_x()[k] = v; tests/test_cfg_mirror tampered() covers the
mirror), getattr with a non-constant name, setattr. Alias tracking is per file, not per scope.
"""
import ast
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, 'tests', 'ui_port_arch_s2_baseline.json')
SKIP_DIRS = {'__pycache__'}

CATEGORIES = ('get_PH_mainGUI', 'popt_handler', 'get_conn', 'USER_DB', 'POPT_CFG_write', 'buffers')
HANDLER_NAMES = frozenset(('popt_handler', '_popt_handler', 'port_handler', '_port_handler', 'PORT_HANDLER'))
HANDLER_GETTERS = frozenset(('get_PH_mainGUI', 'get_popt_handler', 'get_port_handler', 'get_PH'))
BUFFER_NAMES = frozenset(('rx_tx_buf_guiData', 'get_monitor_data', 'dualPort_monitor_buf',
                          'ais_rx_buff', 'del_ais_rx_buff'))
CFG_WRITE_PREFIXES = ('set_', 'save_', 'del_', 'add_', 'merge_', 'reset_', 'clear_')
CFG_WRITE_NAMES = frozenset(('request_save',))
MUTATORS = frozenset(('update', 'append', 'extend', 'insert', 'pop', 'popitem', 'remove', 'clear',
                      'setdefault', 'sort', 'reverse', 'add', 'discard'))

WAY = {
    'get_PH_mainGUI': "core/ui_port: client.query(...) for state, client.call(...) for actions",
    'popt_handler': "core/ui_port: client.query(...) (copies) or client.call(...) (command, job_done)",
    'get_conn': "core/ui_port: query 'channel'/'channels' (dict), chan.* commands",
    'USER_DB': "core/ui_port: userdb queries/commands",
    'POPT_CFG_write': "cfg/cfg_mirror.CfgMirror.set(area, value, version) = command cfg.set",
    'buffers': "core/ui_port events/streams with sequence numbers (sketch §3.5)",
}


def _getattr_name(node):
    """ getattr(obj, 'name'[, default]) -> (obj, 'name'), else None """
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'getattr'
            and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)):
        return node.args[0], node.args[1].value
    return None


def _attr(node):
    """ Attribute or getattr-call -> (receiver, name), else None """
    if isinstance(node, ast.Attribute):
        return node.value, node.attr
    return _getattr_name(node)


def _callee(node):
    """ name of the called function: f(), x.f(), getattr(x, 'f')() """
    if isinstance(node, ast.Name):
        return node.id
    a = _attr(node)
    return a[1] if a else None


class _Scanner(ast.NodeVisitor):

    def __init__(self, tree):
        self.counts = {}
        self._cfg = {'POPT_CFG'}
        self._udb = {'USER_DB'}
        self._names = set(HANDLER_NAMES)      # plain names bound to the handler
        self._self_attrs = set()              # self.<x> bound to the handler
        self._collect_aliases(tree)

    def _add(self, cat, n=1):
        self.counts[cat] = self.counts.get(cat, 0) + n

    def _collect_aliases(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if a.name == 'POPT_CFG':
                        self._cfg.add(a.asname or a.name)
                    elif a.name == 'USER_DB':
                        self._udb.add(a.asname or a.name)
        changed = True
        while changed:                        # ph = get_PH_mainGUI(); h2 = ph
            changed = False
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                    continue
                if not self._is_handler(node.value):
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name) and t.id not in self._names:
                        self._names.add(t.id)
                        changed = True
                    elif (isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == 'self'
                          and t.attr not in self._self_attrs and t.attr not in HANDLER_NAMES):
                        self._self_attrs.add(t.attr)
                        changed = True

    def _is_handler(self, node):
        if isinstance(node, ast.Name):
            return node.id in self._names
        if isinstance(node, ast.Call):
            return _callee(node.func) in HANDLER_GETTERS
        a = _attr(node)
        if a is None:
            return False
        recv, name = a
        if name in HANDLER_NAMES:
            return True
        return name in self._self_attrs and isinstance(recv, ast.Name) and recv.id == 'self'

    def _is_cfg(self, node):
        if isinstance(node, ast.Name):
            return node.id in self._cfg
        return isinstance(node, ast.Attribute) and node.attr == 'POPT_CFG'

    def _cfg_chain(self, node):
        """ POPT_CFG, POPT_CFG.x, POPT_CFG.x[k], POPT_CFG[k].y ... (no call in between) """
        while isinstance(node, (ast.Attribute, ast.Subscript)):
            if self._is_cfg(node):
                return True
            node = node.value
        return self._is_cfg(node)

    # --- visitors
    def visit_FunctionDef(self, node):
        self.generic_visit(node)
    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Name(self, node):
        if node.id == 'get_PH_mainGUI':
            self._add('get_PH_mainGUI')
        elif node.id in self._udb and isinstance(node.ctx, ast.Load):
            self._add('USER_DB')

    def _attr_access(self, recv, name):
        if name == 'get_PH_mainGUI':
            self._add('get_PH_mainGUI')
        elif name == 'USER_DB':
            self._add('USER_DB')
        if name in BUFFER_NAMES:
            self._add('buffers')
        if self._is_handler(recv):
            self._add('popt_handler')

    def visit_Attribute(self, node):
        self._attr_access(node.value, node.attr)
        self.generic_visit(node)

    def visit_Call(self, node):
        ga = _getattr_name(node)
        if ga is not None:
            self._attr_access(*ga)
        name = _callee(node.func)
        if name == 'get_conn':
            self._add('get_conn')
        a = _attr(node.func)
        if a is not None:
            recv, meth = a
            if self._is_cfg(recv) and (meth.startswith(CFG_WRITE_PREFIXES) or meth in CFG_WRITE_NAMES):
                self._add('POPT_CFG_write')
            elif meth in MUTATORS and not self._is_cfg(recv) and self._cfg_chain(recv):
                self._add('POPT_CFG_write')
        self.generic_visit(node)

    def _targets(self, targets):
        for t in targets:
            if isinstance(t, (ast.Tuple, ast.List)):
                self._targets(t.elts)
            elif isinstance(t, (ast.Attribute, ast.Subscript)) and self._cfg_chain(t):
                self._add('POPT_CFG_write')

    def visit_Assign(self, node):
        self._targets(node.targets)
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        self._targets([node.target])
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self._targets([node.target])
        self.generic_visit(node)

    def visit_Delete(self, node):
        self._targets(node.targets)
        self.generic_visit(node)


def scan_source(src: str, filename: str = '<src>') -> dict:
    """ {category: count} for one source text (categories with 0 left out) """
    tree = ast.parse(src, filename=filename)
    s = _Scanner(tree)
    s.visit(tree)
    return {k: v for k, v in sorted(s.counts.items()) if v}


def scan(root=ROOT) -> dict:
    """ {'gui/...py': {category: count}} over root/gui/**.py, files without access left out """
    found = {}
    gui = os.path.join(root, 'gui')
    for dirpath, dirnames, filenames in os.walk(gui):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            if not fn.endswith('.py'):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, root).replace(os.sep, '/')
            with open(path, encoding='utf-8', errors='replace') as f:
                counts = scan_source(f.read(), rel)
            if counts:
                found[rel] = counts
    return dict(sorted(found.items()))


def totals(found: dict) -> dict:
    tot = {c: 0 for c in CATEGORIES}
    for counts in found.values():
        for c, n in counts.items():
            tot[c] = tot.get(c, 0) + n
    return tot


def load_baseline(path=BASELINE) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_baseline(path=BASELINE, root=ROOT) -> dict:
    found = scan(root)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(found, f, indent=1, sort_keys=True)
        f.write('\n')
    return found


def rises(found: dict, base: dict) -> list:
    out = []
    for f, counts in sorted(found.items()):
        for c, n in sorted(counts.items()):
            old = base.get(f, {}).get(c, 0)
            if n > old:
                out.append("%s [%s] %d -> %d (way: %s)" % (f, c, old, n, WAY.get(c, 'core/ui_port')))
    return out


def stale(found: dict, base: dict) -> list:
    out = []
    for f, counts in sorted(base.items()):
        if f not in found and not os.path.exists(os.path.join(ROOT, f)):
            out.append("%s: file gone" % f)
            continue
        for c, n in sorted(counts.items()):
            new = found.get(f, {}).get(c, 0)
            if new < n:
                out.append("%s [%s] %d -> %d" % (f, c, n, new))
    return out


def _totals_text(found):
    return ', '.join('%s=%d' % kv for kv in totals(found).items())


class TestUiPortArchS2(unittest.TestCase):

    def setUp(self):
        self.found = scan()
        self.base = load_baseline()

    def test_no_count_rises(self):
        bad = rises(self.found, self.base)
        self.assertEqual(bad, [], "gui/ reaches into the core more often than the baseline allows (S2 guard, "
                                  "SKIZZE_FERN_GUI §3.4) - use the facade instead:\n  " + '\n  '.join(bad)
                         + "\ntotals now: " + _totals_text(self.found))

    def test_baseline_not_above_reality(self):
        bad = stale(self.found, self.base)
        self.assertEqual(bad, [], "access was removed, the ratchet must follow - Baseline senken: "
                                  "python3 -m tests.test_ui_port_arch_s2 --write-baseline\n  " + '\n  '.join(bad))

    def test_baseline_sorted_and_known_categories(self):
        self.assertEqual(list(self.base), sorted(self.base))
        for f, counts in self.base.items():
            self.assertTrue(set(counts) <= set(CATEGORIES), f)
            self.assertTrue(all(isinstance(n, int) and n > 0 for n in counts.values()), f)

    def test_total_reported(self):
        tot = totals(self.found)
        self.assertEqual(tuple(tot), CATEGORIES)
        base_tot = totals(self.base)
        for c in CATEGORIES:
            self.assertLessEqual(tot[c], base_tot[c], "totals now: %s / baseline: %s"
                                 % (_totals_text(self.found), _totals_text(self.base)))


class TestScanPatterns(unittest.TestCase):

    def _scan_file(self, src):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'gui', 'sub'))
            with open(os.path.join(tmp, 'gui', 'sub', 'x.py'), 'w', encoding='utf-8') as f:
                f.write(src)
            return scan(tmp).get('gui/sub/x.py', {})

    def test_scan_finds_known_patterns(self):
        src = '\n'.join((
            "from cfg.popt_config import POPT_CFG",
            "from cfg.popt_config import POPT_CFG as PC",
            "from UserDB.UserDBmain import USER_DB",
            "class W:",
            "    def __init__(self, root):",
            "        self._popt_handler = root.get_PH_mainGUI()",          # get_PH 1
            "        self._ph = root.get_popt_handler()",
            "    def run(self, conn):",
            "        self._popt_handler.get_all_ports()",                   # handler 1
            "        self._ph.port_manager.x = 1",                          # handler 2 (alias)
            "        ph = self._root.get_PH_mainGUI()",                     # get_PH 2
            "        ph.close_popt()",                                      # handler 3 (alias)
            "        getattr(self._popt_handler, 'connection_manager', None)",  # handler 4
            "        self._root.get_PH_mainGUI().api",                      # get_PH 3, handler 5
            "        c = self._root.get_conn()",                            # get_conn 1
            "        USER_DB.get_entry('MD1XYZ')",                          # USER_DB 1
            "        POPT_CFG.set_gpio_cfg({})",                            # write 1
            "        PC.save_MAIN_CFG_to_file()",                           # write 2 (alias)
            "        POPT_CFG.right_level_tab['a'] = {}",                   # write 3
            "        POPT_CFG.global_rights.update({})",                    # write 4
            "        del POPT_CFG.prp_cfg['x']",                            # write 5
            "        POPT_CFG.request_save()",                              # write 6
            "        conn.rx_tx_buf_guiData.buffer_read_all()",             # buffers 1
            "        self._port.dualPort_monitor_buf = []",                 # buffers 2
        ))
        self.assertEqual(self._scan_file(src), {
            'get_PH_mainGUI': 3, 'popt_handler': 5, 'get_conn': 1, 'USER_DB': 1, 'POPT_CFG_write': 6,
            'buffers': 2})

    def test_scan_ignores_counter_cases(self):
        src = '\n'.join((
            '"""get_PH_mainGUI() USER_DB POPT_CFG.set_x() self._popt_handler.y get_conn()"""',
            "from cfg.popt_config import POPT_CFG",
            "# self._popt_handler.get_all_ports(); POPT_CFG.set_gpio_cfg({}); get_conn()",
            "def get_PH_mainGUI(self):",
            "    return None",
            "def get_conn(self):",
            "    '''USER_DB.get_entry()'''",
            "    s = 'POPT_CFG.set_x() get_PH_mainGUI() rx_tx_buf_guiData'",
            "    a = POPT_CFG.get_port_CFGs()",
            "    b = POPT_CFG.load_guiPARM_main()",
            "    c = POPT_CFG.global_rights['x']",
            "    d = POPT_CFG.get_stat_CFGs()[0]",
            "    self._popt_handler = None",
            "    mon_buf = []; self._tx_buff_var = 1; conn.get_tx_buff_len",
            "    replace_StringVARS(port_handler=self.x)",
        ))
        self.assertEqual(self._scan_file(src), {})

    def test_new_file_is_red(self):
        found = {'gui/new.py': {'get_conn': 1}}
        bad = rises(found, {})
        self.assertEqual(len(bad), 1)
        self.assertIn('gui/new.py [get_conn] 0 -> 1', bad[0])
        self.assertIn('core/ui_port', bad[0])

    def test_lowered_count_needs_new_baseline(self):
        base = {'gui/guiMain/guiMain.py': {'popt_handler': 3}}
        self.assertEqual(stale({'gui/guiMain/guiMain.py': {'popt_handler': 2}}, base),
                         ['gui/guiMain/guiMain.py [popt_handler] 3 -> 2'])
        self.assertEqual(stale({}, {'gui/gone_for_good.py': {'USER_DB': 1}}), ['gui/gone_for_good.py: file gone'])


if __name__ == '__main__':
    if '--write-baseline' in sys.argv:
        res = write_baseline()
        print("%s: %d files, %s" % (os.path.relpath(BASELINE, ROOT), len(res), _totals_text(res)))
    else:
        unittest.main()
