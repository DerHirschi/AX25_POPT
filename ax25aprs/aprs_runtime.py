"""
APRS runtime data in data/aprs_runtime.popt (Autosave V2 S2, store: cfg/runtime_store.py).

Content (cfg/default_config.getNew_aprs_runtime): aprs_node_tab, aprs_IGate_tab,
be_tracer_traced_packets, be_tracer_alarm_hist, be_tracer_model, aprs_msg_pool, aprs_msg_ack_c.

- Node and IGate tables live inside the store (no copy): every access goes through
  store.locked(); the autosave pickles them under the same lock in the writer thread.
- Tracer and message pool keep their own objects; put_if_changed() copies them into the
  store (periodic sync and on close).
- Retention: stations not heard for 'aprs_node_keep_days' days (aprs_ais, 0 = never) are dropped
  at load, every APRS_RUNTIME_PURGE_INTERVAL seconds and before the save on close. Only running
  time counts: at start the pause (start - last known running time) is noted in the runtime file
  ('aprs_retention') and credited to every entry heard before that start, so a long pause (PoPT
  off for weeks) neither empties the tables at load, nor an hour later once new packets come in,
  nor after later restarts (review R16 S1, R17 A1/A1b).

Core module: no tkinter.
"""
import copy
from datetime import datetime, timedelta

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG

APRS_RUNTIME_NAME = 'aprs'
APRS_NODE_KEEP_DAYS_DEFAULT = 30
APRS_NODE_MAX_DEFAULT = 20000           # stations in the node table (CORE>APRS-4: without it the table grew
NODE_MAX_RANGE = (1000, 200000)         # without end with a world wide APRS-IS filter)
NODE_KEEP_DAYS_RANGE = (0, 3650)
APRS_RETENTION_MIN_PAUSE = timedelta(minutes=10)    # shorter restarts are not noted
APRS_RETENTION_MAX_PAUSES = 100


def aprs_store():
    """ The APRS runtime file (cfg/runtime_store.RuntimeFile) """
    return POPT_CFG.runtime_file(APRS_RUNTIME_NAME)


def node_keep_days() -> int:
    """ Days a station is kept after it was last heard; 0 = forever """
    try:
        days = int(POPT_CFG.get_CFG_aprs_ais().get('aprs_node_keep_days', APRS_NODE_KEEP_DAYS_DEFAULT))
    except (TypeError, ValueError):
        return APRS_NODE_KEEP_DAYS_DEFAULT
    return max(0, days)


def node_limits_from_text(keep_text, max_text):
    """ settings tab -> ({'aprs_node_keep_days': n, 'aprs_node_max': n}, bad keys); clamped, Tk-free """
    values, bad = {}, []
    for key, text, default, (low, high) in (
            ('aprs_node_keep_days', keep_text, APRS_NODE_KEEP_DAYS_DEFAULT, NODE_KEEP_DAYS_RANGE),
            ('aprs_node_max', max_text, APRS_NODE_MAX_DEFAULT, NODE_MAX_RANGE)):
        try:
            value = int(str(text).strip())
        except (TypeError, ValueError):
            value = default
            bad.append(key)
        values[key] = min(max(value, low), high)
    return values, bad


def node_max() -> int:
    """ Most stations in the node table (aprs_ais 'aprs_node_max'); the longest unheard ones go first """
    try:
        value = int(POPT_CFG.get_CFG_aprs_ais().get('aprs_node_max', APRS_NODE_MAX_DEFAULT))
    except (TypeError, ValueError):
        return APRS_NODE_MAX_DEFAULT
    return min(max(value, NODE_MAX_RANGE[0]), NODE_MAX_RANGE[1])


def get_runtime(key: str, default=None):
    """ Deep copy of a runtime value (for objects that keep their own copy: tracer, messages) """
    with aprs_store().locked() as data:
        return copy.deepcopy(data.get(key, default))


def put_if_changed(**values) -> bool:
    """ Store copies of the values; mark the file changed only if something differs """
    store = aprs_store()
    changed = False
    with store.locked() as data:
        for key, value in values.items():
            if data.get(key) != value:
                data[key] = copy.deepcopy(value)
                changed = True
        if changed:
            store.mark_changed()
    return changed


def _rx_time(entry):
    """ datetime of the last reception of a node/IGate entry, or None """
    if not isinstance(entry, dict):
        return None
    rx_time = entry.get('rx_time')
    if rx_time is None and isinstance(entry.get('last'), dict):     # IGate tab
        rx_time = entry['last'].get('rx_time')
    return rx_time if isinstance(rx_time, datetime) else None


def _newest_rx(data: dict):
    known = [t for key in ('aprs_node_tab', 'aprs_IGate_tab') if isinstance(data.get(key), dict)
             for t in map(_rx_time, data[key].values()) if t is not None]
    return max(known) if known else None


def _oldest_rx(data: dict):
    known = [t for key in ('aprs_node_tab', 'aprs_IGate_tab') if isinstance(data.get(key), dict)
             for t in map(_rx_time, data[key].values()) if t is not None]
    return min(known) if known else None


def _retention_state(data: dict) -> dict:
    """ data['aprs_retention'] (stored in the runtime file, survives restarts):
    last_run: datetime PoPT was last known running; pauses: [(start, seconds off before start)] """
    state = data.get('aprs_retention')
    if not isinstance(state, dict):
        state = data['aprs_retention'] = {}
    if not isinstance(state.get('pauses'), list):
        state['pauses'] = []
    if not isinstance(state.get('last_run'), datetime):
        state['last_run'] = None
    return state


def start_retention(now=None) -> timedelta:
    """ At load: notes how long PoPT was off (start - last known running time, or the newest
    reception for files without it) in the runtime file. Every entry heard before such a start
    gets the pause credited, also after later restarts (review R17 A1/A1b). Returns the pause. """
    now = now or datetime.now()
    store = aprs_store()
    with store.locked() as data:
        state = _retention_state(data)
        last = state['last_run'] or _newest_rx(data)
        pause = max(timedelta(0), now - last) if last is not None else timedelta(0)
        if pause >= APRS_RETENTION_MIN_PAUSE:
            state['pauses'].append((now, pause.total_seconds()))
            del state['pauses'][:-APRS_RETENTION_MAX_PAUSES]
        state['last_run'] = now
        store.mark_changed()
    if pause >= timedelta(days=1):
        logger.info(f"APRS: Pause von {pause.days} Tagen wird bei der Aufbewahrung nicht mitgezählt")
    return pause


def purge_old_entries(tab: dict, keep_days: int, now=None, pauses=()) -> int:
    """ Drops entries not heard for keep_days days of running time (call under the store lock).
    pauses: [(start, seconds)]; an entry heard before a start gets that pause credited.
    Entries without a reception time are kept. keep_days 0: nothing is dropped. """
    if not keep_days:
        return 0
    now = now or datetime.now()
    limit = now - timedelta(days=keep_days)

    def too_old(rx_time):
        if rx_time is None:
            return False
        credit = sum(sec for start, sec in pauses if rx_time < start)
        return rx_time + timedelta(seconds=credit) < limit
    old = [key for key, entry in tab.items() if too_old(_rx_time(entry))]
    for key in old:
        del tab[key]
    return len(old)


def purge_runtime(now=None, save_run=False) -> int:
    """ Retention for the node and IGate tables; also notes the running time (saved with the next
    change, or now with save_run: on close). Returns the number of dropped entries. """
    keep_days = node_keep_days()
    store = aprs_store()
    run_time = now or datetime.now()
    with store.locked() as data:
        state = _retention_state(data)
        if state['last_run'] is None or run_time > state['last_run']:
            state['last_run'] = run_time
        dropped = 0
        if keep_days:
            for key in ('aprs_node_tab', 'aprs_IGate_tab'):
                tab = data.get(key)
                if isinstance(tab, dict):
                    dropped += purge_old_entries(tab, keep_days, now, state['pauses'])
        # pauses before the oldest entry credit nothing any more
        oldest = _oldest_rx(data)
        pauses = [p for p in state['pauses'] if oldest is not None and oldest < p[0]]
        if dropped or save_run or len(pauses) != len(state['pauses']):
            state['pauses'] = pauses
            store.mark_changed()
    if dropped:
        logger.info(f"APRS: {dropped} Stationen älter als {keep_days} Tage entfernt")
    return dropped


def reset_node_tabs() -> int:
    """ Empties the node and IGate tables (PRP admin reset, review S3). Cleared in place: the
    running APRSnodeTab holds references to these objects. Returns the number of dropped entries. """
    store = aprs_store()
    with store.locked() as data:
        dropped = 0
        for key in ('aprs_node_tab', 'aprs_IGate_tab'):
            tab = data.get(key)
            if isinstance(tab, dict):
                dropped += len(tab)
                tab.clear()
            else:
                data[key] = {}
        store.mark_changed()
    logger.info(f"APRS: Stationsliste zurückgesetzt ({dropped} Einträge)")
    return dropped
