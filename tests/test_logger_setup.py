import cli  # noqa: F401  (import order: avoids circular imports)
"""CONFIG-86 (R58): importing cfg.logger_config does nothing but define; setup_logging() opens the log files,
installs the handlers and the exception hooks. Every start path calls it before its first other PoPT import,
the core start and the GUI call it again as a safety net (no second handler).

Each start path runs in its own process with an empty working folder: the main log is written and holds the banner,
the system info and the earliest line of the config load ('Main CFG: Init'), the root logger has exactly one file
handler, a second call changes nothing, the exception hooks are set before the first thread.
Counter-checks: a bare import writes nothing and installs nothing; a start path with a PoPT import before the call
is found by the static check; a thread started without setup_logging sees the default hooks; without the flag a
second setup would double the handlers. Python >= 3.8, no Tk window."""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# start paths: file -> what runs there; they call setup_logging before every other PoPT import
START_PATHS = ('PoPT.py', 'setup_wizard/wguiSetup_app.py', 'mqtt_client/popt_mqtt_client.py')
# scripts with a __main__ block that are no start path, with the reason
NO_START_PATH = {
    'PoPT_core.py': 'runs PoPT.main_guarded: importing PoPT sets the logging up',
    'cfg/string_tab.py': 'developer helper that prints the string table, no log file wanted',
    'tools/meshtastic_probe.py': 'replaces cfg.logger_config by a plain logger (stand-alone probe)',
    'tools/popt_dbtool.py': 'sql_db only, does not load the PoPT logger',
    'tools/station_eval.py': 'reads log files, no PoPT import',
    'tools/exe_hiddenimports.py': 'build helper, no PoPT import',
    'core/routing/param_doc.py': 'developer generator (parameter doc), prints',
    'core/routing/tnb_import.py': 'developer preview of a .tnb import, prints',
    'gui/gui_classes/guiCL_status_icons.py': 'developer demo window of the status icons',
    'prp/prp_TestAPP/prp_Test.py': 'developer PRP simulator (owner DEV-PRP); WARNING and above go to stderr',
    'prp/prp_TestAPP/prp_TestAPP.py': 'developer PRP simulator window (owner DEV-PRP), as prp_Test.py',
    'prp/prp_dec_fnc.py': 'developer decoder check, prints',
}
OWN_FIRST = ('core.frozen_workdir', 'cfg.logger_config')      # allowed before the call (no logging, no PoPT state)
PROJECT = ('ax25', 'ax25aprs', 'bbs', 'cfg', 'classes', 'cli', 'core', 'fnc', 'gui', 'mqtt_client', 'poptGPIO',
           'prp', 'schedule', 'setup_wizard', 'sound', 'sql_db', 'UserDB', 'web')

PROBE = textwrap.dedent('''
    import json, logging, os, sys, threading
    ROOT, MODE, CODE = sys.argv[1:4]         # a start path below sets its own sys.argv
    sys.path.insert(0, ROOT)
    starts = []
    _start = threading.Thread.start
    def start(self, *a, **k):
        starts.append(getattr(threading.excepthook, '__qualname__', '') + '|' +
                      getattr(sys.excepthook, '__qualname__', ''))
        return _start(self, *a, **k)
    threading.Thread.start = start
    hooks0 = (sys.excepthook, threading.excepthook)
    out = {}
    try:
        exec(compile(CODE, 'run', 'exec'), {'__name__': '__probe__', 'ROOT': ROOT})
    except SystemExit:
        pass
    lc = sys.modules.get('cfg.logger_config')
    def files(lg):
        return sum(1 for h in lg.handlers if getattr(h, 'baseFilename', None))
    out['setup_app'] = getattr(lc, 'SETUP_APP', None)
    out['root_files'] = files(logging.getLogger())
    out['popt_streams'] = sum(1 for h in logging.getLogger('PoPT').handlers if type(h) is logging.StreamHandler)
    out['side'] = {n: len(logging.getLogger(n).handlers) for n in ('Logbook', 'BBS', 'PRP-Admin', 'CmdLog')}
    out['hooks_changed'] = (sys.excepthook, threading.excepthook) != hooks0
    out['starts'] = starts
    if lc is not None and MODE == 'again':
        out['again'] = lc.setup_logging('again')
        out['root_files_again'] = files(logging.getLogger())
        out['side_again'] = {n: len(logging.getLogger(n).handlers) for n in ('Logbook', 'BBS', 'PRP-Admin', 'CmdLog')}
    out['cwd'] = os.getcwd()
    print('PROBE' + json.dumps(out))
''')


def run_probe(code: str, cwd: str, again=True) -> dict:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    env.pop('POPT_LOG_LEVEL', None)
    res = subprocess.run([sys.executable, '-c', PROBE, ROOT, 'again' if again else '-', code], cwd=cwd, env=env,
                         capture_output=True, text=True, timeout=240)
    line = [ln for ln in res.stdout.splitlines() if ln.startswith('PROBE')]
    if not line:
        raise AssertionError(f'probe gave no result (rc={res.returncode}):\n{res.stderr[-3000:]}')
    return json.loads(line[-1][5:])


def main_logs(folder: str) -> list:
    logs = os.path.join(folder, 'data', 'logs')
    return sorted(os.path.join(logs, n) for n in (os.listdir(logs) if os.path.isdir(logs) else ())
                  if n.startswith('popt') and n.endswith('.log'))


def read(path: str) -> str:
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read()


class TempFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_logsetup_')
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def assert_set_up(self, out, folder, app, config_line=True):
        self.assertEqual(out['setup_app'], app)
        logs = main_logs(folder)
        self.assertEqual(len(logs), 1, logs)
        text = read(logs[0])
        self.assertIn('Version: ', text)                                   # banner
        self.assertIn('PoPT ', text)
        self.assertRegex(text, r'INFO .* PoPT .*PoPT .*, Python \d')       # system info
        if config_line:
            self.assertIn('Main CFG: Init', text)                          # earliest line of the config load
        self.assertEqual(out['root_files'], 1)
        self.assertLessEqual(out['popt_streams'], 1)
        self.assertEqual(out['side'], {'Logbook': out['side']['Logbook'], 'BBS': out['side']['BBS'],
                                       'PRP-Admin': out['side']['PRP-Admin'], 'CmdLog': 1})
        self.assertTrue(out['hooks_changed'])
        self.assertTrue(all(s.startswith('_install_exception_hooks.<locals>.thread_hook|') for s in out['starts']),
                        out['starts'])
        if 'again' in out:                                                 # a second call adds nothing
            self.assertIs(out['again'], False)
            self.assertEqual(out['root_files_again'], 1)
            self.assertEqual(out['side_again'], out['side'])


class BareImportTest(TempFolder):
    def test_import_does_nothing(self):
        out = run_probe('import cfg.logger_config as lc\nlc.apply_logging_cfg({"max_mb": 3})', self.tmp, again=False)
        self.assertEqual(out['setup_app'], '')
        self.assertEqual(os.listdir(self.tmp), [])                         # no data/, no log file
        self.assertEqual((out['root_files'], out['popt_streams'], out['hooks_changed']), (0, 0, False))
        self.assertEqual(out['side'], {'Logbook': 0, 'BBS': 0, 'PRP-Admin': 0, 'CmdLog': 0})

    def test_counter_check_setup_then_writes(self):
        code = ('import cfg.logger_config as lc\nlc.apply_logging_cfg({"max_mb": 3})\nlc.setup_logging("x")\n'
                'assert lc.main_log_handler.maxBytes == 3 * 1024 * 1024, lc.main_log_handler.maxBytes')
        out = run_probe(code, self.tmp)
        self.assert_set_up(out, self.tmp, 'x', config_line=False)

    def test_thread_without_setup_sees_default_hooks(self):
        """ counter-check of the hook detector below """
        out = run_probe('import threading, cfg.logger_config\nt = threading.Thread(target=int)\nt.start()\nt.join()',
                        self.tmp, again=False)
        self.assertEqual(len(out['starts']), 1)
        self.assertFalse(out['starts'][0].startswith('_install_exception_hooks'))


class StartPathsRunTest(TempFolder):
    def test_popt_script(self):
        """ python PoPT.py (GUI and --nogui take the same top): --help ends after the imports and the config load """
        code = ('import runpy, sys\nsys.argv = [ROOT + "/PoPT.py", "--help"]\n'
                'runpy.run_path(sys.argv[0], run_name="__main__")')
        out = run_probe(code, self.tmp)
        self.assert_set_up(out, self.tmp, 'popt')

    def test_popt_frozen_exe(self):
        """ the exe: enter_exe_folder changes into the exe's folder first, the logs go there """
        exe_dir = os.path.join(self.tmp, 'exe')
        os.makedirs(exe_dir)
        open(os.path.join(exe_dir, 'PoPT.exe'), 'wb').close()      # Python 3.8: platform.platform() reads it
        code = ('import runpy, sys\nsys.frozen = True\nsys.executable = %r\n'
                'sys.argv = [ROOT + "/PoPT.py", "--help"]\nrunpy.run_path(sys.argv[0], run_name="__main__")'
                % os.path.join(exe_dir, 'PoPT.exe'))
        out = run_probe(code, self.tmp)
        self.assertEqual(os.path.realpath(out['cwd']), os.path.realpath(exe_dir))
        self.assert_set_up(out, exe_dir, 'popt')
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'data')))  # not in the folder it was started from

    def test_popt_core_and_gui_modules_start_no_thread_before_the_hooks(self):
        code = ('import runpy, sys\nsys.argv = [ROOT + "/PoPT.py", "--help"]\n'
                'try:\n    runpy.run_path(sys.argv[0], run_name="__main__")\nexcept SystemExit:\n    pass\n'
                'import core.popt_core, gui.guiMain.guiMain')
        out = run_probe(code, self.tmp)
        self.assert_set_up(out, self.tmp, 'popt')

    def test_setup_wizard_alone(self):
        """ the wizard's own file up to its window (no Tk window in the test) """
        code = ('src = open(ROOT + "/setup_wizard/wguiSetup_app.py", encoding="utf-8").read()\n'
                'src = src.replace("\\n    SetupWizardAPP()", "\\n    pass")\n'
                'exec(compile(src, "wguiSetup_app.py", "exec"), {"__name__": "__main__"})')
        out = run_probe(code, self.tmp)
        self.assert_set_up(out, self.tmp, 'wizard')

    def test_tests_package(self):
        out = run_probe('import tests', self.tmp)
        self.assert_set_up(out, self.tmp, 'test', config_line=False)

    def test_counter_check_test_module_alone_sets_nothing_up(self):
        """ 'cd tests; python -m unittest <module>' does not load tests/__init__.py """
        out = run_probe('import sys\nsys.path.insert(0, ROOT + "/tests")\nimport log_assert, cfg.logger_config',
                        self.tmp, again=False)
        self.assertEqual(out['setup_app'], '')
        self.assertEqual(main_logs(self.tmp), [])


class SafetyNetTest(TempFolder):
    def test_core_restart_in_the_same_gui_adds_no_handler(self):
        """ PoPTCore.__init__ and the GUI call setup_logging again: no second handler (core restart, reinit) """
        code = ('import tests, logging\nimport cfg.logger_config as lc\nn = len(logging.getLogger().handlers)\n'
                'for app in ("core", "gui", "core"):\n    assert lc.setup_logging(app) is False\n'
                'assert len(logging.getLogger().handlers) == n')
        self.assert_set_up(run_probe(code, self.tmp), self.tmp, 'test', config_line=False)

    def test_counter_check_without_the_flag_it_would_double(self):
        code = ('import tests, logging\nimport cfg.logger_config as lc\nn = len(lc.LOG_BOOK.handlers)\n'
                'lc._st().setup_app = ""\nlc.setup_logging("x")\nassert len(lc.LOG_BOOK.handlers) == 2 * n, n')
        out = run_probe(code, self.tmp, again=False)
        self.assertEqual(out['setup_app'], 'x')                            # the probe ran through: doubled

    def test_core_and_gui_call_it(self):
        for rel, cls in (('core/popt_core.py', 'PoPTCore'), ('gui/guiMain/guiMain.py', 'PoPT_GUI_Main')):
            tree = ast.parse(read(os.path.join(ROOT, rel)))
            init = next(f for c in tree.body if isinstance(c, ast.ClassDef) and c.name == cls
                        for f in c.body if isinstance(f, ast.FunctionDef) and f.name == '__init__')
            first = [n for n in init.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))][0]
            self.assertIn('setup_logging', ast.dump(first), rel)


def first_offence(src: str):
    """ line of the first PoPT import before the setup_logging call at module level, None when the call comes first;
    'no call' when there is none """
    for node in ast.parse(src).body:
        if 'setup_logging' in ast.dump(node) and isinstance(node, (ast.Expr, ast.If)):
            return None
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module]
        for name in names:
            if name.split('.')[0] in PROJECT and name not in OWN_FIRST:
                return node.lineno
    return 'no call'


class StartPathsStaticTest(unittest.TestCase):
    def test_call_before_the_first_popt_import(self):
        for rel in START_PATHS:
            self.assertIsNone(first_offence(read(os.path.join(ROOT, rel))), rel)

    def test_counter_check_import_before_the_call(self):
        self.assertEqual(first_offence('import os\nfrom cfg.popt_config import POPT_CFG\n'
                                       'from cfg.logger_config import setup_logging\nsetup_logging()\n'), 2)
        self.assertEqual(first_offence('from cfg.logger_config import logger\n'), 'no call')

    def test_every_script_is_listed(self):
        """ a new script with __main__ and PoPT imports must be a start path or say why not """
        found = set()
        for top, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in ('tests', 'data', '.git', '__pycache__', 'doc', 'venv', '.venv')]
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(top, name)
                src = read(path)
                if '__main__' not in src:
                    continue
                tree = ast.parse(src)
                if not any(isinstance(n, ast.If) and '__main__' in ast.dump(n.test) for n in tree.body):
                    continue
                if self._imports_project(tree):
                    found.add(os.path.relpath(path, ROOT).replace(os.sep, '/'))
        self.assertEqual(sorted(found - set(START_PATHS) - set(NO_START_PATH)), [])
        self.assertEqual(sorted(set(START_PATHS) - found), [])

    @staticmethod
    def _imports_project(tree) -> bool:
        for node in tree.body:
            if isinstance(node, ast.Import) and any(a.name.split('.')[0] in PROJECT + ('PoPT',) for a in node.names):
                return True
            if isinstance(node, ast.ImportFrom) and node.module and not node.level and \
                    node.module.split('.')[0] in PROJECT + ('PoPT',):
                return True
        return False


if __name__ == '__main__':
    unittest.main()
