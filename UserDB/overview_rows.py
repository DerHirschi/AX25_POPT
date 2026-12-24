"""User-DB rows and map markers as plain data, Tk-free: shared by the overview window (gui/UserDB/overview_model)
and the S2 facade (UserDB/userdb_ui_port.py). Moved from gui/UserDB/overview_model (Fern-S2 order 7, no change)."""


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
