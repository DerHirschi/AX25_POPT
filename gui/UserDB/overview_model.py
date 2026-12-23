"""User DB overview (gui/UserDB/guiUserDBoverview.py), Tk-free: the live filter of the list and the cap of the
map markers (KOORDINATION>USERDB-31/34 b and c), and since USERDB-47 (R43, code rework without a visible change)
the rows of the list, the marker icon choice and the map frame of a connection line.
Config: gui_main_parm.gui_parm_userdb_map_max."""
MAP_MAX_KEY = 'gui_parm_userdb_map_max'
MAP_MAX_DEFAULT = 1000          # factory value (decision 2026-12-22)
MAP_MAX_LIMITS = (10, 20000)


def norm_map_max(value) -> int:
    """ stored or typed value -> a valid cap; anything unreadable gives the factory value """
    try:
        value = int(str(value).strip())
    except (TypeError, ValueError):
        return MAP_MAX_DEFAULT
    return min(max(value, MAP_MAX_LIMITS[0]), MAP_MAX_LIMITS[1])


def row_matches(ent, text: str) -> bool:
    """ live filter: text (case ignored) in call, name, QTH or locator; '' matches every entry """
    text = str(text or '').strip().upper()
    if not text:
        return True
    for att in ('call_str', 'Name', 'QTH', 'LOC'):
        value = getattr(ent, att, '')
        if value and text in str(value).upper():
            return True
    return False


def pick_markers(entries, located, limit: int):
    """ entries: newest connection first (UserDB.get_sort_entr('last_conn', False)); located(call) ->
        (lat, lon) or None. Returns ([(call, lat, lon), ...] at most limit, number of entries with a place). """
    chosen, total = [], 0
    for call in entries:
        place = located(call)
        if not place:
            continue
        total += 1
        if len(chosen) < limit:
            chosen.append((call, place[0], place[1]))
    return chosen, total


# ---------------------------------------------------------------- list rows (USERDB-47)
def last_conn_text(value, conv_time) -> str:
    """ last_conn is stored as text; only a datetime goes through conv_time (conv_time_DE_str logs two warnings
        for every text value) """
    if value is None:
        return ''
    if isinstance(value, str):
        return value
    return conv_time(value)


def tree_row(ent, conv_time) -> tuple:
    """ one row: call, sysop, type, locator, distance (n/a below 0), QTH, country, last connection """
    distance = round(ent.Distance)
    return (f'{ent.call_str}', f'{ent.Sysop_Call}', f'{ent.TYP}', f'{ent.LOC}',
            f"{'n/a' if distance < 0 else distance}", f'{ent.QTH}', f'{ent.Land}',
            last_conn_text(ent.last_conn, conv_time))


def tree_rows(data: dict, text: str, conv_time) -> list:
    """ rows of the sorted entries ({key: entry}) the live filter lets through, in their order """
    text = str(text or '').strip().upper()
    if not text:
        return [tree_row(ent, conv_time) for ent in data.values()]
    return [tree_row(ent, conv_time) for ent in data.values() if row_matches(ent, text)]


# ---------------------------------------------------------------- map (USERDB-47)
DEFAULT_ICON_KEY = ('\\', 'X')
TYPE_ICON_KEY = {'BBS': '/B', 'NODE': '/r', 'SYSOP': '/y'}


def marker_icon(icons: dict, symbol, stat_typ):
    """ marker icon from the 24 px APRS table: the symbol of the node table, else (only with no default icon in
        the table) by station type, else the default. As before the rework: the symbol lookup falls back to the
        default, so with a default icon the type is never asked. """
    default = icons.get(DEFAULT_ICON_KEY, None)
    icon = icons.get(symbol, default)
    if icon:
        return icon
    if stat_typ:
        key = TYPE_ICON_KEY.get(stat_typ)
        return icons.get(key, default) if key else default
    return default


def path_frame(own, target):
    """ map frame for the line own -> target: ((north, west), (south, east)) with 10 % padding, at least 0.001 deg """
    min_lat, max_lat = min(own[0], target[0]), max(own[0], target[0])
    min_lon, max_lon = min(own[1], target[1]), max(own[1], target[1])
    padding = 0.1 * max(max_lat - min_lat, max_lon - min_lon, 0.01)
    return (max_lat + padding, min_lon - padding), (min_lat - padding, max_lon + padding)
