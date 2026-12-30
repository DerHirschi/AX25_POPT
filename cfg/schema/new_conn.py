"""
R83 (user bug, KOORDINATION): the form of the two lists of the connect dialog "New connection" - favourites and
history (gui_main_parm 'gui_parm_connect_favs' / 'gui_parm_connect_history'). Pure: no config, no state; the store
is cfg/new_conn_lists.py (the core), the facade core/new_conn_ui_port.py (newconn.*), the GUI's side
gui/new_conn_lists.py - both check an entry here. No area of the settings tree (cfg/cfg_schema.HELPER_MODULES).

    check_entry(entry) / check_key(path)    an entry / a history path: ValueError when it is none
    tidy_entry(entry)               an entry of a config (older fields left out)
    clean_favs / clean_history      the stored form of a whole list
    to_wire / from_wire / wire_lists / lists_from_wire    the network form: address_str is 'target' there

An entry is a dict of the connect dialog (guiNewConnWin.getNew_ConnHistory): own_call, ssid, dest_call,
address_str, port_id, optional 'local' (a local connect) and 'last' (time of the connect).
Standard library only (Python >= 3.8).
"""
from collections.abc import Mapping

FAVS_KEY = 'gui_parm_connect_favs'
HISTORY_KEY = 'gui_parm_connect_history'
FAV_MAX = 20                # gui/new_conn_model.FAV_MAX (F3)
HIST_MAX = 100              # gui/guiNewConnWin.CONN_HISTORY_MAX (cleanup 13g)
KEY_MAX = 128               # an address string: destination and up to 8 digis
TEXT_MAX = 128
ENTRY_KEYS = {'own_call': str, 'ssid': int, 'dest_call': str, 'address_str': str, 'port_id': int,
              'local': bool, 'last': float}

# on the wire (newconn.*) the AX.25 path is 'target': a key 'address...' is an address for the network's mask
# (core/ui_port/leaks.ADDR_KEY - IP / host), but this one only holds calls (destination and digis), never an IP
WIRE_PATH = 'target'

def to_wire(entry: dict) -> dict:
    out = {k: v for k, v in entry.items() if k != 'address_str'}
    out[WIRE_PATH] = entry.get('address_str', '')
    return out


def from_wire(entry) -> dict:
    """ an entry from the network: 'target' back to address_str, then check_entry (ValueError) """
    if isinstance(entry, Mapping):
        entry = dict(entry)             # arguments and answers may come frozen
    if not isinstance(entry, dict) or 'address_str' in entry:
        raise ValueError(f'entry: a dict with {WIRE_PATH}, no address_str')
    out = {k: v for k, v in entry.items() if k != WIRE_PATH}
    out['address_str'] = entry.get(WIRE_PATH, '')
    return check_entry(out)


def wire_lists(value: dict) -> dict:
    """ read() for the network """
    return {'favs': [to_wire(f) for f in value['favs']],
            'history': {k: to_wire(e) for k, e in value['history'].items()}}


def lists_from_wire(value) -> tuple:
    """ (favs, history) of an answer of newconn.lists; entries that are none left out """
    favs, hist = [], {}
    for ent in (value or {}).get('favs') or ():
        try:
            favs.append(from_wire(ent))
        except ValueError:
            continue
    for key, ent in dict((value or {}).get('history') or {}).items():
        try:
            hist[check_key(key)] = from_wire(ent)
        except ValueError:
            continue
    return clean_favs(favs), clean_history(hist)


def check_key(path) -> str:
    """ a history path (the key of the history: destination and digis) """
    if not isinstance(path, str) or not path.strip() or len(path) > KEY_MAX:
        raise ValueError(f'path: an address string of 1..{KEY_MAX} characters')
    return path


def check_entry(entry) -> dict:
    """ a list entry as the dialog writes it; anything else ValueError (from the network: never stored) """
    if not isinstance(entry, dict) or not entry.get('address_str'):
        raise ValueError('entry: a dict with address_str')
    out = {}
    for name, value in entry.items():
        kind = ENTRY_KEYS.get(name)
        if kind is None:
            raise ValueError(f'entry: unknown field {name!r}')
        if kind is float and type(value) is int:
            value = float(value)
        if kind is int and type(value) is str and value.lstrip('-').isdigit():
            value = int(value)          # old history entries keep the SSID as a string (PRIO 28)
        if type(value) is not kind:
            raise ValueError(f'entry: {name} must be {kind.__name__}')
        if kind is str and len(value) > TEXT_MAX:
            raise ValueError(f'entry: {name} longer than {TEXT_MAX}')
        out[name] = value
    return out


def tidy_entry(entry) -> dict:
    """ the stored form of an entry of this computer's config: unknown fields left out (older versions), the rest
    as check_entry wants it; ValueError when it is no entry at all """
    if not isinstance(entry, dict):
        raise ValueError('entry: a dict')
    return check_entry({k: v for k, v in entry.items() if k in ENTRY_KEYS})


def _same(a: dict, b: dict) -> bool:
    keys = ('address_str', 'port_id', 'own_call')
    return all(str(a.get(k, '')).upper() == str(b.get(k, '')).upper() for k in keys)


def clean_favs(favs) -> list:
    """ the stored form: valid entries only, no double ones, at most FAV_MAX """
    out = []
    for ent in favs if isinstance(favs, (list, tuple)) else ():
        try:
            ent = tidy_entry(ent)
        except ValueError:
            continue
        if not any(_same(ent, o) for o in out):
            out.append(ent)
    return out[:FAV_MAX]


def clean_history(hist) -> dict:
    """ valid entries only, the newest HIST_MAX (dict order: oldest first) """
    out = {}
    for key, ent in (hist.items() if isinstance(hist, dict) else ()):
        try:
            out[check_key(key)] = tidy_entry(ent)
        except ValueError:
            continue
    for key in list(out)[:max(0, len(out) - HIST_MAX)]:
        del out[key]
    return out
