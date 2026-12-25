"""PRIO 49 D0: window of a detail schema (sketch DEV-GUI/berichte/SKIZZE_PRIO49_DETAILSCHEMATA.md §2-3).

Opened from the overall system: right-click on a box -> 'Detail-Schema …' (ToplevelManager.open_schema_detail).
One window per kind (key schema_detail_<kind> in the ToplevelManager), refreshed every 2 s by the manager's
tasker while it is open. The data come over the S2 facade (GUI-2-68): schema.circuits, schema.converse and
schema.mcast (core/ui_port/schema_port.py), asked with core_query_then - the window reads no core object.
The picture comes from a Tk-free model (gui/schema/detail_*.py -> DetailView); this window only refreshes it; gui/schema/detail_frame.py draws it: boxes with lines of text, lines with a label,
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
from gui.guiMain.ui_access import core_query_then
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
        self._value = None          # the last answer of the window's query (send)
        self._pending = False       # a query is on its way: no second one
        self._fresh = False         # an answer came since the last tick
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
        """data for build(): the last answer of the query; asks for the next one (Tk thread, never waits)"""
        self.ask()
        return self._value

    def ask(self):
        """send() over the facade; a slow one answers later (job_done), a fast one at once. Refused (no client,
        role): no answer, the window keeps its picture."""
        if self._pending:
            return
        self._pending = True
        if self.send(self._answer) == 0:
            self._pending = False

    def send(self, done) -> int:
        """the query itself (its name written out in the core_query_then call: tests/test_gui_slow_query_async
        checks that a slow query only goes the asynchronous way); the job id, -1 answered at once, 0 refused"""
        return 0

    def _answer(self, ok, _error, result):
        self._pending = False
        if ok:
            self._value, self._fresh = result, True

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
    """D1: routing circuits (published routing snapshot: lock-free, query schema.circuits)."""
    KIND = 'circuits'
    TITLE_KEY = 'sy_d_cir_title'
    def send(self, done) -> int:
        return core_query_then(self._root_win, 'schema.circuits', done)

    def build(self, data) -> DetailView:
        return detail_circuits.build(data, self._tr)


def from_facade(data):
    """schema.converse -> the input of detail_converse.build: own_node/node back to hostname/host"""
    if not isinstance(data, dict):
        return data
    out = dict(data, hostname=data.get('own_node', ''))
    for key in ('links', 'remote_users'):
        out[key] = [dict(r, host=r['node']) if 'node' in r else dict(r)
                    for r in data.get(key) or () if isinstance(r, dict)]
    return out


class ConverseDetailWin(SchemaDetailWin):
    """D3: converse host network. LocalConverse takes its locks: the slow query schema.converse (worker thread of
    the core), the window shows the last finished value."""
    KIND = 'converse'
    TITLE_KEY = 'sy_d_conv_title'
    LABEL_MIN_WIDTH = LABEL_MIN_WIDTH
    def send(self, done) -> int:
        return core_query_then(self._root_win, 'schema.converse', done)      # slow: converse locks

    def build(self, data) -> DetailView:
        return detail_converse.build(from_facade(data), self._tr)


class McastDetailWin(SchemaDetailWin):
    """D2: MCast server, channels and members (MULTICAST>GUI-4). The slow query schema.mcast (server lock: the
    core's worker thread, never the Tk thread); no new answer keeps the last picture, marked with its time."""
    KIND = 'mcast'
    TITLE_KEY = 'sy_d_mc_title'
    def send(self, done) -> int:
        return core_query_then(self._root_win, 'schema.mcast', done)         # slow: server lock

    def __init__(self, root_win, source=None):
        self._last_at = ''
        super().__init__(root_win, source=source)

    def collect(self):
        self.ask()                                      # a fast answer comes at once, a slow one by the next tick
        fresh, self._fresh = self._fresh, False
        if self._value is None:
            return None
        if fresh:
            self._last_at = time.strftime('%H:%M:%S')
            return self._value
        return dict(self._value, stale=self._last_at)    # MULTICAST>GUI-5 a): last picture, with its time

    def build(self, data) -> DetailView:
        return detail_mcast.build(data, self._tr)


# box of the overall system -> detail window
DETAILS = {'router': CircuitsDetailWin, 'converse': ConverseDetailWin, 'mcast': McastDetailWin}
