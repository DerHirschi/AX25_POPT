"""
--start-blocked against the stored incoming mode (R43, SECURITY>PLAN-HEADLESS-15, KOORDINATION>PLAN-HEADLESS-25).

--start-blocked is a block for this run only, never saved: the ports ignore new connects (1) until the release
(port_manager.unblock_all_ports()). Only then the stored security.incoming_mode applies - not "open".
Counter-check: stored 'allow' -> 1 until the release, then 0; stored 'ignore' -> still 1 after it, 'reject' -> 2.
R43 has no release without GUI: restart without --start-blocked (a restart through core/restart keeps it).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import ast
import inspect
import shutil
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from core import popt_core
from core.port_manager import PortManager
from core.restart import RESTART_KEEP
from core.security.admin import SecurityAdmin
from core.security.api import SecurityAPI
from core.security.config import getNew_security_cfg
from core.security.engine import SecurityEngine

NOW = 1_800_000_000.0


class FakePort:
    def __init__(self):
        self.block = 1          # ax25Port starts blocked (ignore) until the release

    def set_block_incoming_conn(self, state=0):
        self.block = state


def started_port_manager(ports=3):
    """ the port manager right after the start: nothing released yet (what --start-blocked keeps) """
    pm = object.__new__(PortManager)
    pm.ax25_ports = {pid: FakePort() for pid in range(ports)}
    pm._glb_port_blocking = 1
    pm._ports_released = False
    pm._incoming_warned = False
    return pm


class TestCoreKeepsTheBlock(unittest.TestCase):
    """ popt_core without GUI: with start_blocked nobody calls unblock_all_ports() """
    def _branch(self):
        tree = ast.parse(textwrap.dedent(inspect.getsource(popt_core.PoPTCore._init_parts)))
        found = [node for node in ast.walk(tree)
                 if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == 'start_blocked']
        self.assertEqual(len(found), 1, 'one branch on start_blocked in _init_parts')
        return found[0]

    @staticmethod
    def _calls(nodes, name):
        return [n for node in nodes for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == name]

    def test_no_release_with_start_blocked(self):
        branch = self._branch()
        self.assertEqual(self._calls(branch.body, 'unblock_all_ports'), [])
        self.assertEqual(self._calls(branch.body, 'block_all_ports'), [])
        self.assertEqual(len(self._calls(branch.orelse, 'unblock_all_ports')), 1)

    def test_the_releases_in_the_core(self):
        # the start (without start_blocked), since R44 release_request_task (--release-ports) and, since GCV-4
        # (KOORDINATION>CORE-270), release_start_block_remote (remote admin with gui.remote_system and confirm) -
        # nothing else
        tree = ast.parse(inspect.getsource(popt_core))
        users = sorted(fnc.name for fnc in ast.walk(tree) if isinstance(fnc, ast.FunctionDef)
                       and self._calls([fnc], 'unblock_all_ports'))
        self.assertEqual(len(self._calls([tree], 'unblock_all_ports')), len(users))      # one call each
        self.assertEqual(users, ['_init_parts', 'release_request_task', 'release_start_block_remote'][:len(users)])
        for name in ('release_request_task', 'release_start_block_remote'):
            if name in users:
                with self.subTest(name):
                    self._release_only_behind_the_start_block(name)

    def _release_only_behind_the_start_block(self, name='release_request_task'):
        """ first 'if not self._start_block: return', the release after it """
        fnc = ast.parse(textwrap.dedent(inspect.getsource(getattr(popt_core.PoPTCore, name)))).body[0]
        guard = next(node for node in fnc.body if isinstance(node, ast.If))
        self.assertIsInstance(guard.test, ast.UnaryOp)
        self.assertIsInstance(guard.test.op, ast.Not)
        self.assertEqual(getattr(guard.test.operand, 'attr', ''), '_start_block')
        self.assertIsInstance(guard.body[-1], ast.Return)
        self.assertEqual(self._calls(guard.body, 'unblock_all_ports'), [])
        self.assertLess(fnc.body.index(guard), next(i for i, node in enumerate(fnc.body)
                                                    if self._calls([node], 'unblock_all_ports')))

    def test_restart_keeps_start_blocked(self):
        # a restart through --extproc or after a crash stays blocked: release = restart without the option
        self.assertIn('--start-blocked', RESTART_KEEP)


class EngineCase(unittest.TestCase):
    """ the real security API with a stored mode """
    mode = 'allow'

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_start_blocked_')
        self.eng = SecurityEngine(dict(getNew_security_cfg(), incoming_mode=self.mode), self.dir,
                                  clock=lambda: NOW)
        self.eng._running = True
        self.admin = SecurityAdmin(self.eng, cfg_get=lambda: self.eng.cfg, cfg_set=lambda cfg: None,
                                   cfg_save=lambda: None)
        self.api = SecurityAPI(self.eng, self.admin)
        self.pm = started_port_manager()

    def tearDown(self):
        self.eng.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def blocks(self):
        return [p.block for p in self.pm.ax25_ports.values()]

    def release(self):
        with patch('core.port_manager.get_security', return_value=self.api):
            self.pm.unblock_all_ports()


class TestStoredAllow(EngineCase):
    mode = 'allow'

    def test_blocked_until_the_release_then_open(self):
        self.assertEqual(self.api.incoming_mode(), 'allow')
        self.assertEqual(self.blocks(), [1, 1, 1])                  # start block, although 'allow' is stored
        self.assertEqual(self.pm.get_glb_port_blocking(), 1)
        self.release()
        self.assertEqual(self.blocks(), [0, 0, 0])
        self.assertEqual(self.pm.get_glb_port_blocking(), 0)

    def test_setting_the_mode_does_not_release(self):
        # a mode change during the start block (security center, 'allow' again) opens nothing
        self.pm.apply_incoming_state(0)
        self.assertEqual(self.blocks(), [1, 1, 1])
        self.assertEqual(self.pm.get_glb_port_blocking(), 1)

    def test_nothing_saved(self):
        # --start-blocked never reaches the stored mode
        self.release()
        self.assertEqual(self.api.incoming_mode(), 'allow')
        self.assertEqual(self.eng.cfg.get('incoming_mode'), 'allow')


class TestStoredIgnore(EngineCase):
    mode = 'ignore'

    def test_release_keeps_ignore(self):
        self.assertEqual(self.blocks(), [1, 1, 1])
        with self.assertLogs('PoPT', level='WARNING'):
            self.release()
        self.assertEqual(self.blocks(), [1, 1, 1])                  # the stored mode, not "open"
        self.assertEqual(self.pm.get_glb_port_blocking(), 1)


class TestStoredReject(EngineCase):
    mode = 'reject'

    def test_release_rejects(self):
        with self.assertLogs('PoPT', level='WARNING'):
            self.release()
        self.assertEqual(self.blocks(), [2, 2, 2])


if __name__ == '__main__':
    unittest.main()
