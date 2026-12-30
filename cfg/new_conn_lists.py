"""
R83 (user bug, KOORDINATION): the two lists of the connect dialog "New connection" - favourites and history - are
the station's (gui_main_parm 'gui_parm_connect_favs' / 'gui_parm_connect_history' of the core). The local window
and a remote GUI of the same station share them; a remote GUI reads and writes them through the facade area
newconn (core/new_conn_ui_port.py), never in the config of its own computer (the entries name the station's ports).

    read()                          {'favs': [entry], 'history': {address string: entry}} - copies
    set_favs(favs)                  the favourites, cleaned (at most FAV_MAX, no double ones)
    set_history(hist)               the whole history (the newest HIST_MAX)
    add_history(key, entry)         one connect: the entry as the newest (an old one of the key moves up)
    del_history(key) / clear_history()
    the form of an entry and the network form: cfg/schema/new_conn.py (names imported here as well)

An entry is a dict of the connect dialog (guiNewConnWin.getNew_ConnHistory): own_call, ssid, dest_call,
address_str, port_id, optional 'local' (a local connect) and 'last' (time of the connect). Every write copies the
area value (copy on write): a reader in another thread never sees a list change under it.
Tk-free, standard library and cfg only (Python >= 3.8).
"""
import threading

from cfg.schema.new_conn import (ENTRY_KEYS, FAV_MAX, FAVS_KEY, HIST_MAX, HISTORY_KEY, KEY_MAX,  # noqa: F401
                                 TEXT_MAX, WIRE_PATH, check_entry, check_key, clean_favs, clean_history,
                                 from_wire, lists_from_wire, tidy_entry, to_wire, wire_lists)

_LOCK = threading.RLock()


def _cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def read() -> dict:
    """ copies of both lists of this station's config """
    with _LOCK:
        parm = _cfg().load_guiPARM_main()
        favs = parm.get(FAVS_KEY) or []
        hist = parm.get(HISTORY_KEY) or {}
        return {'favs': [dict(f) for f in favs if isinstance(f, dict)],
                'history': {str(k): dict(e) for k, e in dict(hist).items() if isinstance(e, dict)}}


def _store(key: str, value):
    cfg = _cfg()
    if key in cfg.load_guiPARM_main():
        cfg.set_guiPARM_main({key: value})          # only this key, under the config's lock
    else:                                           # an old config without the key (set_ takes known keys only)
        parm = cfg.load_guiPARM_main()
        parm[key] = value
        cfg.save_guiPARM_main(parm)


def set_favs(favs) -> list:
    with _LOCK:
        favs = clean_favs(favs)
        _store(FAVS_KEY, favs)
        return favs


def set_history(hist) -> dict:
    with _LOCK:
        hist = clean_history(hist)
        _store(HISTORY_KEY, hist)
        return hist


def add_history(key: str, entry: dict) -> dict:
    with _LOCK:
        key, entry = check_key(key), check_entry(entry)
        hist = read()['history']
        hist.pop(key, None)             # the newest at the end (the dict order is the age)
        hist[key] = entry
        return set_history(hist)


def del_history(key: str) -> bool:
    with _LOCK:
        hist = read()['history']
        if key not in hist:
            return False
        del hist[key]
        set_history(hist)
        return True


def clear_history():
    with _LOCK:
        _store(HISTORY_KEY, {})
