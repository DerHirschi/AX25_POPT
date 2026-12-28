"""
PRIO 99 a (DW_EMPFANGSGUETE 7, KOORDINATION): the MH column "quality" - the last receive level of a station per
port, ' FX' / ' IL2P' when it came with FEC (core/ext_process/rx_quality_view.text_cell, DEV-Direwolf).

RxCells asks ext.rx_cells (admin, local_only) over query_async - never waiting in the Tk thread, one ticket at a
time - with since = the version of the last answer: nothing new costs an answer with cells None. The MH window asks
on each of its refreshes (every 2 s while the tab is shown) and reads cell(call, port) when it builds its rows; a
new answer shows at the next refresh. Refused or not there (no Dire Wolf, a remote client below admin, an old
core): the cells stay empty and it asks again with a growing wait (NETMAP-LEER R73: a timeout is not 'never';
before: no more asks after REFUSED_MAX refusals in a row). Tk-free.
"""
from collections.abc import Mapping

import core.ext_process.rx_quality_view as rqv     # pure display model of DEV-Direwolf (IMPORT_PURE)
from gui.guiMain import ui_access
from gui.guiMain.ask_again import AskAgain

QUERY = 'ext.rx_cells'
REFUSED_MAX = 3        # refusals in a row from which the wait grows (asked again after it, never stopped)


def _key(call, port):
    try:
        return str(call or '').strip().upper(), int(port)
    except (TypeError, ValueError):
        return None


class RxCells:
    def __init__(self, owner):
        self._owner = owner
        self._version = -1
        self._cells = {}            # (CALL, port) -> text
        self._live = {}             # PRIO 162: (CALL, port) -> rx_quality_view.mh_cell (text with stage, sort)
        self._dec = {}              # PRIO 162: (CALL, port) -> decoder share in % (tooltip)
        self._ticket = 0
        self._refused = 0
        self._closed = False
        self._again = AskAgain()

    @property
    def off(self) -> bool:
        return self._closed

    def ask(self):
        """ one ticket at a time; nothing when closed, or before the wait after refusals has passed """
        if self._ticket or self.off or (self._refused >= REFUSED_MAX and not self._again.due()):
            return
        self._ticket = int(ui_access.core_query_async(self._owner, QUERY, self._done, since=self._version) or 0)

    def _done(self, ok, _error='', value=None):
        self._ticket = 0
        if self._closed:
            return
        if not ok or not isinstance(value, Mapping):
            self._refused += 1
            if self._refused >= REFUSED_MAX:
                self._again.failed()
            return
        self._refused = 0
        self._again.answered()
        cells = value.get('cells')
        if cells is not None:
            new, live, dec = {}, {}, {}
            for cell in cells if isinstance(cells, (list, tuple)) else ():
                key = _key(cell.get('call'), cell.get('port')) if isinstance(cell, Mapping) else None
                if key is not None and key not in new:          # newest first: the first one counts
                    text = rqv.text_cell(cell)
                    if text:
                        new[key] = text
                        live[key] = rqv.mh_cell(live=cell)      # PRIO 162: with the stage of the decoder share
                        dec[key] = cell.get('dec')
            self._cells, self._live, self._dec = new, live, dec
        version = value.get('version')
        if isinstance(version, int) and not isinstance(version, bool):
            self._version = version

    def cell(self, call, port) -> str:
        key = _key(call, port)
        return self._cells.get(key, '') if key is not None else ''

    def live(self, call, port):
        """ PRIO 162: the live cell {'text', 'sort', 'old'} of a station, None while PoPT does not hear it """
        key = _key(call, port)
        return self._live.get(key) if key is not None else None

    def dec(self, call, port):
        """ the decoder share of the live cell in %, None without one (for the tooltip) """
        key = _key(call, port)
        value = self._dec.get(key) if key is not None else None
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    @property
    def any_live(self) -> bool:
        return bool(self._live)

    def close(self):
        """ the window goes: the open ticket is cancelled, no answer after that """
        self._closed = True
        if self._ticket:
            ui_access.core_query_cancel(self._owner, self._ticket)
            self._ticket = 0
