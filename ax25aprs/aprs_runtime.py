"""
APRS runtime data in data/aprs_runtime.popt (Autosave V2 S2, store: cfg/runtime_store.py).

Content (cfg/default_config.getNew_aprs_runtime): aprs_node_tab, aprs_IGate_tab,
be_tracer_traced_packets, be_tracer_alarm_hist, aprs_msg_pool, aprs_msg_ack_c.

- Node and IGate tables live inside the store (no copy): every access goes through
  store.locked(); the autosave pickles them under the same lock in the writer thread.
- Tracer and message pool keep their own objects; put_if_changed() copies them into the
  store (periodic sync and on close).
- Retention: stations not heard for 'aprs_node_keep_days' days (aprs_ais, 0 = never) are dropped
  at load, every APRS_RUNTIME_PURGE_INTERVAL seconds and before the save on close. The days count
  back from the newest reception in the table, not from now: after a long pause (PoPT off for
  weeks) the stations of the last days before the pause stay (review S1).

Core module: no tkinter.
"""
import copy
from datetime import datetime, timedelta

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG

APRS_RUNTIME_NAME = 'aprs'
APRS_NODE_KEEP_DAYS_DEFAULT = 30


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


def purge_old_entries(tab: dict, keep_days: int, now=None) -> int:
    """ Drops entries whose last reception is older than keep_days before the reference time
    (call under the store lock). Reference: the newest reception in tab, at most now; so a
    long pause does not empty the table. Entries without a reception time are kept.
    keep_days 0: nothing is dropped. """
    if not keep_days:
        return 0
    times = {key: _rx_time(entry) for key, entry in tab.items()}
    known = [t for t in times.values() if t is not None]
    if not known:
        return 0
    limit = min(now or datetime.now(), max(known)) - timedelta(days=keep_days)
    old = [key for key, rx_time in times.items() if rx_time is not None and rx_time < limit]
    for key in old:
        del tab[key]
    return len(old)


def purge_runtime(now=None) -> int:
    """ Retention for the node and IGate tables. Returns the number of dropped entries. """
    keep_days = node_keep_days()
    if not keep_days:
        return 0
    store = aprs_store()
    with store.locked() as data:
        dropped = 0
        for key in ('aprs_node_tab', 'aprs_IGate_tab'):
            tab = data.get(key)
            if isinstance(tab, dict):
                dropped += purge_old_entries(tab, keep_days, now)
        if dropped:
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
