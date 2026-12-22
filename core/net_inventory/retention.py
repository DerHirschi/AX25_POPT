"""
Retention of the network inventory (PRIO 63 N4, owner DEV-UserDB; SKIZZE_NETZINVENTAR_TABELLEN.md N1-N4).
Tk-free, no DB access: it only turns the 'net_inventory' config into cutoffs.

    purge_cutoffs(cfg, now) -> {table: epoch}

The night job of DEV-Core (core/db_nightjob.DbNightJob) passes the result to the DB method
net_inventory_purge(cutoffs, should_stop) of DEV-DB, which deletes rows older than the cutoff in small
portions (day tables by UTC day). Rules:
  * 0 days = never delete: the table is left out of the dict; an empty dict means "nothing to do";
  * any other value is at least MIN_KEEP_D days (a typo of 1 must not empty the inventory overnight);
  * only tables of TABLE_KEYS that the DB method knows at run time (_PURGE_COL of DEV-DB): a table it does not
    know yet (net_node_profile before feature/db d2e1894a) is left out instead of failing the whole purge;
  * net_port is never purged (small, unlimited);
  * net_station keeps pinned rows (user DB entries), that is the DB's part.
"""
from cfg.net_inventory_cfg import normalize_net_inventory_cfg

DAY_S = 86400
MIN_KEEP_D = 7

# table of net_inventory_purge -> config key with the retention in days
TABLE_KEYS = {
    'net_station':  'keep_station_d',
    'net_node_profile': 'keep_station_d',     # same as net_station (USERDB>DB-10); pinned stations keep theirs
    'net_link':     'keep_link_d',
    'net_seen_day': 'keep_seen_day_d',
    'net_link_day': 'keep_link_day_d',
    'net_pos_hist': 'keep_pos_hist_d',
    'net_event':    'keep_event_d',
}


def _db_tables():
    """ Tables net_inventory_purge accepts, None if that is unknown (then the DB method checks itself) """
    try:
        from sql_db.db_net_inventory import _PURGE_COL
    except ImportError:
        return None
    return frozenset(_PURGE_COL)


def purge_cutoffs(cfg, now) -> dict:
    """ {table: epoch} for net_inventory_purge; rows older than the epoch may go. Nothing for an invalid `now`. """
    if isinstance(now, bool) or not isinstance(now, (int, float)) or now <= 0:
        return {}
    norm = normalize_net_inventory_cfg(cfg)
    known = _db_tables()
    out = {}
    for table, key in TABLE_KEYS.items():
        days = norm[key]
        if days <= 0 or (known is not None and table not in known):
            continue
        out[table] = int(now) - max(days, MIN_KEEP_D) * DAY_S
    return out
