"""User DB overview (gui/UserDB/guiUserDBoverview.py), Tk-free: the live filter of the list and the cap of the
map markers (KOORDINATION>USERDB-31/34 b and c). Config: gui_main_parm.gui_parm_userdb_map_max."""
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
