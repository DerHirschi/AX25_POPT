import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" KOORDINATION>USERDB-77/78 (R59): UserDB.UserDBmain holds no state at import. The User-DB of the process is made
at its first use (get_user_db, the old name USER_DB through the module __getattr__), exactly once, also with threads;
the live config is imported where it is used. The start paths build it at the same moment as before (the first
from-import of USER_DB). Each import check runs in a fresh process in an empty temp dir. """
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import UserDB.UserDBmain as udbm
import userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def run_fresh(code: str) -> dict:
    """ code in a fresh process (cwd: an empty temp dir with data/); its last stdout line as JSON """
    with tempfile.TemporaryDirectory() as cwd:
        os.makedirs(os.path.join(cwd, 'data', 'userdata'))
        env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON')}
        env['PYTHONPATH'] = ROOT
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        res = subprocess.run([sys.executable, '-c', code], cwd=cwd, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, timeout=180)
    out = res.stdout.decode(errors='replace').strip().splitlines()
    if res.returncode != 0 or not out:
        raise AssertionError(f'rc={res.returncode}: {res.stderr.decode(errors="replace")[-1500:]}')
    return json.loads(out[-1])


class TestImportMakesNothing(unittest.TestCase):
    def test_import_builds_no_db_and_loads_no_config(self):
        got = run_fresh(
            "import json, os, sys, threading\n"
            "n = threading.active_count()\n"
            "import UserDB.UserDBmain as m\n"
            "print(json.dumps({'hold': sorted(m._HOLD), 'in_vars': 'USER_DB' in vars(m),\n"
            "    'cfg': 'cfg.popt_config' in sys.modules, 'threads': threading.active_count() - n,\n"
            "    'files': sorted(os.listdir('data'))}))\n")
        self.assertEqual(got, {'hold': [], 'in_vars': False, 'cfg': False, 'threads': 0, 'files': ['userdata']})

    def test_first_use_builds_it(self):
        got = run_fresh(
            "import json\n"
            "import UserDB.UserDBmain as m\n"
            "from UserDB.UserDBmain import USER_DB\n"
            "print(json.dumps({'same': USER_DB is m.get_user_db() is m.USER_DB, 'hold': sorted(m._HOLD),\n"
            "    'cls': type(USER_DB).__name__, 'cfg': m.POPT_CFG is __import__('cfg.popt_config', fromlist=['x']).POPT_CFG}))\n")
        self.assertEqual(got, {'same': True, 'hold': ['db', 'lock'], 'cls': 'UserDB', 'cfg': True})

    def test_unknown_name_still_refused(self):
        with self.assertRaises(AttributeError):
            udbm.NO_SUCH_NAME  # noqa: B018
        with self.assertRaises(ImportError):
            from UserDB.UserDBmain import NO_SUCH_NAME  # noqa: F401


class TestOnce(unittest.TestCase):
    def test_eight_threads_one_db(self):
        got = run_fresh(
            "import json, threading, time\n"
            "import UserDB.UserDBmain as m\n"
            "made = []\n"
            "class Slow:\n"
            "    def __init__(self):\n"
            "        made.append(threading.get_ident()); time.sleep(0.2)\n"
            "m.UserDB = Slow\n"
            "start = threading.Barrier(8); seen = []\n"
            "def ask():\n"
            "    start.wait(); seen.append(m.get_user_db())\n"
            "ts = [threading.Thread(target=ask) for _ in range(8)]\n"
            "[t.start() for t in ts]; [t.join() for t in ts]\n"
            "print(json.dumps({'made': len(made), 'objects': len({id(x) for x in seen}), 'seen': len(seen)}))\n")
        self.assertEqual(got, {'made': 1, 'objects': 1, 'seen': 8})

    def test_asked_again_while_made_is_refused_as_before(self):
        got = run_fresh(
            "import json\n"
            "import UserDB.UserDBmain as m\n"
            "inner = []\n"
            "class Reenter:\n"
            "    def __init__(self):\n"
            "        try:\n"
            "            from UserDB.UserDBmain import USER_DB  # noqa: F401\n"
            "            inner.append('got')\n"
            "        except ImportError:\n"
            "            inner.append('ImportError')\n"
            "m.UserDB = Reenter\n"
            "db = m.get_user_db()\n"
            "print(json.dumps({'inner': inner, 'kept': m.get_user_db() is db, 'hold': sorted(m._HOLD)}))\n")
        self.assertEqual(got, {'inner': ['ImportError'], 'kept': True, 'hold': ['db', 'lock']})

    def test_failed_build_is_tried_again(self):
        got = run_fresh(
            "import json\n"
            "import UserDB.UserDBmain as m\n"
            "calls = []\n"
            "class Flaky:\n"
            "    def __init__(self):\n"
            "        calls.append(1)\n"
            "        if len(calls) == 1: raise OSError('disk')\n"
            "m.UserDB = Flaky\n"
            "try:\n"
            "    m.get_user_db(); first = 'built'\n"
            "except OSError:\n"
            "    first = 'OSError'\n"
            "db = m.get_user_db()\n"
            "print(json.dumps({'first': first, 'calls': len(calls), 'building': 'building' in m._HOLD}))\n")
        self.assertEqual(got, {'first': 'OSError', 'calls': 2, 'building': False})


class TestOldNames(unittest.TestCase):
    def test_patch_and_restore(self):
        orig = udbm.get_user_db()
        fake = object()
        with mock.patch('UserDB.UserDBmain.USER_DB', fake):
            from UserDB.UserDBmain import USER_DB
            self.assertIs(USER_DB, fake)
        self.assertNotIn('USER_DB', vars(udbm))
        self.assertIs(udbm.USER_DB, orig)

    def test_config_patch_counts_and_goes_away(self):
        cfg = mock.Mock()
        cfg.get_guiCFG_locator.return_value = ''
        with mock.patch.object(udbm, 'POPT_CFG', cfg):
            self.assertIs(udbm._cfg(), cfg)
        self.assertNotIn('POPT_CFG', vars(udbm))
        from cfg.popt_config import POPT_CFG
        self.assertIs(udbm._cfg(), POPT_CFG)
        self.assertIs(udbm.POPT_CFG, POPT_CFG)

    def test_boot_helper_of_the_tests(self):
        import userdb_boot
        self.assertIs(userdb_boot.USER_DB, udbm.get_user_db())


class TestStartPaths(unittest.TestCase):
    """ the core start loads the User-DB during its imports, as before; the User-DB window alone does not """

    def _built_after(self, module: str) -> dict:
        return run_fresh(
            "import json, threading\n"
            "import cli  # noqa\n"
            f"import {module}\n"
            "import UserDB.UserDBmain as m\n"
            "print(json.dumps({'built': 'db' in m._HOLD, 'main': True}))\n")

    def test_core_start_builds_during_import(self):
        self.assertEqual(self._built_after('core.popt_core'), {'built': True, 'main': True})

    def test_user_db_window_import_builds_nothing(self):
        self.assertEqual(self._built_after('gui.UserDB.guiUserDB')['built'], False)


if __name__ == '__main__':
    unittest.main()
