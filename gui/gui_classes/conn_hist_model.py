"""Connect history for the GUI tables – Tk-free model (DEV-GUI G3, Cleanup AP-13f GUI part).

The data side (``mh.get_conn_hist()``: list of dicts, fields from ``getNew_ConnHistory_struc``) is unchanged.
This module decides what a table has to show:

* ``fetch_conn_hist(mh)`` – the GUI's read of the whole history list (MH without sequence numbers).
* ``ConnHistFeed`` – remembers what a table already shows; returns only new entries, detects a reset
  and limits the table to the newest ``max_rows`` entries. ``poll(mh)`` follows the history by sequence
  number (``mh.get_conn_hist_seq``, Autosave V2: MH cuts its list, so the length says nothing);
  ``update(history)`` works on a plain list (reset = list replaced or shorter).
* ``side_row()`` / ``mh_row()`` – column values for the side bar and the MH window.

No Tk here: testable without a display, usable for a remote GUI later (B-0049).
"""
import logging
from typing import Callable, List, Optional, Tuple

from cfg.constant import CLI_TYP_TASK_FWD
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from fnc.str_fnc import NO_DURATION, conv_timestamp_delta, format_number
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

SIDE_MAX_ROWS = 500         # side bar tables (decision F17: display limit only, data unchanged)
MH_MAX_ROWS   = 5000        # MH window: rows its tables keep (as mh_facade.ROWS_MAX); R69: shown a page
                            # (guiCL_tables.PAGE_ROWS) at a time, the next one when scrolled to the end


def fetch_conn_hist(mh) -> list:
    """The GUI's only read of the connect history. [] if there is no MH object (yet)."""
    if not hasattr(mh, 'get_conn_hist'):
        return []
    return mh.get_conn_hist()


class ConnHistFeed:
    """What one table shows of the connect history.

    ``update(history)`` returns ``(rebuild, entries)``:
    * ``rebuild`` False – append ``entries`` (oldest first) to the table, newest on top.
    * ``rebuild`` True  – clear the table and fill it with ``entries`` (oldest first).
    ``entries`` holds at most ``max_rows`` entries that pass the row filter.
    """

    def __init__(self, max_rows: int, row_filter: Optional[Callable[[dict], bool]] = None):
        self.max_rows = max(1, int(max_rows))
        self._filter = row_filter
        self._seen = 0                  # entries of the history already handled
        self._first = None              # first entry (object) – a new list means reset
        self._force = True
        self._gen = None                # poll(): generation of the MH history (changes at a reset)
        self._seq = 0                   # poll(): sequence number of the next entry

    def set_filter(self, row_filter: Optional[Callable[[dict], bool]]):
        """New filter: the next update rebuilds the table."""
        self._filter = row_filter
        self._force = True

    @property
    def row_filter(self) -> Optional[Callable[[dict], bool]]:
        """The row filter in use (None = all rows): older rows of the database pass the same one (V1)."""
        return self._filter

    def reset(self):
        """Table was cleared from outside: the next update rebuilds it."""
        self._force = True

    def poll(self, mh) -> Tuple[bool, List[dict]]:
        """Like update(), reading only the new entries from mh (sequence numbers)."""
        if not hasattr(mh, 'get_conn_hist_seq'):
            return self.update(fetch_conn_hist(mh))
        gen, end, entries = mh.get_conn_hist_seq(0 if self._force else self._seq)
        rebuild = self._force or gen != self._gen
        if rebuild and self._seq and not self._force:
            gen, end, entries = mh.get_conn_hist_seq(0)       # reset: everything again
        self._force = False
        self._gen, self._seq = gen, end
        if not rebuild and not entries:
            return False, []
        return rebuild, self._newest(entries, 0)

    def update(self, history: list) -> Tuple[bool, List[dict]]:
        first = history[0] if history else None
        rebuild = (self._force
                   or len(history) < self._seen
                   or (self._seen and first is not self._first))
        if rebuild:
            start = 0
        elif len(history) == self._seen:
            return False, []
        else:
            start = self._seen
        self._force = False
        self._seen = len(history)
        self._first = first
        return rebuild, self._newest(history, start)

    def _newest(self, history: list, start: int) -> List[dict]:
        """The newest max_rows entries from history[start:] that pass the filter, oldest first."""
        out = []
        for i in range(len(history) - 1, start - 1, -1):
            ent = history[i]
            if self._filter is None or self._filter(ent):
                out.append(ent)
                if len(out) >= self.max_rows:
                    break
        out.reverse()
        return out


def store_hint(mh, tr) -> str:
    """ L18 (KOORDINATION>GUI-115, texts with DEV-Statistik): the history is not in the database - say it in the
        window, not only in the log / statistics. '' when it is in the database or the state is unknown.
        mh.conn_hist_store_state(): in_db, limit, dropped (ax25Statistics, any thread, cheap). """
    fnc = getattr(mh, 'conn_hist_store_state', None)
    if not callable(fnc):
        return ''
    try:
        state = fnc()
    except Exception:           # the hint must never break the window
        return ''
    if not isinstance(state, dict) or state.get('in_db', True):
        return ''
    limit, dropped = int(state.get('limit') or 0), int(state.get('dropped') or 0)
    if dropped:
        return tr('stat_db_conn_hist_cut').format(n=dropped, limit=limit)
    return tr('mh_hist_no_db').format(limit=limit)


def mh_filter(port_filter: str, typ_filter: str) -> Optional[Callable[[dict], bool]]:
    """Row filter of the MH window (port / type combo boxes); None = all rows."""
    if not port_filter and not typ_filter:
        return None
    typ_want = {'FWD': CLI_TYP_TASK_FWD}.get(typ_filter, typ_filter)

    def keep(ent: dict) -> bool:
        if port_filter and port_filter != str(ent.get('port_id', -1)):
            return False
        if typ_filter and ent.get('typ', '') != typ_want:
            return False
        return True
    return keep


def _duration(ent: dict) -> str:
    if ent.get('disco', False):
        return conv_timestamp_delta(ent.get('duration'))
    return NO_DURATION


def _plain(value):
    """ a cell of a row that could not be built: numbers and texts as they are, anything else '' """
    return value if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ''


def _guarded(build, ent, keys: tuple) -> tuple:
    """ build(ent); a broken entry (live 2.127.84: a duration the window could not read kept the whole MH window
        from opening) becomes a row of its plain cells with NO_DURATION, logged once - never an exception """
    try:
        return build(ent)
    except Exception as ex:     # noqa: BLE001 - one bad history entry must not stop the table
        log_throttled(logger, logging.WARNING, 'conn_hist_row',
                      f"Connect history: an entry not shown as it is ({type(ex).__name__}: {ex})")
        get = ent.get if hasattr(ent, 'get') else (lambda _k, _d=None: None)
        return tuple(NO_DURATION if key == 'duration' else _plain(get(key, '')) for key in keys)


SIDE_KEYS = ('ch_id', 'from_call', 'own_call', 'port_id', 'distance', 'typ', 'duration', 'time')
MH_KEYS = ('ch_id', 'from_call', 'own_call', 'port_id', 'distance', 'locator', 'typ', 'via', 'duration',
           'tx_bytes_n', 'rx_bytes_n', 'tx_pack_n', 'rx_pack_n', 'time')


def side_row(ent: dict) -> tuple:
    """Columns of the side bar table: channel, call, own_call, port, dist, typ, dauer, time."""
    return _guarded(_side_row, ent, SIDE_KEYS)


def _side_row(ent: dict) -> tuple:
    return (
        ent.get('ch_id', 0),
        ent.get('from_call', ''),
        ent.get('own_call', ''),
        ent.get('port_id', -1),
        ent.get('distance', -1),
        ent.get('typ', ''),
        _duration(ent),
        date_fmt.de_str(ent.get('time')),
    )


def mh_row(ent: dict) -> tuple:
    """Columns of the MH window table (see guiMH columns)."""
    return _guarded(_mh_row, ent, MH_KEYS)


def _mh_row(ent: dict) -> tuple:
    return (
        ent.get('ch_id', 0),
        ent.get('from_call', ''),
        ent.get('own_call', ''),
        ent.get('port_id', -1),
        ent.get('distance', -1),
        ent.get('locator', ''),
        ent.get('typ', ''),
        '>'.join(ent.get('via', [])),
        _duration(ent),
        format_number(ent.get('tx_bytes_n', 0)),
        format_number(ent.get('rx_bytes_n', 0)),
        format_number(ent.get('tx_pack_n', 0)),
        format_number(ent.get('rx_pack_n', 0)),
        date_fmt.de_str(ent.get('time')),
    )


def image_key(ent: dict) -> str:
    return str(ent.get('image_typ', ''))
