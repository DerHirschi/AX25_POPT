"""
A core with its config and a GUI computer with a config file of its own - the setting of a remote GUI - for the
dialogs that read and write a core config area (gui/guiMain/core_cfg_area.py, R67).

    world = CoreCfgWorld(test, {'stat_compaction': CORE_VALUE}, gui={'stat_compaction': FILE_VALUE})
    world.main          # the main window as the windows see it: ui_client (LocalClient, admin), ui_collector
    world.core_cfg      # what the core reads and writes (core/ui_port/cfg_port._cfg, and POPT_CFG on its side)
    world.gui_cfg       # the file of the GUI's computer - must stay untouched
    world.drain(until)  # core jobs, events and the collector's drain until until() or 5 s

cfg.popt_config.POPT_CFG is a proxy: the core's config for the core - its slow worker thread, and the Tk thread
while drain() runs the core's jobs and events - and the GUI computer's file for everything else in the Tk thread
(the windows). So a window that still reads or writes POPT_CFG at call time hits the file, as with a remote GUI.

Real core side: LocalClient, UiEvents, JobRunner (test_ui_port_s2_facade.fake_core), the real TkUiCollector.
Nothing is saved to disk (request_save / save_MAIN_CFG_to_file of both configs do nothing).
"""
import threading
import time
from types import SimpleNamespace
from unittest import mock

import core.ui_port.cfg_port  # noqa: F401  (registers cfg.get / cfg.set; the core loads it at start)
from cfg.popt_config import Main_CFG
from core.ui_port import LocalClient
from gui.guiMain.ui_events_tk import TkUiCollector
from test_ui_port_s2_facade import fake_core


def _cfg(values: dict):
    cfg = Main_CFG()
    cfg.request_save = lambda: True
    cfg.save_MAIN_CFG_to_file = lambda: True           # commands that write at once (routing.audit_set, R58)
    for area, value in (values or {}).items():
        cfg.set_CFG_by_key(area, value)
    return cfg


class _SideCfg:
    """ POPT_CFG as each side sees it """

    def __init__(self, world):
        self._world = world

    def _side(self):
        w = self._world
        core = w.in_core or threading.current_thread() is not threading.main_thread()
        return w.core_cfg if core else w.gui_cfg

    def __getattr__(self, name):
        return getattr(self._side(), name)


class CoreCfgWorld:
    def __init__(self, test, core: dict, gui: dict = None, **main_attrs):
        self.core_cfg, self.gui_cfg = _cfg(core), _cfg(gui)
        self.in_core = False
        for patch in (mock.patch('core.ui_port.cfg_port._cfg', lambda: self.core_cfg),
                      mock.patch('cfg.popt_config.POPT_CFG', _SideCfg(self))):
            patch.start()
            test.addCleanup(patch.stop)
        self.core = fake_core()
        test.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.main = SimpleNamespace(ui_client=LocalClient(self.core, role='admin'), **main_attrs)
        self.main.ui_collector = TkUiCollector(self.main, self.core.ui_events)
        test.addCleanup(self.main.ui_collector.close)

    def drain(self, until, budget: float = 5.0, tk_root=None) -> bool:
        end = time.time() + budget
        while time.time() < end and not until():
            self.in_core = True
            try:
                self.core.ui_jobs.run_fast()
                self.core.ui_events.drain_owned()
            finally:
                self.in_core = False
            self.main.ui_collector.drain()
            if tk_root is not None:
                tk_root.update()
            time.sleep(0.01)
        return bool(until())
