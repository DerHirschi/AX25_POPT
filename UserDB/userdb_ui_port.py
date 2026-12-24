"""
S2 facade of the User-DB (core/ui_port/REGISTRIEREN.md; GUI>KOORDINATION-294 Q8): what the main window reads from
the User-DB, without touching USER_DB itself. The commands userdb.set_axip/set_typ/set_encoding are DEV-Core's
(core/ui_port/conn_port.py).

    query userdb.stations(calls)   {call: {name, typ, dist}} of up to STATIONS_MAX calls (monitor tree and lists);
                                   a call without entry is left out; dist in km, None when unknown
    query userdb.state()           {save_blocked}: the User-DB file could not be read at start, nothing is saved
                                   until the next start (startup notice of the main window, L5)
    query userdb.prmail(call)      the home BBS address (PRmail) of a call, of its base call for an SSID; '' if none
    query userdb.prmail_all()      the home BBS addresses of all SYSOP entries (new message: address list)

The User-DB window (Fern-S2 order 7; all local_only, the window asks the sysop before deleting):
    query userdb.calls(typ='')                sorted calls, all or of one station type
    query userdb.entry(call)                  plain copy of an entry as the window shows it (admin; no password,
                                              only sys_pw_set / bbs_pw_set)
    query userdb.sysop_stations(call)         {typ: [calls]} of a sysop
    query userdb.access(call)                 rights tab: inherited rights, SYS/PRP password (shown to the sysop
                                              as before), telnet and System-Web state (admin)
    command userdb.entry_set(call, fields)    the changed fields of SET_FIELDS (admin)
    command userdb.entry_new(call) / entry_delete(calls) / copy_from_sysop(call, sysop) / save(distances)
    command userdb.prp_password_set, telnet_access_set, telnet_password_clear, sysweb_access_set,
            sysweb_password_clear             (admin; the error key of the rights manager in job_done.error)

The queries above the window part only read and never make an entry. Tk-free.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

STATIONS_MAX = 200          # calls per question (a monitor batch asks for a few dozen)
NAME_MAX = 20               # as PUBLIC_PERSONAL_FIELDS 'name'
TYP_MAX = 15


def _text(value, max_len: int) -> str:
    text = ''.join(ch if ch.isprintable() else ' ' for ch in str(value or ''))
    return ' '.join(text.split())[:max_len]


def _dist(value):
    try:
        km = float(value)
    except (TypeError, ValueError):
        return None
    return round(km, 1) if km > 0 else None         # 0 / -1: no distance known (own locator or theirs missing)


@query('userdb.stations', role='operator', args={'calls': list}, local_only=True)
def _stations(core, calls):
    """ {call: {name, typ, dist}} of the given calls (at most 200); calls without a User-DB entry are left out;
        name of the exact entry or its base call, dist in km or None """
    if len(calls) > STATIONS_MAX:
        raise ValueError(f'at most {STATIONS_MAX} calls')
    udb = core.get_userDB()
    out = {}
    for raw in calls:
        if not isinstance(raw, str) or not raw.strip() or not raw.isascii():
            continue
        call = raw.strip().upper()[:12]
        if call in out:
            continue
        ent = udb.get_entry(call, add_new=False)
        if not ent:
            continue
        out[call] = dict(name=_text(udb._personal(call, 'Name'), NAME_MAX), typ=_text(getattr(ent, 'TYP', ''), TYP_MAX),
                         dist=_dist(getattr(ent, 'Distance', None)))
    return out


@query('userdb.state', role='viewer', local_only=True)
def _state(core):
    """ {save_blocked}: True when the User-DB file could not be read at start (PoPT runs with an empty User-DB and
        saves nothing until the next start) """
    udb = core.get_userDB()
    return dict(save_blocked=getattr(udb, 'save_blocked', False) is True)


@query('userdb.prmail', role='operator', args={'call': str}, local_only=True)
def _prmail(core, call):
    """ the home BBS address (PRmail, e.g. CALL@BBS.#REG.CTRY.CONT) of a call: the exact entry, else its base
        call; '' when unknown (BBS>CORE-14: new message) """
    if not call.strip() or not call.isascii() or len(call) > 12:
        return ''
    return str(core.get_userDB().get_PRmail(call.strip().upper()) or '')


@query('userdb.prmail_all', role='operator', local_only=True)
def _prmail_all(core):
    """ the home BBS addresses of all SYSOP entries, as USER_DB.get_all_PRmail (address list of a new message) """
    return [str(x) for x in core.get_userDB().get_all_PRmail() if x]


# ---------------------------------------------------------------------------------------------------------------
# Fern-S2 order 7: the User-DB window (gui/UserDB) through the facade. The window works on a plain copy of an entry
# (userdb.entry) and sends the fields it changed (userdb.entry_set). Passwords never leave the core as an answer -
# only 'set or not' (sys_pw_set, bbs_pw_set, telnet/System-Web state) - with one exception the window had before:
# the SYS/PRP login password, which the rights tab shows to the sysop in clear (admin, local only).

CALL_MAX = 12
TEXT_MAX = 4000             # Info, CText
FIELD_MAX = 200             # one line fields
CALLS_MAX = 5000            # calls per delete / list
# the fields the window shows (read) - the plain copy of an entry; passwords are not among them
ENTRY_FIELDS = ('call_str', 'Name', 'QTH', 'LOC', 'Distance', 'PRmail', 'Email', 'HTTP', 'Encoding', 'Software',
                'ZIP', 'Land', 'TYP', 'pac_len', 'max_pac', 'last_edit', 'Connects', 'Language', 'Info', 'CText',
                'sys_pw_legacy_popt', 'sys_pw_autologin', 'sys_pw_parm', 'sys_pw_type', 'bbs_pw_type', 'AXIP',
                'Sysop_Call', 'sys_profile_seen', 'prp_handshake_always', 'prp_cli_esc_always', 'prp_auto_login',
                'comp_peer', 'rights', 'blocked', 'Lat', 'Lon')
# the fields the window writes: name -> (type(s), max length or None)
_STR, _INT, _BOOL = (str,), (int,), (bool,)
SET_FIELDS = {
    'Name': (_STR, FIELD_MAX), 'QTH': (_STR, FIELD_MAX), 'LOC': (_STR, 10), 'PRmail': (_STR, FIELD_MAX),
    'Email': (_STR, FIELD_MAX), 'HTTP': (_STR, FIELD_MAX), 'Encoding': (_STR, 40), 'ZIP': (_STR, 40),
    'Land': (_STR, FIELD_MAX), 'Language': (_INT, None), 'pac_len': (_INT, None), 'max_pac': (_INT, None),
    'CText': (_STR, TEXT_MAX), 'Info': (_STR, TEXT_MAX), 'sys_pw_parm': ((list,), 3),
    'sys_pw_autologin': (_BOOL, None), 'sys_pw_legacy_popt': (_BOOL, None), 'sys_pw_type': (_STR, 10),
    'TYP': (_STR, 15), 'Sysop_Call': (_STR, CALL_MAX), 'AXIP': ((list,), 2), 'sys_profile': (_STR, 64),
    'prp_handshake_always': ((bool, type(None)), None), 'prp_cli_esc_always': ((bool, type(None)), None),
    'prp_auto_login': (_BOOL, None), 'comp_peer': (_STR, 20), 'rights': ((str, dict, type(None)), None),
    'blocked': (_BOOL, None),
    # new passwords only (the window takes a new one or 'delete'): '' clears; never answered
    'sys_pw': (_STR, None), 'bbs_pw': (_STR, None), 'bbs_pw_type': (_STR, 10),
}


def _call(value) -> str:
    """ a call as the User-DB keys it (upper case, ASCII, at most 12 characters), else ValueError """
    text = str(value or '').strip().upper()
    if not text or len(text) > CALL_MAX or not text.isascii() or not all(ch.isalnum() or ch == '-' for ch in text):
        raise ValueError(f'no call: {value!r}')
    return text


def _plain_value(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_plain_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain_value(v) for k, v in value.items()}
    return str(value)


def _entry_or_fail(udb, call: str):
    ent = udb.get_entry(call, add_new=False)
    if not ent:
        raise JobFailed(f'{call}: no User-DB entry')
    return ent


def _last_conn_text(value) -> str:
    if value is None:
        return '---'
    if isinstance(value, str):
        return value
    from fnc.str_fnc import conv_time_DE_str
    return conv_time_DE_str(value)


@query('userdb.calls', role='operator', args={'typ': (str, '')}, local_only=True)
def _calls(core, typ):
    """ the calls of the User-DB, sorted; with typ only those of that station type (e.g. SYSOP) """
    udb = core.get_userDB()
    if typ:
        return sorted(str(k) for k in udb.get_keys_by_typ(typ=typ))
    return sorted(str(k) for k in list(udb.db.keys()))


@query('userdb.entry', role='admin', args={'call': str}, local_only=True)
def _entry(core, call):
    """ the plain copy of an entry as the User-DB window shows it, None without entry: the shown fields, last_conn
        as text, sys_profile (the sysop's choice), sys_pw_set / bbs_pw_set (never a password) """
    udb = core.get_userDB()
    ent = udb.get_entry(_call(call), add_new=False)
    if not ent:
        return None
    out = {name: _plain_value(getattr(ent, name, None)) for name in ENTRY_FIELDS}
    parm = list(out.get('sys_pw_parm') or [5, 80])
    out['sys_pw_parm'] = (parm + [5, 80, 'SYS'][len(parm):])[:3]
    axip = out.get('AXIP') or ['', 0]
    out['AXIP'] = [str(axip[0] or ''), int(axip[1] or 0)] if len(axip) == 2 else ['', 0]
    out['last_conn'] = _last_conn_text(getattr(ent, 'last_conn', None))
    out['sys_profile'] = udb.get_sys_profile(ent.call_str) if hasattr(udb, 'get_sys_profile') else ''
    out['sys_pw_set'] = bool(getattr(ent, 'sys_pw', ''))
    out['bbs_pw_set'] = bool(getattr(ent, 'bbs_pw', ''))
    return out


@query('userdb.sysop_stations', role='operator', args={'call': str}, local_only=True)
def _sysop_stations(core, call):
    """ {typ: [calls]} of the entries whose sysop is call (NODE and BBS always there) """
    return _plain_value(core.get_userDB().get_keys_by_sysop(sysop=_call(call)))


def _checked_fields(fields: dict) -> dict:
    out = {}
    for name, value in fields.items():
        spec = SET_FIELDS.get(name)
        if spec is None:
            raise ValueError(f'field {name!r} not writable')
        types, limit = spec
        if isinstance(value, bool) and bool not in types:
            raise ValueError(f'{name}: {type(value).__name__}')
        if not isinstance(value, types):
            raise ValueError(f'{name}: {type(value).__name__}')
        if limit is not None and isinstance(value, (str, list)) and len(value) > limit:
            raise ValueError(f'{name}: too long')
        out[name] = value
    if 'AXIP' in out:
        host, port = out['AXIP']
        if not isinstance(host, str) or len(host) > FIELD_MAX or not isinstance(port, int) or isinstance(port, bool) \
                or not 0 <= port <= 65535:
            raise ValueError('AXIP: [host, port 0-65535]')
        out['AXIP'] = (host, port)
    if 'sys_pw_parm' in out:
        parm = out['sys_pw_parm']
        if len(parm) != 3 or not all(isinstance(v, int) and not isinstance(v, bool) for v in parm[:2]) \
                or not isinstance(parm[2], str) or len(parm[2]) > 20:
            raise ValueError('sys_pw_parm: [int, int, str]')
        out['sys_pw_parm'] = list(parm)
    for name in ('sys_pw', 'bbs_pw'):
        if name in out:
            out[name] = out[name].replace('\r', '').replace('\n', '') if name == 'sys_pw' else out[name]
    return out


@command('userdb.entry_set', role='admin', local_only=True, args={'call': str, 'fields': dict})
def _entry_set(core, call, fields):
    """ the fields the User-DB window changed (SET_FIELDS) into an existing entry, as the window did it: then
        last_edit, position and distance from the locator, the public fields kept by the sysop (source M);
        sys_profile through set_sys_profile; sys_pw / bbs_pw only a new value ('' clears) """
    checked = _checked_fields(fields)
    udb = core.get_userDB()
    ent = _entry_or_fail(udb, _call(call))
    from fnc.str_fnc import conv_time_DE_str
    profile = checked.pop('sys_profile', None)
    for name, value in checked.items():
        setattr(ent, name, value)
    if profile is not None and hasattr(udb, 'set_sys_profile'):
        udb.set_sys_profile(ent.call_str, profile)
    ent.last_edit = conv_time_DE_str()
    udb.set_location_fm_locator(ent.call_str)
    udb.set_distance(ent.call_str)
    note = getattr(udb, 'note_local_edit', None)
    if callable(note):
        note(ent.call_str, 'M')


@command('userdb.entry_new', role='operator', local_only=True, args={'call': str})
def _entry_new(core, call):
    """ a new entry for call (with SSID as given), as the 'new entry' dialog makes it; an existing one stays """
    if not core.get_userDB().get_entry(_call(call), add_new=True, with_ssid=True):
        raise JobFailed(f'{call}: no entry made')


@command('userdb.entry_delete', role='operator', local_only=True, args={'calls': list}, key='')
def _entry_delete(core, calls):
    """ deletes the entries of calls (the window asked the sysop before) """
    if len(calls) > CALLS_MAX:
        raise ValueError(f'at most {CALLS_MAX} calls')
    udb = core.get_userDB()
    for call in calls:
        udb.del_entry(str(call))


@command('userdb.copy_from_sysop', role='operator', local_only=True, args={'call': str, 'sysop': str})
def _copy_from_sysop(core, call, sysop):
    """ fills the empty fields of call from the entry of its sysop (as the window's sysop choice) """
    core.get_userDB().update_var_fm_dbentry(fm_key=_call(sysop), to_key=_call(call))


@command('userdb.save', role='operator', local_only=True, args={'distances': (bool, False)}, slow=True, key='')
def _save(core, distances):
    """ writes the User-DB file (Save / OK of the window); distances=True computes every distance first """
    udb = core.get_userDB()
    if distances:
        udb.set_distance_for_all()
    udb.save_data()


# -- rights tab, telnet and System-Web access (gui/UserDB/guiUserDB_rights, _telnet, _sysweb)
def _rights_manager(core):
    from types import SimpleNamespace
    from UserDB.rights_manager import PRPRightsManager
    return PRPRightsManager(SimpleNamespace(userDB=core.get_userDB()))


@query('userdb.access', role='admin', args={'call': str}, local_only=True)
def _access(core, call):
    """ what the rights tab shows for call: inherited (level, custom or None, from_base: the base call has own
        rights), auth_password (the SYS/PRP login password, shown to the sysop as before), telnet state,
        System-Web state (never a hash) """
    from UserDB.rights_manager import inherited_rights, get_gui_access
    udb = core.get_userDB()
    call = _call(call)
    level, custom = inherited_rights(udb, call)
    base = call.split('-')[0]
    base_entry = udb.get_entry(base, add_new=False) if base != call else None
    rights = _rights_manager(core)
    telnet = rights.get_telnet_state(call) if udb.get_entry(base, add_new=False) else None
    return dict(inherited=dict(level=level, custom=_plain_value(custom), from_base=bool(getattr(base_entry, 'rights',
                                                                                             None))),
                auth_password=str(rights.get_auth_password(call) or ''),
                telnet=_plain_value(telnet), sysweb=_plain_value(get_gui_access(call, udb)))


@command('userdb.prp_password_set', role='admin', local_only=True, args={'call': str, 'password': str})
def _prp_password_set(core, call, password):
    """ the SYS/PRP login password of call (base call; rules of set_prp_password); '' removes it """
    rights = _rights_manager(core)
    if not password:
        rights.clear_prp_password(_call(call), by='gui')
        return
    error = rights.set_prp_password(_call(call), password, by='gui')
    if error:
        raise JobFailed(error)


@command('userdb.telnet_access_set', role='admin', local_only=True,
         args={'call': str, 'mode': str, 'password': (str, '')})
def _telnet_access_set(core, call, mode, password):
    """ telnet access of call (off/password/call), with a new password if given; the error key on refusal """
    if mode not in ('off', 'password', 'call'):
        raise ValueError(f'mode {mode!r}')
    error = _rights_manager(core).set_telnet_access(_call(call), mode, password or None)
    if error:
        raise JobFailed(error)


@command('userdb.telnet_password_clear', role='admin', local_only=True, args={'call': str})
def _telnet_password_clear(core, call):
    """ removes the telnet password of call (base call) """
    _rights_manager(core).clear_telnet_password(_call(call))


@command('userdb.sysweb_access_set', role='admin', local_only=True,
         args={'call': str, 'role': str, 'password': (str, '')})
def _sysweb_access_set(core, call, role, password):
    """ System-Web role of call ('' removes role and password), with a new password if given; error key on
        refusal """
    from UserDB.rights_manager import set_gui_access
    error = set_gui_access(_call(call), role, password or None, user_db=core.get_userDB())
    if error:
        raise JobFailed(error)


@command('userdb.sysweb_password_clear', role='admin', local_only=True, args={'call': str})
def _sysweb_password_clear(core, call):
    """ removes the own System-Web password of call; the role stays """
    from UserDB.rights_manager import clear_gui_password
    error = clear_gui_password(_call(call), user_db=core.get_userDB())
    if error:
        raise JobFailed(error)


# -- overview list and maps (gui/UserDB/guiUserDBoverview, the map of guiUserDB)
SORT_FLAGS = ('call', 'sysop', 'typ', 'loc', 'qth', 'dist', 'land', 'last_conn')
MAP_LIMIT_MAX = 20000       # overview_model.MAP_MAX_LIMITS


@query('userdb.overview', role='operator', args={'sort': (str, 'call'), 'reverse': (bool, False)}, local_only=True)
def _overview(core, sort, reverse):
    """ the rows of the overview list in the order of get_sort_entr(sort, reverse): [call, sysop, typ, locator,
        distance ('n/a' below 0), QTH, country, last connection, name] - all text """
    if sort not in SORT_FLAGS:
        raise ValueError(f'sort {sort!r}')
    from fnc.str_fnc import conv_time_DE_str
    from UserDB.overview_rows import tree_row
    udb = core.get_userDB()
    return [list(tree_row(ent, conv_time_DE_str)) + [str(ent.Name or '')]
            for ent in udb.get_sort_entr(flag_str=sort, reverse=reverse).values()]


def _symbol(core, call: str) -> list:
    get_ais = getattr(core, 'get_aprs_ais', None)
    ais = get_ais() if callable(get_ais) else None
    if not hasattr(ais, 'get_symbol_fm_node_tab'):
        return ['', '']
    symbol = ais.get_symbol_fm_node_tab(call) or ('', '')
    return [str(x) for x in symbol] if isinstance(symbol, (tuple, list)) else [str(symbol), '']


@query('userdb.map_points', role='operator', args={'limit': int}, local_only=True)
def _map_points(core, limit):
    """ {points: [[call, lat, lon, typ, [symbol table, symbol]]], total}: the stations with a place, connected
        last first, at most limit (overview_model.pick_markers); total = all stations with a place """
    if not 1 <= limit <= MAP_LIMIT_MAX:
        raise ValueError(f'limit 1-{MAP_LIMIT_MAX}')
    from UserDB.overview_rows import pick_markers
    udb = core.get_userDB()
    data = udb.get_database()

    def located(key):
        ent = data.get(key)
        if ent is None:
            return None
        lat, lon, _loc = udb.get_location(ent.call_str)
        return (lat, lon) if (lat or lon) else None
    chosen, total = pick_markers(list(udb.get_sort_entr(flag_str='last_conn', reverse=False)), located, limit)
    points = []
    for key, lat, lon in chosen:
        call = data[key].call_str
        points.append([call, float(lat), float(lon), str(udb.get_typ(call) or ''), _symbol(core, call)])
    return dict(points=points, total=total)


@query('userdb.location', role='operator', args={'call': str}, local_only=True)
def _location(core, call):
    """ [lat, lon, locator, typ, [symbol table, symbol]] of call; [0, 0, '', '', ['', '']] when unknown """
    udb = core.get_userDB()
    call = _call(call)
    lat, lon, loc = udb.get_location(call)
    return [float(lat or 0), float(lon or 0), str(loc or ''), str(udb.get_typ(call) or ''), _symbol(core, call)]
