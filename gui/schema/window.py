"""Own window of the system schema (DEV-GUI SY2, user N23/1: own window first).
Tools menu -> "Overall system"; key 'system_schema' of ToplevelManager.open_window.
Real sources by default (SY3); demo=True shows the simulated data of gui/schema/demo.py."""
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import PoPTToplevel
from gui.schema.frame import SystemSchemaFrame
from gui.schema.sources import SchemaSources


class SystemSchemaWin(PoPTToplevel):
    def __init__(self, root_win, source=None, demo: bool = False):
        tr = lambda k: get_strTab(k, POPT_CFG.get_guiCFG_language())    # noqa: E731
        if source is None and not demo:          # SY3: real sources over the agreed contracts
            source = SchemaSources(root_win.get_PH_mainGUI(), POPT_CFG).collect
        title = tr('sy_title') + ('' if source else f"  ({tr('sy_demo_short')})")
        super().__init__(root_win, title=title, size=(1320, 760), manager_attr='schema_win')
        self.minsize(700, 420)
        self.frame = SystemSchemaFrame(self, root_win, source=source)
        self.frame.pack(fill='both', expand=True)
        self.after(50, self.frame.tick)

    def tasker(self) -> bool:
        return self.frame.tasker()
