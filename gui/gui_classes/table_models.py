"""Tk-free helpers for GUI tables (DEV-GUI G3): decide cheaply whether a table must be redrawn."""


def side_mh_key(entries) -> tuple:
    """Change key of the MH list in the side bar (MyHeard entries, newest first).

    The side bar compared the lists of MyHeard objects: the core updates an entry in place, so a station heard
    again while it already was the newest kept the same list - its time and packet count stood still in the
    table (PRIO 28). The key has the shown values of every entry.
    """
    key = []
    for ent in entries:
        key.append((getattr(ent, 'own_call', ''), getattr(ent, 'last_seen', None), getattr(ent, 'pac_n', 0),
                    getattr(ent, 'distance', -1), getattr(ent, 'port', ''), tuple(getattr(ent, 'route', ()) or ())))
    return tuple(key)


def traces_change_key(traces: dict) -> tuple:
    """Change key of the APRS tracer traces {call: deque(packets)}.

    Was len(str(traces)) in the side bar: that formats every stored packet (up to 100 per call) on each
    tick. This key is O(calls): it changes when a call is added/removed or a packet is appended
    (new last packet object; the deque length alone stays at maxlen once it is full).
    """
    key = []
    for call, packs in traces.items():
        try:
            last = packs[-1]
        except (IndexError, TypeError, KeyError):
            last = None
        key.append((call, len(packs) if hasattr(packs, '__len__') else 0, id(last)))
    return tuple(key)


TRACE_MAX_AGE_S = 24 * 3600         # the side bar shows the traces of the last day


def side_mh_rows(rows) -> list:
    """Rows of the side bar MH table from the S2 snapshot mh_recent ([{call, last_seen (epoch), distance, port,
    pac_n, route, dx_alarm}], newest first, GUI-177): [((HH:MM:SS, call, distance, port, pac_n, 'route'), dx_alarm)]
    - the time as the side bar showed it (MyHeard.last_seen, local time); no time: empty."""
    import time
    out = []
    for row in rows or ():
        seen = row.get('last_seen') or 0
        shown = time.strftime('%H:%M:%S', time.localtime(float(seen))) if seen else ''
        out.append(((shown, str(row.get('call', '') or ''), f"{row.get('distance', -1)}", f"{row.get('port', '')}",
                     f"{row.get('pac_n', 0)}", ' '.join(str(d) for d in row.get('route') or ())),
                    bool(row.get('dx_alarm'))))
    return out


def connect_rows(rows, now=None) -> list:
    """Rows of the side tab 'Connects' from the S2 snapshot connections (DEV-Core CORE-100, one row per connection,
    also every one on channel 0): [(key, values, icon_key, bell)] in its order - values (ch, to, station, port, typ,
    duration H:MM:SS); a digipeater link has the DIGI icon whatever its typ text says (GUI-177)."""
    import datetime
    import time
    from cfg.constant import CLI_TYP_DIGI
    from gui.guiMain.conn_icons import side_icon_key
    now = time.time() if now is None else now
    out = []
    for row in rows or ():
        start = float(row.get('conn_start') or 0)
        shown = str(datetime.timedelta(seconds=int(max(now - start, 0)))) if start else ''
        typ = str(row.get('typ', '') or '')
        values = (int(row.get('ch', 0) or 0), str(row.get('to_call', '')), str(row.get('my_call', '')),
                  int(row.get('port_id', 0) or 0), typ, shown)
        icon = side_icon_key(CLI_TYP_DIGI if row.get('digi') else typ, bool(row.get('link')),
                             router=bool(row.get('router')))        # GUI-314: node interlink
        out.append((str(row.get('key')), values, icon, bool(row.get('bell'))))
    return out


def trace_rows(rows, now=None) -> list:
    """Rows of the side bar tracer table from the S2 snapshot aprs.traces ([{call, port_id, distance, path,
    rx_time (epoch)}], newest first): (HH:MM:SS, call, port_id, distance, 'path, path'), traces of the last day."""
    import time
    now = time.time() if now is None else now
    out = []
    for row in rows or ():
        rx = float(row.get('rx_time') or 0)
        call = str(row.get('call', '') or '')
        if not call or not rx or now - rx >= TRACE_MAX_AGE_S:
            continue
        out.append((time.strftime('%H:%M:%S', time.localtime(rx)), call, row.get('port_id', -1),
                    row.get('distance', 0), ', '.join(row.get('path') or ())))
    return out
