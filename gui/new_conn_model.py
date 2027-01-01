"""
PRIO 142 (user, R75): the connect dialog (gui/guiNewConnWin.py) with favourites and the history as lists - the
Tk-free part. Decisions (Koordination 28.12., berichte/SKIZZE_PRIO142C_NEUE_VERBINDUNG.md):
    F1 window about 840x320, two columns, no tabs, no folding
    F2 own via field; 'MD7USR MD9DIG' typed into the destination still works (split when the field is left)
    F3 at most 20 favourites, order by hand (Ctrl+Up/Down, right click 'up' / 'down')
    F4 one click on a list row fills the form, a double click fills it and connects
    (b) without an own call from the history the sysop call is the default (first USER station, as the wizards)

A favourite has the form of a history entry (guiNewConnWin.getNew_ConnHistory: own_call, ssid, dest_call,
address_str, port_id, 'local' for a local connect). It lives in gui_main_parm 'gui_parm_connect_favs' (a list,
RUNTIME_SUBKEYS: always the local values, an import keeps them). R83: they are the station's - the remote GUI
reads and writes those of the remote station (gui/new_conn_lists.py, newconn.*), never its own computer's.
History entries get 'last' (time of the connect) when written; old ones without it stand at the end.
Python >= 3.8.
"""
import time

FAV_MAX = 20            # F3
MAX_VIA = 8             # core/ui_port/conn_port.MAX_VIA: AX.25 has at most 8 digipeaters
FAVS_KEY = 'gui_parm_connect_favs'
LOCAL_PORT_ID = -1      # gui/new_conn_local.LOCAL_PORT_ID


def split_target(text: str) -> tuple:
    """ 'md7usr md9dig' -> ('MD7USR', ['MD9DIG']): the first call is the destination, the rest the path """
    calls = [c for c in str(text or '').upper().split(' ') if c]
    return (calls[0], calls[1:]) if calls else ('', [])


def join_target(dest: str, via) -> str:
    """ the address string of the history key and of chan.connect's check ('MD7USR MD9DIG') """
    calls = split_target(dest)
    vias = [c for v in (via or ()) for c in str(v or '').upper().split(' ') if c]
    return ' '.join(([calls[0]] if calls[0] else []) + calls[1] + vias)


def via_of(entry) -> list:
    """ the digis of an entry's address string """
    return split_target((entry or {}).get('address_str', ''))[1]


def same(a, b) -> bool:
    """ a favourite is the same target: address string (with path), port and own call """
    keys = ('address_str', 'port_id', 'own_call')
    return all(str((a or {}).get(k, '')).upper() == str((b or {}).get(k, '')).upper() for k in keys)


def clean_favs(favs) -> list:
    """ the stored list: dicts only, no double ones, at most FAV_MAX (a bad config never breaks the dialog) """
    out = []
    for ent in favs if isinstance(favs, (list, tuple)) else ():
        if isinstance(ent, dict) and ent.get('address_str') and not any(same(ent, o) for o in out):
            out.append(dict(ent))
    return out[:FAV_MAX]


def add_fav(favs: list, entry: dict) -> tuple:
    """ (list, why): the entry at the end; why 'full' (FAV_MAX) or 'known' (already there, list unchanged) """
    favs = clean_favs(favs)
    if any(same(entry, f) for f in favs):
        return favs, 'known'
    if len(favs) >= FAV_MAX:
        return favs, 'full'
    return favs + [dict(entry)], ''


def remove_fav(favs: list, index: int) -> list:
    favs = clean_favs(favs)
    if 0 <= index < len(favs):
        del favs[index]
    return favs


def move_fav(favs: list, index: int, step: int) -> tuple:
    """ (list, new index): F3, the order by hand; at an end nothing moves """
    favs = clean_favs(favs)
    new = index + step
    if not (0 <= index < len(favs) and 0 <= new < len(favs)):
        return favs, index
    favs[index], favs[new] = favs[new], favs[index]
    return favs, new


def stamp(entry: dict, now=None) -> dict:
    """ a history entry as written after a connect: with 'last' """
    out = dict(entry)
    out['last'] = float(time.time() if now is None else now)
    return out


def history_rows(hist: dict) -> list:
    """ [(key, entry)] newest first: by 'last'; entries without it keep their order (newest last in the dict)
    behind the stamped ones """
    items = list((hist or {}).items())
    stamped = [(k, e) for k, e in items if isinstance(e, dict) and isinstance(e.get('last'), (int, float))]
    old = [(k, e) for k, e in items if (k, e) not in stamped]
    stamped.sort(key=lambda ke: ke[1]['last'], reverse=True)
    return stamped + list(reversed(old))


def port_label(ports: dict, port_id) -> str:
    """ 'Nr Name' of a port of the 'ports' snapshot; a local connect: local_word """
    row = (ports or {}).get(port_id) or {}
    name = str(row.get('name', '') or '')
    return f'{port_id} {name}'.strip() if row else str(port_id)


def row_values(entry: dict, ports: dict, local_word: str, kind: str = '') -> tuple:
    """ (destination, via or type, port) of a list row """
    dest = str((entry or {}).get('dest_call', '') or split_target((entry or {}).get('address_str', ''))[0])
    local = (entry or {}).get('local') is True
    via = '' if local else ' '.join(via_of(entry))          # 'MD3BOX (LOKAL)' is no path
    port = local_word if local else port_label(ports, (entry or {}).get('port_id'))
    return dest, (f'via {via}' if via else kind), port


def fav_refusal(entry: dict, operator: bool, ports_ok, own_ok) -> str:
    """ why a favourite cannot connect here ('' = it can): for the remote GUI's operator (R74 G4) a local
    connect, a port without an account call or a foreign own call; anywhere a port that is gone.
    ports_ok(port_id) -> bool, own_ok(call) -> bool """
    entry = entry or {}
    if entry.get('local') is True:
        return 'local' if operator else ''
    if not ports_ok(entry.get('port_id')):
        return 'port'
    if operator and not own_ok(str(entry.get('own_call', '') or '')):
        return 'call'
    return ''


def sysop_call(stations) -> str:
    """ (b) base call of the first USER (sysop) station, '' without one (core/wizard/bbs_wizard.sysop_call) """
    users = sorted(str(call or '').strip().upper() for call, cfg in dict(stations or {}).items()
                   if str((cfg or {}).get('stat_parm_cli', '')).upper() == 'USER')
    return users[0].split('-')[0] if users else ''


def default_own_call(options, sysop: str) -> str:
    """ (b) the sysop call when it is a station of the port (also with an SSID there), else the first call """
    opts = [str(o) for o in options or () if o]
    sysop = str(sysop or '').upper()
    for opt in opts:
        if sysop and opt.upper().split('-')[0] == sysop:
            return opt
    return opts[0] if opts else ''


# ------------------------------------------------------------ (a) SSID for 'Local (internal)'
# Koordination 28.12.: beside the own call an SSID choice with only the SSIDs an own station has - a local link
# goes to own stations only (core/routing/local_link.find_station compares the call exactly); no free field.

def _base_ssid(call: str) -> tuple:
    base, _sep, ssid = str(call or '').strip().upper().partition('-')
    return base, (int(ssid) if ssid.isdigit() else 0)


def local_bases(calls) -> list:
    """ the base calls of the own stations, in their order: 'MD1XYZ', 'MD1XYZ-2' -> ['MD1XYZ'] """
    out = []
    for call in calls or ():
        base = _base_ssid(call)[0]
        if base and base not in out:
            out.append(base)
    return out


def local_ssids(calls, base: str) -> list:
    """ the SSIDs ('0' = none) under which an own station of the base call exists, sorted """
    base = str(base or '').upper()
    return [str(n) for n in sorted({_base_ssid(c)[1] for c in calls or () if _base_ssid(c)[0] == base})]


def local_call(base: str, ssid) -> str:
    """ 'MD1XYZ' + '2' -> 'MD1XYZ-2'; SSID 0 or empty: the base call """
    base = str(base or '').strip().upper()
    ssid = str(ssid or '').strip()
    return f'{base}-{int(ssid)}' if ssid.isdigit() and int(ssid) else base
