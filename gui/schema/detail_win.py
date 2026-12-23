"""PRIO 49 D0: window of a detail schema (sketch DEV-GUI/berichte/SKIZZE_PRIO49_DETAILSCHEMATA.md §2-3).

Opened from the overall system: right-click on a box -> 'Detail-Schema …' (ToplevelManager.open_schema_detail).
One window per kind (key schema_detail_<kind> in the ToplevelManager), refreshed every 2 s by the manager's
tasker while it is open. The picture comes from a Tk-free model (gui/schema/detail_*.py -> DetailView); this
window only refreshes it; gui/schema/detail_frame.py draws it: boxes with lines of text, lines with a label,
zoom (wheel, +/-) and move (drag) like the routing net schema. Click on a box: its values in the detail panel;
double-click: the window it belongs to.
"""
import time
import tkinter as tk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import PoPTToplevel
from gui.schema import detail_circuits, detail_converse, detail_mcast
from gui.schema.sources import Background
from gui.schema.detail_frame import DetailSchemaFrame, LABEL_MIN_WIDTH
from gui.schema.detail_view import DetailView

INTERVAL_S = 2.0


def open_goto(manager, goto: tuple) -> bool:
    """Double-click target of a box: ('routing', area, key, select) | ('converse',). True if opened."""
    if not goto or manager is None:
        return False
    if goto[0] == 'routing' and hasattr(manager, 'open_RoutingTab_win'):
        manager.open_RoutingTab_win(goto[1], goto[2], select=goto[3] if len(goto) > 3 else '')
        return True
    if goto[0] == 'converse' and hasattr(manager, 'open_converse_win'):
        manager.open_converse_win()
        return True
    return False


class SchemaDetailWin(PoPTToplevel):
    KIND = ''
    TITLE_KEY = ''
    LABEL_MIN_WIDTH = 0         # line labels at any width (D1/D2); D3: as the converse network plan

    def __init__(self, root_win, source=None):
        self._tr = lambda k: get_strTab(k, POPT_CFG.get_guiCFG_language())
        super().__init__(root_win, title=self._tr(self.TITLE_KEY), size=(1000, 620),
                         manager_attr=f'schema_detail_{self.KIND}')
        self.minsize(560, 360)
        self._source = source if source is not None else self.collect
        self._next = 0.0
        manager = getattr(root_win, 'toplevel_manager', None)
        # the picture: gui/schema/detail_frame.py (also the converse window's network plan)
        self.frame = DetailSchemaFrame(self, self._tr, on_goto=lambda goto: open_goto(manager, goto),
                                       label_min_width=self.LABEL_MIN_WIDTH)
        self.frame.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.after(50, self.tasker)

    # ---------------------------------------------------------------- to override
    def collect(self):
        """data for build(); Tk thread, so only lock-free reads (or a sources.Background)"""
        return None

    def build(self, data) -> DetailView:
        return DetailView()

    # ---------------------------------------------------------------- refresh
    def tasker(self) -> bool:
        """ToplevelManager every 250 ms; reads and draws every INTERVAL_S."""
        now = time.monotonic()
        if now < self._next:
            return False
        self._next = now + INTERVAL_S
        try:
            view = self.build(self._source())
        except Exception as ex:
            logger.exception(f'Detail schema {self.KIND}: {ex}')
            return False
        return self.frame.set_view(view)


class CircuitsDetailWin(SchemaDetailWin):
    """D1: routing circuits (published routing snapshot: lock-free, read in the Tk thread)."""
    KIND = 'circuits'
    TITLE_KEY = 'sy_d_cir_title'

    def collect(self):
        try:
            engine = self._root_win.get_PH_mainGUI().get_routing_engine()
        except Exception:           # no core / no routing (tests, start-up): the window shows "no data"
            return None
        if engine is None:
            return None
        engine.want_snapshot(*detail_circuits.PARTS)
        return engine.latest_snapshot()

    def build(self, data) -> DetailView:
        return detail_circuits.build(data, self._tr)


class ConverseDetailWin(SchemaDetailWin):
    """D3: converse host network. LocalConverse takes its locks: read in a thread of its own (sources.Background,
    like the CONVERSE box), the window shows the last finished value."""
    KIND = 'converse'
    TITLE_KEY = 'sy_d_conv_title'
    LABEL_MIN_WIDTH = LABEL_MIN_WIDTH

    def __init__(self, root_win, source=None):
        self._bg = Background('detail-converse', self._read)
        super().__init__(root_win, source=source)

    def _read(self):
        conv = self._root_win.get_PH_mainGUI().get_loConverse()
        if conv is None:
            return None
        status, snap = conv.host_status(), conv.snapshot()
        return {'hostname': status.get('hostname', ''), 'partners': conv.link_rows(),
                'links': snap.get('links'), 'dests': snap.get('dests'),
                'users': snap.get('users'), 'remote_users': snap.get('remote_users')}   # host -> channels only

    def collect(self):
        return self._bg.get()

    def build(self, data) -> DetailView:
        return detail_converse.build(data, self._tr)


class McastDetailWin(SchemaDetailWin):
    """D2: MCast server, channels and members (MULTICAST>GUI-4). Read in a thread of its own, never in the Tk
    thread (server lock); a failed read keeps the last picture, no log per tick."""
    KIND = 'mcast'
    TITLE_KEY = 'sy_d_mc_title'

    def __init__(self, root_win, source=None):
        self._bg = Background('detail-mcast', self._read)
        self._last = None
        self._last_at = ''
        super().__init__(root_win, source=source)

    def _read(self):
        return detail_mcast.read(self._root_win.get_PH_mainGUI().get_mcast_server())

    def collect(self):
        value = self._bg.get()
        if value is not None:
            self._last, self._last_at = value, time.strftime('%H:%M:%S')
            return value
        if self._last is None:
            return None
        return dict(self._last, stale=self._last_at)     # MULTICAST>GUI-5 a): last picture, with its time

    def build(self, data) -> DetailView:
        return detail_mcast.build(data, self._tr)


# box of the overall system -> detail window
DETAILS = {'router': CircuitsDetailWin, 'converse': ConverseDetailWin, 'mcast': McastDetailWin}
