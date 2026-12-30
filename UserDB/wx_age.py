"""
B18 (audit N10/F2, decision F2 of BERICHT_USERDB_ANALYSE §11): pure APRS-WX entries of the user DB age out.
Tk-free, no DB access: the caller hands the inventory's last sightings (net_station.last_seen).

A pure WX entry: TYP 'APRS-WX', every attribute outside WX_MAY_SET at its Client class default (so no
connection, right, block, password, access, AXIP, address book, note, CText ...), meta only from automatic
sources (AUTO_SOURCES: aprs, ctext, import; never sysop, self, WP, directory, mail, R-line, bulletin), not an
own call. Everything else is protected and never aged.

Stale: the inventory has the station and its last_seen is older than the cutoff; without an inventory row the
newest meta time of the entry decides. Without the inventory (off, no DB) nothing ages: the caller passes
seen=None (KOORDINATION, B18 a).
"""
DAY_S = 86400
WX_TYP = 'APRS-WX'
AGE_DEFAULT_D = 180
AGE_MIN_D = 30                  # a typo of 1 must not empty the user DB overnight
AGE_MAX_D = 3650
AUTO_SOURCES = frozenset('AKI')
# attributes an APRS-WX sighting (or the import of old data) may have set; anything else off its default protects
WX_MAY_SET = frozenset((
    'call_str', 'Call', 'SSID', 'TYP', 'LOC', 'Lat', 'Lon', 'Distance', 'last_edit', 'last_conn', 'meta', 'rev',
    'wp_rev', 'Software', 'software_str', 'Name', 'QTH', 'ZIP', 'Land', 'HTTP', 'Language', 'Encoding',
    'NODE', 'BBS', 'Other', 'routes', 'mail_hint', 'heard_reported',
))
_NO = object()


def age_days(value) -> int:
    """ the setting: 0 = off, else AGE_MIN_D..AGE_MAX_D; anything broken: the default """
    try:
        days = int(value)
    except (TypeError, ValueError):
        return AGE_DEFAULT_D
    if days <= 0:
        return 0
    return min(max(days, AGE_MIN_D), AGE_MAX_D)


def _meta_items(ent):
    meta = getattr(ent, 'meta', None)
    if not isinstance(meta, dict):
        return []
    return [item for item in meta.values() if isinstance(item, (list, tuple)) and len(item) >= 2]


def is_pure_wx(ent, cls, own_bases=frozenset()) -> bool:
    if ent is None or getattr(ent, 'TYP', '') != WX_TYP:
        return False
    if str(getattr(ent, 'Call', '') or '').upper().split('-')[0] in own_bases:
        return False
    for name, value in vars(ent).items():
        if '__' in name or name in WX_MAY_SET:
            continue
        default = getattr(cls, name, _NO)
        if default is _NO:
            return False                # an attribute the class does not know: someone set it
        if callable(default):
            continue
        if not (type(value) is type(default) and value == default):
            return False
    if (getattr(ent, 'Connects', 0) or 0) > 0:
        return False
    return all(str(item[1]) in AUTO_SOURCES for item in _meta_items(ent))


def newest_meta_ts(ent) -> int:
    best = 0
    for item in _meta_items(ent):
        try:
            best = max(best, int(item[0]))
        except (TypeError, ValueError):
            continue
    return best


def stale_wx(db: dict, cls, seen, days: int, now: float, own_bases=frozenset()) -> list:
    """ keys of db to remove: pure WX entries not seen for days. seen: {CALL: last_seen epoch} of the inventory
    for the WX calls (None: no inventory - nothing ages); days 0: off """
    if seen is None or not days:
        return []
    cutoff = int(now) - int(days) * DAY_S
    out = []
    for key, ent in list(db.items()):
        if key == 'ALL' or not is_pure_wx(ent, cls, own_bases):
            continue
        last = seen.get(str(getattr(ent, 'call_str', key) or key).upper())
        if last is None:
            last = newest_meta_ts(ent)
        try:
            last = int(last)
        except (TypeError, ValueError):
            continue
        if 0 < last < cutoff:           # no time at all (0): never removed on a guess
            out.append(key)
    return sorted(out)


def wx_calls(db: dict) -> list:
    """ the calls to look up in the inventory """
    return sorted(str(getattr(e, 'call_str', k) or k).upper() for k, e in db.items()
                  if k != 'ALL' and getattr(e, 'TYP', '') == WX_TYP)


LOOKUP_CHUNK = 500


def last_seen_of(store, calls) -> dict:
    """ {CALL: last_seen} of the inventory for calls (store.net_station_get, in chunks); None if the store has no
    station lookup (no inventory) """
    get = getattr(store, 'net_station_get', None)
    if not callable(get):
        return None
    out = {}
    calls = list(calls)
    for i in range(0, len(calls), LOOKUP_CHUNK):
        rows = get(calls[i:i + LOOKUP_CHUNK]) or {}
        for call, row in rows.items():
            last = row.get('last_seen') if isinstance(row, dict) else None
            if last is not None:
                out[str(call).upper()] = last
    return out


def run(user_db, store, days, own_bases=(), now=None) -> int:
    """ the daily job of the running inventory (core/net_inventory/runtime): look up the WX calls, then
    user_db.age_wx; returns the number removed """
    days = age_days(days)
    if not days:
        return 0
    with user_db._lock:
        calls = wx_calls(user_db.db)
    if not calls:
        return 0
    seen = last_seen_of(store, calls)
    bases = frozenset(str(c).upper().split('-')[0] for c in own_bases or () if c)
    return user_db.age_wx(seen, days, now=now, own_bases=bases)
