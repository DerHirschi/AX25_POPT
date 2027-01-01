"""
S2 facade of the User-DB (core/ui_port/REGISTRIEREN.md; GUI>KOORDINATION-294 Q8): what the main window reads from
the User-DB, without touching USER_DB itself. The commands userdb.set_axip/set_typ/set_encoding are DEV-Core's
(core/ui_port/conn_port.py).

    query userdb.stations(calls)   {call: {name, typ, dist}} of up to STATIONS_MAX calls (monitor tree and lists);
                                   a call without entry is left out; dist in km, None when unknown
    query userdb.state()           {save_blocked, peer_params_learning}: the User-DB file could not be read at
                                   start, nothing is saved until the next start (startup notice of the main
                                   window, L5); peer parameters are learned (db_maint_cfg peer_params)
    query userdb.prmail(call)      the home BBS address (PRmail) of a call, of its base call for an SSID; '' if none
    query userdb.prmail_all()      the home BBS addresses of all SYSOP entries (new message: address list)
    query userdb.axip(call)        {host, port} proposal for a forward partner, {} without (admin)
    query userdb.bbs_pw_set(calls) {call: bool} a BBS password is stored - never the password (admin)
    query userdb.locations(calls)  {call: [lat, lon, locator]} of known places (forward path plot)

The User-DB window (Fern-S2 order 7; all local_only, the window asks the sysop before deleting):
    query userdb.calls(typ='')                sorted calls, all or of one station type
    query userdb.entry(call)                  plain copy of an entry as the window shows it (admin; no password,
                                              only sys_pw_set / bbs_pw_set)
    query userdb.sysop_stations(call)         {typ: [calls]} of a sysop
    query userdb.access(call)                 rights tab: inherited rights, SYS password (shown to the sysop as
                                              before), prp_set (N169: the PRP one is a hash, never shown), telnet
                                              and System-Web state (with remote_locked) (admin)
    command userdb.entry_set(call, fields)    the changed fields of SET_FIELDS (admin)
    command userdb.entry_new(call) / entry_delete(calls) / copy_from_sysop(call, sysop) / save(distances)
    command userdb.prp_password_set, sys_password_set, telnet_access_set, telnet_password_clear, sysweb_access_set,
            sysweb_password_clear             (admin; the error key of the rights manager in job_done.error)
    query userdb.sys_profiles()               the system profile ids for the window's choice (admin, slow)
    query userdb.own_position()               {lat, lon} of the own station (APRS config) - only these two
    query userdb.conn_history(call, skip=0)   {rows, more}: a page of CONN_HIST_ROWS_MAX connections of a base call,
                                              newest first by page (skip the skip newest), plain rows (CONN_HIST_FIELDS,
                                              texts bounded; slow: the MH database); the tab loads all pages
    query userdb.symbols(calls)               {call: APRS symbol} for the overview list
    query userdb.overview_page(sort, reverse, start=0, lead=False) / calls_page(typ='', start=0)
                                              R75 (TW-P147-2): {rows|calls, next, total} - one page of at most
                                              PAGE_BYTES on the wire from position start; next = start of the next
                                              page, -1 at the end. userdb.overview / calls refuse an answer larger
                                              than PAGE_BYTES (the window loads pages); map_points cuts its points
                                              to PAGE_BYTES ('cut': how many left out). lead=True: a page of at
                                              most LEAD_BYTES (the first picture of the window, TW-P147-7)
    query userdb.mail_state(call)             mail access: {access, pw_set, pw_date}, never the hash (admin)
    command userdb.mail_access_set(call, on) / mail_pw_set(call, password) / mail_pw_clear(call)

The queries above the window part only read and never make an entry. Tk-free.
"""
import json
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query
from UserDB.userdb_fields import OWN_CALL_BLOCK, CALL_MAX, TEXT_MAX, FIELD_MAX, SYS_PW_MAX, CALLS_MAX, ENTRY_FIELDS, \
    SET_FIELDS, ONE_LINE_FIELDS, PAC_LEN_RANGE, MAX_PAC_RANGE, TN_ACCESS_MODES, ANSI_MODES, \
    CONN_HIST_ROWS_MAX, CONN_HIST_SKIP_MAX, SYMBOLS_MAX, SYMBOL_TEXT_MAX, CONN_HIST_TEXT_MAX, CONN_HIST_VIA_MAX, CONN_HIST_FIELDS     # noqa: F401 (the window's lists)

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


@query('userdb.distance', role='operator', args={'calls': list}, local_only=True)
def _distance(core, calls):
    """ {call: km or None} for every call asked (at most 200; not a call: left out) - the monitor rows (R56,
        USERDB-67); the distance of the exact entry, as UserDB.get_distance; never a place or locator. A dict
        lookup per call: fast enough for a monitor batch without a cache """
    if len(calls) > STATIONS_MAX:
        raise ValueError(f'at most {STATIONS_MAX} calls')
    udb = core.get_userDB()
    out = {}
    for raw in calls:
        if not isinstance(raw, str) or not raw.strip() or not raw.isascii():
            continue
        call = raw.strip().upper()[:CALL_MAX]
        if call not in out:
            ent = udb.get_entry(call, add_new=False)
            out[call] = _dist(getattr(ent, 'Distance', None)) if ent else None
    return out


@query('userdb.state', role='viewer', local_only=True)
def _state(core):
    """ {save_blocked}: True when the User-DB file could not be read at start (PoPT runs with an empty User-DB and
        saves nothing until the next start) """
    udb = core.get_userDB()
    from cfg.popt_config import POPT_CFG
    maint = POPT_CFG.get_db_maint_cfg() or {}
    return dict(save_blocked=getattr(udb, 'save_blocked', False) is True,
                peer_params_learning=bool(maint.get('peer_params', True)))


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

# the field lists and limits of the window: UserDB/userdb_fields.py (pure, the GUI imports them)
_HOST_CHARS = frozenset('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:[]')
_RIGHT_NAME_MAX = 40
_RIGHT_NAMES_MAX = 500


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
    return _whole(_all_calls(core, typ), 'userdb.calls_page')


def _all_calls(core, typ) -> list:
    udb = core.get_userDB()
    if typ:
        return sorted(str(k) for k in udb.get_keys_by_typ(typ=typ))
    return sorted(str(k) for k in list(udb.db.keys()))


@query('userdb.calls_page', role='operator', args={'typ': (str, ''), 'start': (int, 0)}, local_only=True)
def _calls_page(core, typ, start):
    """ R75: one page of userdb.calls - {calls, next, total} """
    calls = _all_calls(core, typ)
    page, nxt = _page(calls, start)
    return dict(calls=page, next=nxt, total=len(calls))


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
    out['mail_hint'] = _mail_hint(ent)
    g = str(getattr(ent, 'heard_reported', '') or '')
    out['heard_reported'] = g if len(g) == 6 and g.isdigit() else ''    # PRIO 122 S3a field G, read only
    # B22 (P79): the user's own opt-in for game invitations, of the base call; the sysop sees it, may only reset it
    get_invite = getattr(udb, 'get_game_invite', None)
    out['game_invite'] = get_invite(ent.call_str) if callable(get_invite) else 'off'
    return out


def _mail_hint(ent) -> dict:
    """ L8: the mail footer hint checked again (UserDB.userdb_mail_hint.mail_hint_of: {} or {sw, f, cs, a, ts}),
        read only; never written over userdb.entry_set (no SET_FIELDS) """
    try:
        from UserDB.userdb_mail_hint import mail_hint_of
        hint = mail_hint_of(ent)
    except Exception as ex:                 # noqa: BLE001 - a hint is never worth a failed entry
        log_throttled(logger, logging.WARNING, ('udb_mail_hint', type(ex).__name__),
                      f"User-DB: mail hint not readable ({type(ex).__name__})")
        return {}
    return {k: hint[k] for k in ('sw', 'f', 'cs', 'a', 'ts')} if hint else {}


@query('userdb.sysop_stations', role='operator', args={'call': str}, local_only=True)
def _sysop_stations(core, call):
    """ {typ: [calls]} of the entries whose sysop is call (NODE and BBS always there) """
    return _plain_value(core.get_userDB().get_keys_by_sysop(sysop=_call(call)))


def _one_line(text: str) -> str:
    """ text without control characters (C0, DEL, C1) """
    return ''.join(ch for ch in text if ch >= ' ' and not '\x7f' <= ch <= '\x9f')


def _known_right_names() -> set:
    """ the items the rights tab offers (UserDB.rights_manager.custom_rights_items), upper case; none on an error
        (then only the narrow rule: fail closed) """
    try:
        from UserDB.rights_manager import custom_rights_items
        return {str(item).upper() for item in custom_rights_items()}
    except Exception as ex:     # noqa: BLE001  the narrow rule still holds
        logger.warning(f'UserDB rights check: custom items unknown ({type(ex).__name__}), narrow rule only')
        return set()


def _checked_rights(value):
    """ SECURITY>KOORDINATION-255 M2: None (not set), a known level, or custom rights {no_login, with_login: [names],
        cli_rights: int} as the rights tab stores them (names of other modules' commands are kept: names only) """
    if value is None:
        return None
    if isinstance(value, str):
        from UserDB.rights_manager import known_rights_levels
        if value not in known_rights_levels():
            raise ValueError('rights: unknown level')
        return value
    if set(value) - {'no_login', 'with_login', 'cli_rights'}:
        raise ValueError('rights: unknown key')
    out = {}
    known = _known_right_names()
    for key in ('no_login', 'with_login'):
        names = value.get(key, [])
        if not isinstance(names, list) or len(names) > _RIGHT_NAMES_MAX:
            raise ValueError(f'rights: {key} is no list of names')
        for name in names:
            if not isinstance(name, str) or not 0 < len(name) <= _RIGHT_NAME_MAX or not name.isascii() \
                    or not name.isprintable() or ' ' in name:
                raise ValueError(f'rights: {key}: no function name')
            # R83-1 B7 (KOORDINATION>CORE-352, user live): the CLI commands '?', 'C!', 'L<', 'L>', 'L@' of the
            # rights tab (custom_rights_items) were refused - every custom choice with one could not be saved.
            # A known name always passes (spelling as normalize_custom_items: case); an unknown one (a command of
            # another module) keeps the narrow rule
            if name.upper() not in known and not all(ch.isalnum() or ch in '_-.' for ch in name):
                raise ValueError(f'rights: {key}: no function name')
        out[key] = list(names)
    if 'cli_rights' in value:
        version = value['cli_rights']
        if not isinstance(version, int) or isinstance(version, bool) or not 0 <= version <= 1000:
            raise ValueError('rights: cli_rights')
        out['cli_rights'] = version
    return out


def _in_range(name: str, value: int, low: int, high: int):
    if not low <= value <= high:
        raise ValueError(f'{name}: {low}-{high}')


def _checked_fields(fields: dict) -> dict:
    """ the window's rules for every writable field (type, length, range, list); ValueError names the field,
        never its value """
    from cfg.constant import ENCODINGS, LANG_IND, STATION_TYPS
    from cli.cli_main.login_pw import PW_TYPES, USER_PW_MAX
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
        if name in ONE_LINE_FIELDS:
            value = _one_line(value).strip()
        out[name] = value
    if 'AXIP' in out:
        host, port = out['AXIP']
        if not isinstance(host, str) or len(host) > FIELD_MAX or not isinstance(port, int) or isinstance(port, bool) \
                or not 0 <= port <= 65535:
            raise ValueError('AXIP: [host, port 0-65535]')
        host = host.strip()
        if not set(host) <= _HOST_CHARS:          # S2: an IP address or a host name
            raise ValueError('AXIP: no host')
        out['AXIP'] = (host, port)
    if 'sys_pw_parm' in out:
        parm = out['sys_pw_parm']
        if len(parm) != 3 or not all(isinstance(v, int) and not isinstance(v, bool) for v in parm[:2]) \
                or not isinstance(parm[2], str) or len(parm[2]) > 20:
            raise ValueError('sys_pw_parm: [int, int, str]')
        out['sys_pw_parm'] = [parm[0], parm[1], _one_line(parm[2])]
    # S1: the window's ranges and lists
    if 'pac_len' in out:
        _in_range('pac_len', out['pac_len'], *PAC_LEN_RANGE)
    if 'max_pac' in out:
        _in_range('max_pac', out['max_pac'], *MAX_PAC_RANGE)
    if 'Language' in out and out['Language'] not in set(LANG_IND.values()):
        raise ValueError('Language: not in the language list')
    if out.get('TYP') and out['TYP'] not in STATION_TYPS:
        raise ValueError('TYP: unknown station type')
    if out.get('Encoding') and out['Encoding'] not in ENCODINGS:
        raise ValueError('Encoding: unknown')
    if 'ansi' in out and out['ansi'] not in ANSI_MODES:
        raise ValueError('ansi: auto, yes or no')
    if out.get('Sysop_Call'):
        out['Sysop_Call'] = _call(out['Sysop_Call'])
    for name in ('sys_pw_type', 'bbs_pw_type'):
        if name in out:
            out[name] = out[name].upper()
            if out[name] not in PW_TYPES:
                raise ValueError(f'{name}: unknown type')
    if 'rights' in out:
        out['rights'] = _checked_rights(out['rights'])
    # passwords: no line break (M1: bbs_pw goes to the forward partner, CR would be a command line there)
    if 'sys_pw' in out:
        out['sys_pw'] = out['sys_pw'].replace('\r', '').replace('\n', '')
    if 'bbs_pw' in out:
        out['bbs_pw'] = out['bbs_pw'].replace('\r', '').replace('\n', '')[:USER_PW_MAX]     # as the window cuts it
        if not out['bbs_pw'] and 'bbs_pw_type' not in out:
            out['bbs_pw_type'] = 'OFF'                                                  # as 'delete' / A PW OFF
    return out


def _by() -> str:
    """ who runs the command for the audit (SECURITY 883 KANN): a remote actor of core.ui_port.actor by name
        ('MD1ABC (admin)', 'net (admin)'); the local GUI ('local') and outside a UI command 'gui' as before -
        audit text only, never for rights """
    try:
        from core.ui_port import actor
        who = actor.current()
        return who if who and who != 'local' else 'gui'
    except Exception:       # noqa: BLE001 - the audit never stops the change
        return 'gui'


def _audit(action: str, **fields):
    """ the security audit; its error never stops the change (as rights_manager does) """
    try:
        from core.security import get_security
        get_security().audit('rights', action, **fields)
    except Exception as ex:
        logger.warning(f"User-DB facade: audit {action} failed ({type(ex).__name__})")


def _rights_text(value) -> str:
    return value if isinstance(value, str) and value else ('custom' if isinstance(value, dict) and value else '-')


def _revoking(ent, checked: dict) -> bool:
    """ SECURITY>KOORDINATION-255 S3 (PRIO 67): a change that takes access away is saved at once (as
        rights_manager._save_change(revoke=True)): blocked set, rights lowered or changed to custom / not set, a
        password replaced or removed; and audits the rights and the block (M2) """
    from UserDB.rights_manager import level_lowered
    revoke = False
    call = ent.call_str
    if 'rights' in checked:
        old, new = getattr(ent, 'rights', None), checked['rights']
        if old != new:
            old_t, new_t = _rights_text(old), _rights_text(new)
            revoke = revoke or not isinstance(new, str) or level_lowered(old_t, new_t)
            _audit('level_set', call=call, by=_by(), level=new_t, old=old_t)
    if 'blocked' in checked and bool(checked['blocked']) != bool(getattr(ent, 'blocked', False)):
        revoke = revoke or bool(checked['blocked'])
        _audit('blocked_set' if checked['blocked'] else 'blocked_clear', call=call, by=_by())
    for name in ('sys_pw', 'bbs_pw'):
        if name in checked and getattr(ent, name, '') and checked[name] != getattr(ent, name, ''):
            revoke = True
    return revoke


@command('userdb.entry_set', role='admin', local_only=True, args={'call': str, 'fields': dict})
def _entry_set(core, call, fields):
    """ the fields the User-DB window changed (SET_FIELDS) into an existing entry, as the window did it: then
        last_edit, position and distance from the locator, the public fields kept by the sysop (source M);
        sys_profile through set_sys_profile; sys_pw / bbs_pw only a new value ('' clears); a BBS login BAYCOM
        with a password under 5 characters keeps password and type (job_done error 'userdb_bbs_pw_short') """
    checked = _checked_fields(fields)
    udb = core.get_userDB()
    ent = _entry_or_fail(udb, _call(call))
    from UserDB.rights_manager import own_station_call
    if checked.get('blocked') and own_station_call(ent.call_str):
        # E12.58, handbook: an own call is never blocked (the sysop would lock himself out) - like --block and
        # rights.block_list_set; refused before anything is changed or audited
        raise JobFailed(OWN_CALL_BLOCK)   # a code: the window says it in its language and drops 'blocked'
    from fnc.str_fnc import conv_time_DE_str
    profile = checked.pop('sys_profile', None)
    refused = ''
    if 'bbs_pw' in checked or 'bbs_pw_type' in checked:
        # the window's rule (review R17b S4, like ALTER): BAYCOM needs at least 5 characters without blanks - the
        # window checks a new password itself, the stored one only the core knows; refused: both stay as they are
        from cli.cli_main.login_pw import BAYCOM_POSITIONS
        pw = str(checked.get('bbs_pw', getattr(ent, 'bbs_pw', '')) or '')
        pw_type = str(checked.get('bbs_pw_type', getattr(ent, 'bbs_pw_type', '')) or '').upper()
        if pw_type == 'BAYCOM' and len(pw.replace(' ', '')) < BAYCOM_POSITIONS:
            checked.pop('bbs_pw', None)
            checked.pop('bbs_pw_type', None)
            refused = 'userdb_bbs_pw_short'
    revoke = _revoking(ent, checked)
    blocking = bool(checked.get('blocked')) and not bool(getattr(ent, 'blocked', False))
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
    if revoke:
        from UserDB.rights_manager import _save_change
        _save_change(udb, revoke=True)
    if blocking:
        # SECURITY>KOORDINATION-278 K2: the rights tab blocked the station - after the save the mail servers end
        # its sessions
        from UserDB.mail_access import notify_blocked
        notify_blocked(ent.call_str)
    if refused:
        raise JobFailed(refused)        # the other fields are stored; the window shows the warning


@command('userdb.entry_new', role='operator', local_only=True, args={'call': str})
def _entry_new(core, call):
    """ a new entry for call (with SSID as given), as the 'new entry' dialog makes it; an existing one stays """
    if not core.get_userDB().get_entry(_call(call), add_new=True, with_ssid=True):
        raise JobFailed(f'{call}: no entry made')


@command('userdb.entry_delete', role='admin', local_only=True, args={'calls': list}, key='')
def _entry_delete(core, calls):
    """ deletes the entries of calls (the window asked the sysop before); admin: not undone (KOORDINATION, 128) """
    if len(calls) > CALLS_MAX:
        raise ValueError(f'at most {CALLS_MAX} calls')
    calls = [_call(call) for call in calls]         # S4: one check for every call (ValueError: nothing deleted)
    udb = core.get_userDB()
    for call in calls:
        udb.del_entry(call)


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


@query('userdb.access', role='admin', args={'call': str}, local_only=True,
       secret_result=True)       # 421: the SYS password in clear - not to the network (until secret_read)
def _access(core, call):
    """ what the rights tab shows for call: inherited (level, custom or None, from_base: the base call has own
        rights), auth_password (the SYS login password, shown to the sysop as before), prp_set (N169: a PRP
        password is stored - only as a hash, never sent), prp_same_sys (R68: it is the SYS password, a bool),
        telnet state,
        System-Web state (with remote_locked), mail state {access, pw_set, pw_date} (never a hash), own_call (E12.58:
        an own call of this station - the tab greys 'blocked' out, the core refuses the block) """
    from UserDB.mail_access import mail_state
    from UserDB.rights_manager import inherited_rights, get_gui_access, own_station_call
    udb = core.get_userDB()
    call = _call(call)
    level, custom = inherited_rights(udb, call)
    base = call.split('-')[0]
    base_entry = udb.get_entry(base, add_new=False) if base != call else None
    rights = _rights_manager(core)
    telnet = rights.get_telnet_state(call)          # no entry: access off, as the window showed it
    return dict(inherited=dict(level=level, custom=_plain_value(custom), from_base=bool(getattr(base_entry, 'rights',
                                                                                             None))),
                auth_password=str(rights.get_auth_password(call) or ''),
                prp_set=bool(rights.has_prp_password(call)),
                prp_same_sys=bool(getattr(rights, 'prp_same_as_sys', lambda _c: False)(call)),     # R68: bool only
                telnet=_plain_value(telnet), sysweb=_sysweb_state(get_gui_access(call, udb)),
                mail=mail_state(udb, call), own_call=bool(own_station_call(call)))


def _remote_locked() -> bool:
    """ R58 USERDB-72: the remote lock for the System-Web hint of the rights tab; any error counts as locked
        (fail closed; only the hint - web/api_sys checks the lock itself) """
    try:
        from core.security.remote_lock import lock_state
        return lock_state().get('locked') is not False
    except Exception as ex:
        logger.debug(f'User-DB facade: remote lock state not readable: {ex!r}')
        return True


def _sysweb_state(state):
    """ get_gui_access() plus remote_locked; None stays None (no entry) """
    if not state:
        return None
    return dict(_plain_value(state), remote_locked=_remote_locked())


@command('userdb.prp_password_set', role='admin', local_only=True, args={'call': str, 'password': str})
def _prp_password_set(core, call, password):
    """ the PRP login password of call (base call; rules of set_prp_password; N169: stored as a hash only);
        '' removes it """
    rights = _rights_manager(core)
    if not password:
        rights.clear_prp_password(_call(call), by=_by())
        return
    error = rights.set_prp_password(_call(call), password, by=_by())
    if error:
        raise JobFailed(error)


@command('userdb.sys_password_set', role='admin', local_only=True, args={'call': str, 'password': str},
         result=True)
def _sys_password_set(core, call, password):
    """ N169: the SYS login password of call (base call, clear text for Baycom/MD5; at least 8 characters);
        '' removes it. Never touches the PRP password. C6: result {'warning': text or ''} - under 16 characters
        set, with a warning for the GUI """
    from prp.prp_password import sys_password_warning
    rights = _rights_manager(core)
    if not password:
        rights.clear_sys_login_password(_call(call), by=_by())
        return {'warning': ''}
    error = rights.set_sys_login_password(_call(call), password, by=_by())
    if error:
        raise JobFailed(error)
    return {'warning': sys_password_warning(password)}


@command('userdb.telnet_access_set', role='admin', local_only=True,
         args={'call': str, 'mode': str, 'password': (str, '')})
def _telnet_access_set(core, call, mode, password):
    """ telnet access of call (off/password/call), with a new password if given; the error key on refusal """
    if mode not in TN_ACCESS_MODES:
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
    # E12.78: the audit names the remote actor (as the other password setters here), not 'local'
    error = set_gui_access(_call(call), role, password or None, user_db=core.get_userDB(), by=_by())
    if error:
        raise JobFailed(error)


@command('userdb.sysweb_password_clear', role='admin', local_only=True, args={'call': str})
def _sysweb_password_clear(core, call):
    """ removes the own System-Web password of call; the role stays """
    from UserDB.rights_manager import clear_gui_password
    error = clear_gui_password(_call(call), user_db=core.get_userDB(), by=_by())
    if error:
        raise JobFailed(error)


# -- R75 (TW-P147-2): answers bounded in bytes - a wire message holds at most wire.MAX_TEXT_BYTES (256 KiB); the
# overview of ~2300 entries broke the line. A page stays below PAGE_BYTES (< 192 KiB, room for the frame).
PAGE_BYTES = 184 * 1024     # x1 of the live form (1500 entries, ~170 KB) still in one answer
LEAD_BYTES = 32 * 1024     # overview_page(lead=True): the pages of the window (~300 rows), each well under 0.1 s
TOO_LARGE = 'answer too large for one message: ask {}'


def _item_bytes(item) -> int:
    """ bytes of item in the wire text, plus its comma """
    if isinstance(item, (list, tuple)) and all(type(v) is str for v in item):
        # rows and calls: text only, as wire.dumps writes it (no plain() round, TW-P147-7)
        return len(json.dumps(list(item), ensure_ascii=False, separators=(',', ':')).encode('utf-8')) + 1
    if type(item) is str:
        return len(json.dumps(item, ensure_ascii=False).encode('utf-8')) + 1
    from core.ui_port import wire
    return len(wire.dumps(item).encode('utf-8')) + 1


def _page(items: list, start: int, budget: int = 0, conv=None) -> tuple:
    """ (items[start:k], next): as many as fit into budget, at least one; next = k, -1 at the end.
        conv(item) -> the item as answered, made only for the page (the 0.5 s of a job query, JOB_WAIT_S) """
    if start < 0:
        raise ValueError('start >= 0')
    budget = budget or PAGE_BYTES
    used, out, pos = 0, [], start
    while pos < len(items):
        item = conv(items[pos]) if conv is not None else items[pos]
        size = _item_bytes(item)
        if out and used + size > budget:
            break
        out.append(item)
        used += size
        pos += 1
    return out, (pos if pos < len(items) else -1)


def _whole(items: list, page_query: str) -> list:
    """ items if they fit into one page, else JobFailed naming the page query """
    _rows, nxt = _page(items, 0)
    if nxt != -1:
        raise JobFailed(TOO_LARGE.format(page_query))
    return items


# -- overview list and maps (gui/UserDB/guiUserDBoverview, the map of guiUserDB)
SORT_FLAGS = ('call', 'sysop', 'typ', 'loc', 'qth', 'dist', 'land', 'last_conn')
MAP_LIMIT_MAX = 20000       # overview_model.MAP_MAX_LIMITS


@query('userdb.overview', role='operator', args={'sort': (str, 'call'), 'reverse': (bool, False)}, local_only=True)
def _overview(core, sort, reverse):
    """ the rows of the overview list in the order of get_sort_entr(sort, reverse): [call, sysop, typ, locator,
        distance ('n/a' below 0), QTH, country, last connection, name] - all text """
    # rows made only up to the page budget: a refusal of a large list costs one page, not all rows (TW-P147-7)
    got = _overview_page(core, sort, reverse, 0)
    if got['next'] != -1:
        raise JobFailed(TOO_LARGE.format('userdb.overview_page'))
    return got['rows']


def _overview_rows(core, sort, reverse) -> list:
    if sort not in SORT_FLAGS:
        raise ValueError(f'sort {sort!r}')
    from fnc.str_fnc import conv_time_DE_str
    from UserDB.overview_rows import tree_row
    udb = core.get_userDB()
    return [list(tree_row(ent, conv_time_DE_str)) + [str(ent.Name or '')]
            for ent in udb.get_sort_entr(flag_str=sort, reverse=reverse).values()]


ORDER_KEEP_S = 10.0         # the order of the pages after the first is kept this long (TW-P147-7)
_order = None               # (key, monotonic, entries): replaced whole, never changed (SECURITY>USERDB-43)


def _sorted_entries(udb, sort: str, reverse: bool, start: int) -> list:
    """ the entries in the order of get_sort_entr; a page after the first of the same list (same database,
        sort, direction, size and deletions, asked within ORDER_KEEP_S) takes the order made for the first page
        instead of sorting all again (x20: 50 ms a page); the entries themselves are the live ones """
    global _order
    import time
    key = (id(udb), id(udb.db), sort, bool(reverse), len(udb.db), getattr(udb, 'removed', 0))
    now = time.monotonic()
    kept = _order               # one read: another thread may put a new tuple meanwhile
    if start > 0 and kept is not None and kept[0] == key and now - kept[1] < ORDER_KEEP_S:
        return kept[2]
    entries = list(udb.get_sort_entr(flag_str=sort, reverse=reverse).values())
    _order = (key, now, entries)
    return entries


@query('userdb.overview_page', role='operator', args={'sort': (str, 'call'), 'reverse': (bool, False), 'start': (int, 0),
                                                     'lead': (bool, False)},
       local_only=True)
def _overview_page(core, sort, reverse, start, lead=False):
    """ R75: one page of userdb.overview in the same order - {rows, next, total}. The order is made anew for each
        page: an entry added in between can shift the rest by one (the window shows the whole list again after).
        lead: a small page (LEAD_BYTES): the window asks so, its first rows at once and each page in a short
        Tk call (TW-P147-7) """
    if sort not in SORT_FLAGS:
        raise ValueError(f'sort {sort!r}')
    from fnc.str_fnc import conv_time_DE_str
    from UserDB.overview_rows import tree_row
    entries = _sorted_entries(core.get_userDB(), sort, reverse, start)
    page, nxt = _page(entries, start, LEAD_BYTES if lead else 0,
                      conv=lambda ent: list(tree_row(ent, conv_time_DE_str)) + [str(ent.Name or '')])
    return dict(rows=page, next=nxt, total=len(entries))


def _symbol(core, call: str):
    """ the APRS symbol of the node table as it is stored ((table, symbol) -> [table, symbol]; a text stays text),
        the key of the window's icon table """
    get_ais = getattr(core, 'get_aprs_ais', None)
    ais = get_ais() if callable(get_ais) else None
    if not hasattr(ais, 'get_symbol_fm_node_tab'):
        return ['', '']
    symbol = ais.get_symbol_fm_node_tab(call) or ('', '')
    if isinstance(symbol, (tuple, list)):
        return [_symbol_text(x) for x in symbol[:2]]
    return _symbol_text(symbol)


def _symbol_text(value) -> str:
    """ a symbol part from radio data: at most SYMBOL_TEXT_MAX characters, no control characters """
    return _one_line(str(value if value is not None else ''))[:SYMBOL_TEXT_MAX]


@query('userdb.map_points', role='operator', args={'limit': int}, local_only=True)
def _map_points(core, limit):
    """ {points: [[call, lat, lon, typ, symbol]], total} (symbol: [table, symbol] or text): the stations with a place, connected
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
    kept, _nxt = _page(points, 0)       # R75: the newest connected first, so the cut drops the oldest
    return dict(points=kept, total=total, cut=len(points) - len(kept))


@query('userdb.location', role='operator', args={'call': str}, local_only=True)
def _location(core, call):
    """ [lat, lon, locator, typ, symbol] of call (symbol: [table, symbol] or text); [0, 0, '', '', ['', '']] when unknown """
    udb = core.get_userDB()
    call = _call(call)
    lat, lon, loc = udb.get_location(call)
    return [float(lat or 0), float(lon or 0), str(loc or ''), str(udb.get_typ(call) or ''), _symbol(core, call)]


# -- for the BBS windows (DEV-BBS, BBS>USERDB-8): partner settings and the forward path plot
@query('userdb.axip', role='admin', args={'call': str}, local_only=True)
def _axip(core, call):
    """ the AXIP address of call (entry of the call, else of its base call) as a proposal for a forward partner:
        {host, port}, {} without one (admin: an address) """
    udb, call = core.get_userDB(), _call(call)
    for key in dict.fromkeys((call, call.split('-')[0])):      # an SSID entry without an address: its base call
        host, port = udb.get_AXIP(key) or ('', 0)
        if host:
            return {'host': str(host), 'port': int(port or 0)}
    return {}


@query('userdb.bbs_pw_set', role='admin', args={'calls': list}, local_only=True)
def _bbs_pw_set(core, calls):
    """ {call: bool}: the User-DB holds a BBS password for the partner (its base call) - yes/no, never the
        password (bbs.bbs_fwd_pw.has_bbs_pw) """
    if len(calls) > STATIONS_MAX:
        raise ValueError(f'at most {STATIONS_MAX} calls')
    from bbs.bbs_fwd_pw import has_bbs_pw
    udb = core.get_userDB()
    return {call: bool(has_bbs_pw(udb, call)) for call in (_call(c) for c in calls)}


@query('userdb.locations', role='operator', args={'calls': list}, local_only=True)
def _locations(core, calls):
    """ {call: [lat, lon, locator]} of the known places of calls (as get_location; unknown calls left out) -
        the forward path plot asks for its nodes at once """
    if len(calls) > STATIONS_MAX:
        raise ValueError(f'at most {STATIONS_MAX} calls')
    udb = core.get_userDB()
    out = {}
    for call in (_call(c) for c in calls):
        lat, lon, loc = udb.get_location(call)
        if lat or lon or loc:
            out[call] = [float(lat or 0), float(lon or 0), str(loc or '')]
    return out


# -- slow reads of the User-DB window (DB reads: in the worker, answer as job_done.result; R56, USERDB-66)
@query('userdb.peer_params', role='operator', args={'call': str}, local_only=True, slow=True)
def _peer_params(core, call):
    """ the learned link parameters of call on every port (U7-6), newest first; None without store or on a DB
        error (the window shows "not available") """
    get_store = getattr(core, 'get_peer_params', None)
    store = get_store() if callable(get_store) else None
    if store is None:
        return None
    try:
        return store.get_all_ports(_call(call))
    except Exception as ex:     # a DB error never reaches the window: shown as "not available"
        logger.warning(f'userdb.peer_params: {type(ex).__name__}')
        return None


@query('userdb.net_seen', role='operator', args={'call': str}, local_only=True, slow=True)
def _net_seen(core, call):
    """ PRIO 63: the 'seen in the net' line of the network inventory ('---' unknown / off); the sysop's view
        (a hidden alias shown) """
    from core.net_inventory.seen import net_seen_line
    return net_seen_line(core, _call(call), sysop=True)


SYS_PROFILES_MAX = 200          # profile ids per answer (the combobox of the window)


@query('userdb.sys_profiles', role='admin', local_only=True, slow=True)
def _sys_profiles(core):
    """ R58 USERDB-72: the system profile ids for the window's choice (core/sysprofile: shipped and overrides,
        read through the store's cache), sorted, at most SYS_PROFILES_MAX, ids of at most 64 characters (as
        SET_FIELDS sys_profile); [] when not loadable """
    try:
        from core.sysprofile import load_profiles
        ids = {str(p.id) for p in load_profiles() if isinstance(getattr(p, 'id', None), str)}
    except Exception as ex:
        logger.warning(f"User-DB facade: system profiles not loaded ({type(ex).__name__})")
        return []
    return sorted(i for i in ids if i and len(i) <= SET_FIELDS['sys_profile'][1])[:SYS_PROFILES_MAX]

# -- mail servers (POP3; doc/protokolle/bbs_pop3.md 6.8, 6.9, 6.16; KOORDINATION>USERDB-68): UserDB/mail_access
@query('userdb.mail_state', role='admin', args={'call': str}, local_only=True)
def _mail_state(core, call):
    """ {access, pw_set, pw_date} of the base call - "set / not set", never the hash """
    from UserDB.mail_access import mail_state
    return mail_state(core.get_userDB(), _call(call))


@command('userdb.game_invite_off', role='admin', local_only=True, args={'call': str})
def _game_invite_off(core, call):
    """ B22 (P79): game invitations of call off (base call); only the user turns them on (GAME OPTIN) """
    udb = core.get_userDB()
    old = udb.get_game_invite(_call(call))
    if not udb.set_game_invite(_call(call), 'off'):
        raise JobFailed('udb_game_reset_failed')
    if old != 'off':
        _audit('game_invite_off', call=_call(call), by=_by(), old=old)
        from UserDB.UserDBmain import save_soon
        save_soon(udb)


@command('userdb.mail_access_set', role='admin', local_only=True, args={'call': str, 'on': bool})
def _mail_access_set(core, call, on):
    """ mail access on/off; off is saved at once and ends the running mail sessions of the call """
    from UserDB.mail_access import set_mail_access
    error = set_mail_access(core.get_userDB(), _call(call), bool(on), by=_by())
    if error:
        raise JobFailed(error)


@command('userdb.mail_pw_set', role='admin', local_only=True, slow=True, args={'call': str, 'password': str})
def _mail_pw_set(core, call, password):
    """ the mail password (8..64, stored as PBKDF2 hash only; a replaced one ends the sessions); error key """
    from UserDB.mail_access import set_mail_pw
    error = set_mail_pw(core.get_userDB(), _call(call), password, by=_by())
    if error:
        raise JobFailed(error)


@command('userdb.mail_pw_clear', role='admin', local_only=True, args={'call': str})
def _mail_pw_clear(core, call):
    """ removes the mail password (saved at once, the sessions end) """
    from UserDB.mail_access import clear_mail_pw
    clear_mail_pw(core.get_userDB(), _call(call), by=_by())



# -- User-DB window and overview, R63 (KOORDINATION>USERDB R63): what the windows read from the APRS config / MH
def _float(value) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    return value if -1000.0 < value < 1000.0 else 0.0


@query('userdb.own_position', role='operator', local_only=True)
def _own_position(core):
    """ {lat, lon} of the own station from the APRS config - only these two, never the rest of the area (it holds
        the APRS-IS login); 0.0 when not set """
    from cfg.popt_config import POPT_CFG
    ais_cfg = POPT_CFG.get_CFG_aprs_ais() or {}
    return dict(lat=_float(ais_cfg.get('ais_lat', 0.0)), lon=_float(ais_cfg.get('ais_lon', 0.0)))


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _hist_text(value) -> str:
    return _one_line(str(value if value is not None else ''))[:CONN_HIST_TEXT_MAX]


def _hist_row(ent: dict) -> dict:
    from fnc.str_fnc import conv_time_DE_str, conv_timestamp_delta
    when = ent.get('time')
    via = ent.get('via') or []
    if not isinstance(via, (list, tuple)):
        via = [via]
    return dict(
        ch_id=_int(ent.get('ch_id', 0)),
        own_call=_hist_text(ent.get('own_call', '')),
        port_id=_int(ent.get('port_id', -1)),
        typ=_hist_text(ent.get('typ', '')),
        image_typ=_hist_text(ent.get('image_typ', '')),
        via=[_hist_text(v) for v in via[:CONN_HIST_VIA_MAX]],
        duration=_hist_text(conv_timestamp_delta(ent.get('duration'))) if ent.get('disco', False) else '',
        tx_bytes_n=_int(ent.get('tx_bytes_n', 0)), rx_bytes_n=_int(ent.get('rx_bytes_n', 0)),
        tx_pack_n=_int(ent.get('tx_pack_n', 0)), rx_pack_n=_int(ent.get('rx_pack_n', 0)),
        time=_hist_text(conv_time_DE_str(when)) if when else '')


@query('userdb.conn_history', role='operator', args={'call': str, 'skip': (int, 0)}, local_only=True, slow=True)
def _conn_history(core, call, skip):
    """ one page of the connections of a base call (every SSID): {rows, more}. rows: oldest first, at most
        CONN_HIST_ROWS_MAX, the newest after skipping the skip newest ones (page 1: skip=0, next page: skip + len of
        the pages so far) - every entry is reachable page by page; more: older entries are left. Plain rows of
        CONN_HIST_FIELDS (texts at most CONN_HIST_TEXT_MAX, via at most CONN_HIST_VIA_MAX); duration '' while
        connected. Empty without MH. Slow: reads the MH database """
    if not 0 <= skip <= CONN_HIST_SKIP_MAX:
        raise ValueError(f'skip 0-{CONN_HIST_SKIP_MAX}')
    base = _call(call).split('-')[0]
    get = getattr(core, 'get_mh', None)
    mh = get() if callable(get) else None
    if hasattr(mh, 'get_conn_hist_by_call'):
        hist = mh.get_conn_hist_by_call(base)
    elif hasattr(mh, 'get_conn_hist'):
        hist = mh.get_conn_hist()
    else:
        return dict(rows=[], more=False)
    rows = [e for e in hist if isinstance(e, dict)
            and str(e.get('from_call', '')).split('-')[0].upper() == base]
    end = max(len(rows) - skip, 0)
    start = max(end - CONN_HIST_ROWS_MAX, 0)
    return dict(rows=[_hist_row(e) for e in rows[start:end]], more=start > 0)


@query('userdb.symbols', role='operator', args={'calls': list}, local_only=True)
def _symbols(core, calls):
    """ {call: APRS symbol} ([table, symbol] or text, the key of the window's icon tables) of up to SYMBOLS_MAX calls
        (the overview asks in parts); a value that is no call is left out """
    if len(calls) > SYMBOLS_MAX:
        raise ValueError(f'at most {SYMBOLS_MAX} calls')
    out = {}
    for value in calls:
        try:
            call = _call(value)
        except ValueError:
            continue                    # a row that is no call has no symbol
        if call not in out:
            out[call] = _symbol(core, call)
    return out
