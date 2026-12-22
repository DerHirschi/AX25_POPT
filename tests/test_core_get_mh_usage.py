"""R41 error class: PoPTCore.get_MH is a PROPERTY (core/popt_core.py), gui/guiMain's get_MH() a METHOD. Calling the
property (core.get_MH()) raises TypeError ('MH' is not callable), often swallowed by a try; getattr(core, 'get_MH')
followed by a callable() check never finds it. New code uses get_mh() (method on PoPTCore; DEV-GUI adds it to
guiMain).

The check walks the AST of every tracked .py file outside tests/ and compares each use of get_MH with lists:
- CALL_OK: files whose x.get_MH() calls go to guiMain (the method);
- STR_OK: files that take getattr(x, 'get_MH') right for the property (or for both forms);
- KNOWN_WRONG: found in R41, with the owner and the fix commit. The fixes come on other branches, so a fixed
  entry passes (fewer uses than listed); only MORE uses than listed fail. Remove an entry once its fix is in.
A new x.get_MH() call or 'get_MH' string elsewhere fails: use get_mh(), or check the target and add it here.
Using the property without a call (core.get_MH) is the old form and stays allowed."""
import ast
import os
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CALL_OK = {                                    # receiver is gui/guiMain (get_MH() method)
    'gui/UserDB/guiUserDB_connHistory.py',      # user_db_gui.gui_popt_root = the main window
    'gui/plots/guiLiveConnPath.py',             # gui_root_cl = the main window
}
STR_OK = {
    'ax25/ax25_l3/ax25Digi.py',                 # getattr(..., 'get_MH') -> the MH, then its lookup
    'core/routing/engine.py',                   # getattr(self.popt, 'get_MH') -> the MH
    'prp/prp_admin/cfg_apply.py',               # _service(): attr() if callable(attr) else attr
    'gui/plots/statistic/window.py',            # getattr(PoPTCore, 'get_MH') -> the MH
    'core/notify/__init__.py',                  # create_notify takes property or method (7b9c49f5)
    # the owners' fixes look up get_mh() first, else 'get_MH' as property or method:
    'core/routing/link_manager.py',             # DEV-NetRom 216f516f, _mh_list()
    'gui/dama/window.py',                       # DEV-GUI 83fe764c, mh_list()
    'bbs/bbs_main.py',                          # DEV-BBS 12f0e3c2
    'cli/cli_commands/cli_cmd_dama.py',         # DEV-CLI 7c534a8b
    'web/sys_facade.py',                        # DEV-Web 91aed65c
}
KNOWN_WRONG = {                                 # file: (calls, strings), owner - remove once the fix is in
    'cli/cli_commands/cli_cmd_dama.py':  ((1, 0), 'DEV-CLI 7c534a8b'),     # self._popt_handler.get_MH()
    'core/routing/link_manager.py':      ((1, 0), 'DEV-NetRom 216f516f'),  # self.e.popt.get_MH() in a try
    'gui/dama/window.py':                ((1, 0), 'DEV-GUI'),              # self._ph.get_MH() (PoPTCore)
    'bbs/bbs_main.py':                   ((0, 1), 'DEV-BBS 12f0e3c2'),     # getattr + callable(): never the MH
    'web/sys_facade.py':                 ((0, 2), 'DEV-Web'),              # _get(): callable() -> LookupError
}


def _uses():
    """ {file: [calls, strings]} of get_MH outside tests/ """
    out = subprocess.run(['git', 'ls-files', '*.py'], cwd=ROOT, capture_output=True, text=True)
    files = out.stdout.split() if out.returncode == 0 else []
    if not files:                                   # copy without .git
        for base, dirs, names in os.walk(ROOT):
            dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('tests', 'data', '__pycache__')]
            files += [os.path.relpath(os.path.join(base, n), ROOT) for n in names if n.endswith('.py')]
    found = {}
    for rel in files:
        rel = rel.replace(os.sep, '/')
        if rel.startswith('tests/'):
            continue
        try:
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                src = f.read()
        except OSError:
            continue
        if 'get_MH' not in src:
            continue
        tree = ast.parse(src)
        calls = strs = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'get_MH':
                calls += 1
            elif isinstance(node, ast.Constant) and node.value == 'get_MH':
                strs += 1
        if calls or strs:
            found[rel] = [calls, strs]
    return found


class TestGetMhUsage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.uses = _uses()

    def test_popt_core_forms(self):
        from core.popt_core import PoPTCore
        self.assertIsInstance(vars(PoPTCore)['get_MH'], property)
        self.assertTrue(callable(vars(PoPTCore)['get_mh']))
        core = PoPTCore.__new__(PoPTCore)
        core._mh = mh = object()
        self.assertIs(core.get_MH, mh)
        self.assertIs(core.get_mh(), mh)

    def test_found_something(self):
        self.assertTrue(self.uses, 'no get_MH found: the scan is broken')

    def test_no_new_wrong_use(self):
        bad = []
        for rel, (calls, strs) in sorted(self.uses.items()):
            if rel in KNOWN_WRONG:
                continue                        # test_known_wrong_not_more
            if calls and rel not in CALL_OK:
                bad.append(f'{rel}: {calls}x .get_MH() - PoPTCore.get_MH is a property, use get_mh()')
            if strs and rel not in STR_OK:
                bad.append(f"{rel}: {strs}x 'get_MH' as a name - check the form or use get_mh()")
        self.assertEqual(bad, [])

    def test_known_wrong_not_more(self):
        """ a listed file may lose its wrong uses (fixed on the owner's branch), never get more """
        more = []
        for rel, (want, owner) in sorted(KNOWN_WRONG.items()):
            have = tuple(self.uses.get(rel, (0, 0)))
            if have[0] > want[0] or (have[1] > want[1] and rel not in STR_OK):
                more.append(f'{rel} ({owner}): now {have}, listed {want} - new wrong use of get_MH')
        self.assertEqual(more, [])


if __name__ == '__main__':
    unittest.main()
