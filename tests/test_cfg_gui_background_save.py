import cli  # noqa: F401  (import order: avoids circular imports)
"""
R28 S1 (DEV-Config, KOORDINATION>CONFIG-36): the GUI and the wizards save the main config through
POPT_CFG.request_save(). The Tk thread only takes the snapshot; the CFG-Writer thread writes it, and
requests in a row are written once (newest state). Synchronous stay: shutdown, console, routing.
"""
import ast
import os
import threading
import unittest
from unittest.mock import MagicMock, patch

from cfg import popt_config
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN_FILE = CFG_data_path + CFG_MAIN_data_file
WAIT = 30   # upper bound only

# files whose saves run in the GUI (directly or from a wizard window)
BACKGROUND_FILES = (      # gui/settings/guiSettingsMain.py: saves through cfg.set (test_settings_ok)
    # gui/portgroup/window.py saves through cfg.set too since Fern-S2 order 8: test_portgroup_saves_through_the_facade
    'ax25aprs/aprs_ui_port.py',             # the APRS settings window saves over aprs.settings_save (Fern-GUI S2)
    'core/wizard/aprs_wizard.py',
    'core/wizard/beacon_wizard.py',
    'core/wizard/netrom_wizard.py',
    'core/wizard/converse_wizard.py',
    'UserDB/UserDBmain.py',
)
# cfg/cfg_transfer.py stays synchronous: the import reports a failed write and calls on_written after it


class BurstTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()

    def tearDown(self):
        self.cfg.close_saves(timeout=WAIT)
        super().tearDown()

    def test_discard_saves_writes_nothing_any_more(self):
        # CORE>CONFIG-25: after discard_saves() neither the writer nor a synchronous save writes the main config
        path = CFG_data_path + CFG_MAIN_data_file
        if os.path.exists(path):
            os.remove(path)
        self.cfg.discard_saves(timeout=WAIT)
        self.assertTrue(self.cfg.request_save() in (True, False))
        self.cfg.save_MAIN_CFG_to_file()
        self.cfg.close_saves(timeout=WAIT)
        self.assertFalse(os.path.exists(path))

    def test_discard_saves_drops_a_pending_save(self):
        path = CFG_data_path + CFG_MAIN_data_file
        hold = threading.Event()
        started = threading.Event()
        real = popt_config.write_file_atomic

        def slow(p, fn, **kw):
            started.set()
            hold.wait(WAIT)
            return real(p, fn, **kw)

        with patch.object(popt_config, 'write_file_atomic', slow):
            self.cfg.request_save()                 # first: running (held)
            self.assertTrue(started.wait(WAIT))
            self.cfg.set_CFG_by_key('unit_cfg', dict(self.cfg.get_CFG_by_key('unit_cfg')))
            self.cfg.request_save()                 # second: pending
            threading.Timer(0.2, hold.set).start()
            dropped = self.cfg.discard_saves(timeout=WAIT)
        self.assertIn(path, dropped)
        self.assertFalse(self.cfg._writer._thread.is_alive())

    def test_five_requests_in_a_row_write_at_most_twice(self):
        # the first write is held until all requests are in: the writer keeps only the newest state
        writes, started, release = [], threading.Event(), threading.Event()
        real = popt_config.write_file_atomic

        def spy(path, fn, *args, **kwargs):
            writes.append(path)
            started.set()
            release.wait(WAIT)
            return real(path, fn, *args, **kwargs)

        with patch.object(popt_config, 'write_file_atomic', spy):
            for n in range(5):
                self.cfg.set_rx_echo_cfg({'links': [(0, n, ['MD1ABC'])]})
                self.assertTrue(self.cfg.request_save())
                if n == 0:
                    self.assertTrue(started.wait(WAIT))
            release.set()
            self.assertTrue(self.cfg.flush_saves(WAIT))
        self.assertLessEqual(len(writes), 2)
        self.assertEqual(Main_CFG().get_rx_echo_links(), [(0, 4, ('MD1ABC',))])

    def test_first_call_before_any_other_save(self):
        # USERDB>CONFIG-1: the N54 run saves very early; request_save creates the writer itself
        self.assertIsNone(self.cfg._writer)
        self.cfg.set_rx_echo_cfg({'links': [(1, 2, ['MD2XYZ'])]})
        self.assertTrue(self.cfg.request_save())
        self.assertTrue(self.cfg.flush_saves(WAIT))
        self.assertEqual(Main_CFG().get_rx_echo_links(), [(1, 2, ('MD2XYZ',))])

    def test_close_saves_writes_the_newest_state(self):
        # as PoPT at shutdown: pending requests end in the file, the last one wins
        for n in range(3):
            self.cfg.set_rx_echo_cfg({'links': [(0, n, ['MD1ABC'])]})
            self.cfg.request_save()
        self.assertTrue(self.cfg.close_saves(timeout=WAIT))
        self.assertEqual(Main_CFG().get_rx_echo_links(), [(0, 2, ('MD1ABC',))])


class GuiCallerTest(unittest.TestCase):
    def _cfg(self):
        cfg = MagicMock()
        cfg.save_MAIN_CFG_to_file.side_effect = AssertionError('synchronous save in the Tk thread')
        return cfg

    def test_settings_ok(self):
        """ Fern-GUI S2 Auftrag 4: OK saves nothing itself - the tabs' transaction ends in cfg.set, the core saves """
        from gui.settings import guiSettingsMain as mod
        win = MagicMock(_lang=0)
        win._save_cfg.return_value = None
        win._lost_pages = []                    # GCV-45: every page was read (a MagicMock attribute is truthy)
        cfg = self._cfg()
        # GUI-2-176: a MagicMock main window counts as a lost remote login (OK then writes nothing) - here it is there
        with patch.object(mod, 'POPT_CFG', cfg), \
                patch('gui.remote_connect.remote_link.is_lost', return_value=False):
            self.assertTrue(mod.SettingsMain._save_btn(win))
        win._save_cfg.assert_called_once_with()
        cfg.request_save.assert_not_called()
        cfg.save_PORT_CFG_to_file.assert_not_called()

    def test_portgroup_saves_through_the_facade(self):
        """ Fern-S2 order 8: the port group window stores with cfg.set, the core saves - no save call of its own """
        with open(os.path.join(ROOT, 'gui', 'portgroup', 'window.py'), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        calls = [n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
        self.assertIn('portGroup_cfg', [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)])
        self.assertIn('set', calls)                     # self._mirror.set('portGroup_cfg', ...) = cfg.set
        self.assertEqual([], [c for c in calls if c.startswith('save_') or c in ('request_save', 'save_MAIN_CFG_to_file')])

    def test_no_synchronous_save_left(self):
        # a sync save stays only as the fallback for config objects without request_save (test fakes)
        for rel in BACKGROUND_FILES:
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                tree = ast.parse(f.read())
            with self.subTest(file=rel):
                names = [n.func.attr for n in ast.walk(tree)
                         if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
                self.assertIn('request_save', names + [n.value for n in ast.walk(tree)
                                                       if isinstance(n, ast.Constant)])
                for node in ast.walk(tree):
                    if isinstance(node, ast.IfExp) or not isinstance(node, ast.Call):
                        continue
                    if isinstance(node.func, ast.Attribute) and node.func.attr == 'save_MAIN_CFG_to_file':
                        self.assertTrue(self._is_fallback(tree, node), '{}:{}'.format(rel, node.lineno))

    @staticmethod
    def _is_fallback(tree, call):
        """ True if the call is the else part of 'saver() if callable(saver) else ...' """
        for node in ast.walk(tree):
            if isinstance(node, ast.IfExp) and node.orelse is call:
                return True
            if isinstance(node, ast.If) and any(call in ast.walk(s) for s in node.orelse) \
                    and 'callable' in ast.dump(node.test):
                return True
        return False


if __name__ == '__main__':
    unittest.main()
