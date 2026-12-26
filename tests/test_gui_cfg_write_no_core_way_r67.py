"""R67 (KOORDINATION, finding on gui/settings/cfg_write.py): a settings window whose references do not reach the
main window fell back to a local mirror on the module's POPT_CFG and wrote the GUI computer's file silently (with
a remote GUI not the core's config). In PoPT - a main window with a UiClient registered - that is refused now:
no core area is written locally, a WARNING and a monitor line say so, the area comes back as failed; the GUI's
own areas are still written. Tests and windows without any main window keep the local way.

tests/core_cfg_world: the core's config and the GUI computer's file differ; real LocalClient. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from cfg.cfg_mirror import CfgMirror
from cfg.log_helpers import Throttle
from core_cfg_world import CoreCfgWorld
from gui.settings import cfg_write
from gui.settings.cfg_write import NOT_SAVED, cfg_tx, register_main

AREA = 'stat_compaction'
CORE = {'minute_keep_days': 7, 'hour_keep_days': 90}
FILE = {'minute_keep_days': 30, 'hour_keep_days': 400}
NEW = {'minute_keep_days': 3, 'hour_keep_days': 50}
POPT_CFG = None             # the module's config: cfg_tx takes the caller's POPT_CFG for its local way


class Main:
    """ the main window as cfg_write sees it """
    def __init__(self, client, mirror=None):
        self.ui_client = client
        self.cfg_mirror = mirror
        self.monitor = []

    def sysMsg_to_monitor(self, text):
        self.monitor.append(text)


class Win:
    """ a settings window; without _root_win it has no way to the main window """
    def __init__(self, root=None):
        if root is not None:
            self._root_win = root
        self.afters = []

    def after(self, _ms, fn):
        self.afters.append(fn)


class TestNoCoreWay(unittest.TestCase):

    def setUp(self):
        global POPT_CFG
        self.world = CoreCfgWorld(self, {AREA: dict(CORE)}, gui={AREA: dict(FILE)})
        POPT_CFG = self.world.gui_cfg
        self.addCleanup(cfg_write._CORE_MAINS.clear)
        patcher = mock.patch('cfg.log_helpers._THROTTLE', Throttle())     # earlier lines must not hide ours
        patcher.start()
        self.addCleanup(patcher.stop)
        self.main = Main(self.world.main.ui_client)
        self.failed = []

    def save(self, win, value=NEW, gui_key=None, command=None):
        with cfg_tx(win) as tx:
            tx.set_CFG_by_key(AREA, dict(value))
            if gui_key is not None:
                parm = dict(tx.get_CFG_by_key('gui_main_parm') or {}, **{gui_key: 1})
                tx.set_CFG_by_key('gui_main_parm', parm)
            if command is not None:
                tx.call(command)
            tx.on_done(self.failed.append)

    def test_window_without_a_way_saves_nothing_and_says_so(self):
        register_main(self.main)
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.save(Win(), gui_key='x_r67_test', command='beacon.reinit')
        self.assertTrue(any('without a way to the core' in line and AREA in line for line in logs.output),
                        logs.output)
        self.assertEqual(self.world.gui_cfg.get_CFG_by_key(AREA), FILE)          # not into the file
        self.assertEqual(self.world.core_cfg.get_CFG_by_key(AREA), CORE)         # nothing sent either
        self.assertEqual(self.world.gui_cfg.get_CFG_by_key('gui_main_parm').get('x_r67_test'), 1)   # GUI's own
        self.assertEqual(len(self.failed), 1)
        self.assertEqual(sorted(what for what, _error in self.failed[0]), ['beacon.reinit', AREA])
        self.assertEqual(len(self.main.monitor), 1)                              # the user sees it
        self.assertIn(AREA, self.main.monitor[0])
        self.assertIn('beacon.reinit', self.main.monitor[0])

    def test_refused_tx_says_why(self):
        register_main(self.main)
        with self.assertLogs('PoPT', 'WARNING'):
            with cfg_tx(Win()) as tx:
                tx.set_CFG_by_key(AREA, dict(NEW))
        self.assertEqual(tx.applied[AREA], (False, NOT_SAVED))
        self.assertEqual(tx.failed(), [AREA])

    def test_counter_check_no_main_window_keeps_the_local_way(self):
        """ tests / a window without any main window: written locally as before """
        self.save(Win())
        self.assertEqual(self.world.gui_cfg.get_CFG_by_key(AREA), NEW)
        self.assertEqual(self.failed, [[]])

    def test_counter_check_main_window_gone_keeps_the_local_way(self):
        register_main(self.main)
        self.main.ui_client = None                  # quit: close_ui_client
        self.save(Win())
        self.assertEqual(self.world.gui_cfg.get_CFG_by_key(AREA), NEW)

    def test_counter_check_window_with_a_way_reaches_the_core(self):
        main = Main(self.world.main.ui_client, CfgMirror(client=self.world.main.ui_client, cfg=self.world.core_cfg))
        register_main(main)
        win = Win(main)
        self.save(win)

        def answered():
            pending, win.afters = win.afters, []
            for fn in pending:          # CfgJobWatch polls with after()
                fn()
            return bool(self.failed)
        self.assertTrue(self.world.drain(answered))
        self.assertEqual(self.failed, [[]])
        self.assertEqual(self.world.core_cfg.get_CFG_by_key(AREA), NEW)          # in the core
        self.assertEqual(self.world.gui_cfg.get_CFG_by_key(AREA), FILE)          # the file untouched
        self.assertEqual(main.monitor, [])


if __name__ == '__main__':
    unittest.main()
