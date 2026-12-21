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
