"""Tk-free helpers for GUI tables (DEV-GUI G3): decide cheaply whether a table must be redrawn."""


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
