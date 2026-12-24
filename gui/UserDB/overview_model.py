"""User DB overview (gui/UserDB/guiUserDBoverview.py), Tk-free: the live filter of the list and the cap of the
map markers (KOORDINATION>USERDB-31/34 b and c), and since USERDB-47 (R43, code rework without a visible change)
the rows of the list, the marker icon choice and the map frame of a connection line.
Config: gui_main_parm.gui_parm_userdb_map_max."""
from UserDB.overview_rows import last_conn_text, pick_markers, tree_row  # noqa: F401  (moved, order 7)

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


# ---------------------------------------------------------------- list rows (USERDB-47)
def facade_rows(rows: list, text: str) -> list:
    """ Fern-S2 order 7: rows of userdb.overview ([8 shown columns..., name]) the live filter lets through, as
        tree_rows: text (case ignored) in call, name, QTH or locator; the 8 shown columns """
    text = str(text or '').strip().upper()
    out = []
    for row in rows:
        if text and not any(text in str(row[i] or '').upper() for i in (0, 8, 5, 3) if i < len(row)):
            continue
        out.append(tuple(str(v) for v in row[:8]))
    return out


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
    """ marker icon from the 24 px APRS table: the symbol of the node table, else by station type (BBS, NODE,
        SYSOP), else the default. Before USERDB-49 the symbol lookup fell back to the default, so a station
        without a symbol never got its type icon. """
    default = icons.get(DEFAULT_ICON_KEY, None)
    icon = icons.get(symbol) if symbol else None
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
