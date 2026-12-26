"""
A core with its config and a GUI computer with a config file of its own - the setting of a remote GUI - for the
dialogs that read and write a core config area (gui/guiMain/core_cfg_area.py, R67).

    world = CoreCfgWorld(test, {'stat_compaction': CORE_VALUE}, gui={'stat_compaction': FILE_VALUE})
    world.main          # the main window as the windows see it: ui_client (LocalClient, admin), ui_collector
    world.core_cfg      # what the core reads and writes (core/ui_port/cfg_port._cfg)
    world.gui_cfg       # cfg.popt_config.POPT_CFG: the file of the GUI's computer - must stay untouched
    world.drain(until)  # core jobs, events and the collector's drain until until() or 5 s

Real core side: LocalClient, UiEvents, JobRunner (test_ui_port_s2_facade.fake_core), the real TkUiCollector.
Nothing is saved to disk (request_save of both configs does nothing).
"""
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
    for area, value in (values or {}).items():
        cfg.set_CFG_by_key(area, value)
    return cfg


class CoreCfgWorld:
    def __init__(self, test, core: dict, gui: dict = None, **main_attrs):
        self.core_cfg, self.gui_cfg = _cfg(core), _cfg(gui)
        for patch in (mock.patch('core.ui_port.cfg_port._cfg', lambda: self.core_cfg),
                      mock.patch('cfg.popt_config.POPT_CFG', self.gui_cfg)):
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
            self.core.ui_jobs.run_fast()
            self.core.ui_events.drain_owned()
            self.main.ui_collector.drain()
            if tk_root is not None:
                tk_root.update()
            time.sleep(0.01)
        return bool(until())
