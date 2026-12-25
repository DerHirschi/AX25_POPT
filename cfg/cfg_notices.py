"""
Config notices for the user (Lücken-Audit R42 Teil 2, L3/L4, KOORDINATION>CONFIG-42).

L3: a main, station, port or partner config that cannot be read is replaced by the factory values or left out,
    the copy <file>.bad-<time> lay silently in the data folder, and the next save overwrites the old values.
L4: a config file that is not written (disk full, no rights) was only in the log; after a restart the changes
    are gone.

The config is loaded long before the GUI exists, so a notice is kept here until a sink takes it (the core sets
one when the GUI is attached: monitor system message); later notices go to the sink at once. A notice with a
throttle key comes at most once per THROTTLE_S (a disk that stays full). Standard library only, no Tk.
Texts: cfg/string_tab_config.py (cfg_note_*), 11 languages; the sink formats them in the GUI language.
"""
import threading
import time

THROTTLE_S = 600.0
PENDING_MAX = 32



class _Notices:
    """ the state behind add/set_sink: made at the first use (importing this module holds nothing, CONFIG-86) """
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = []       # [(key, args)] until a sink is set
        self.sink = None
        self.last = {}          # throttle key -> monotonic time of the last notice


_STATE = {}


def _notices() -> _Notices:
    # dict.setdefault is atomic: every thread gets the same object, also at the very first call
    return _STATE.get('n') or _STATE.setdefault('n', _Notices())


def add(key: str, *args, throttle=None) -> bool:
    """ One notice (string table key, format arguments). False if it was throttled or dropped. """
    now = time.monotonic()
    st = _notices()
    with st.lock:
        if throttle is not None:
            last = st.last.get(throttle)
            if last is not None and now - last < THROTTLE_S:
                return False
            st.last[throttle] = now
        sink = st.sink
        if sink is None:
            if len(st.pending) >= PENDING_MAX:
                return False
            st.pending.append((key, tuple(args)))
            return True
    try:
        sink(key, tuple(args))
    except Exception:       # a notice never breaks loading or saving; the log line is already written
        return False
    return True


def set_sink(sink):
    """ sink(key, args) shows a notice; the notices kept so far are handed over first. None: keep them again. """
    st = _notices()
    with st.lock:
        st.sink = sink
        pending = list(st.pending) if sink is not None else []
        if sink is not None:
            st.pending.clear()
    for key, args in pending:
        try:
            sink(key, args)
        except Exception:
            pass            # a broken sink must not stop the other notices; each is in the log already


def pending() -> list:
    st = _notices()
    with st.lock:
        return list(st.pending)


def reset():
    """ Tests: no sink, nothing kept, no throttle. """
    st = _notices()
    with st.lock:
        st.sink = None
        st.pending.clear()
        st.last.clear()
