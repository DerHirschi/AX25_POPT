# UserDB/rights_manager.py
import copy
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from fnc.ax25_fnc import call_tuple_fm_call_str
from cfg.constant import CLI_TYP_SYSOP, CLI_TYP_NODE, CLI_TYP_BOX, CLI_TYP_CONVERSE, CLI_TYP_MCAST
from core.rights import Right, RightsRegistry, Policy, shared_registry, make_identity, with_login, CAPS
from core.rights.caps import Cap, TELNET_GUEST_DENY, NO_CAPS
from core.rights.legacy import right_of, user_rights_from_legacy, role_tab_from_levels
# the values the User-DB window needs: pure, in UserDB/rights_values.py (R58 USERDB-72); the names stay here
from UserDB.rights_values import CUSTOM_CLI_RIGHTS, PRP_ADMIN_LEVEL, rights_to_store  # noqa: F401
from UserDB.rights_values import TELNET_GUEST_LEVEL, PROTECTED_LEVELS, _PROTECTED_ERROR, level_edit_error  # noqa: F401


# == R59 (KOORDINATION>RECHTE-39): no state at import =============================================================
# The config, the remote lock and the CLI lists load core runtime (cfg.popt_config, the package core.security):
# they are imported at their first use. The old module names stay reachable through __getattr__ (readers,
# mock.patch('UserDB.rights_manager.POPT_CFG') of the tests); code of this module never reads them bare - a bare
# name does not reach __getattr__ (tests/test_rights_rm_pure_r59.py checks it).
def _popt_cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _remote_lock(name: str):
    from core.security import remote_lock
    return getattr(remote_lock, name)


def _cli_const(name: str):
    from cli import cli_const
    return getattr(cli_const, name)


_LATE = {
    'POPT_CFG': _popt_cfg,
    'is_remote_locked': lambda: _remote_lock('is_remote_locked'),
    'remote_lock_refused': lambda: _remote_lock('refused'),
    'CLI_DEF_CMD_SYSOP': lambda: _cli_const('CLI_DEF_CMD_SYSOP'),
    'CLI_DEF_CMD_NODE': lambda: _cli_const('CLI_DEF_CMD_NODE'),
    'CLI_DEF_CMD_BOX': lambda: _cli_const('CLI_DEF_CMD_BOX'),
    'CLI_DEF_CMD_MCAST': lambda: _cli_const('CLI_DEF_CMD_MCAST'),
    'CLI_DEF_CMD_CONV': lambda: _cli_const('CLI_DEF_CMD_CONV'),
    'CLI_DEF_CMD_BASIC': lambda: _cli_const('CLI_DEF_CMD_BASIC'),
}
_UNSET = object()


def _late(name: str):
    """ A name of _LATE: the value set on this module (a test's patch), else the late import """
    value = globals().get(name, _UNSET)
    if value is not _UNSET:
        return value
    return _LATE[name]()


def _cfg():
    return _late('POPT_CFG')


def _default_db():
    """ The process's User-DB: get_user_db() of UserDB.UserDBmain (made at its first use, USERDB-77); a USER_DB
        set on that module (a test's patch) wins, like the old from-import """
    from UserDB import UserDBmain
    db = vars(UserDBmain).get('USER_DB', _UNSET)
    return UserDBmain.get_user_db() if db is _UNSET else db


def __getattr__(name: str):
    if name in _LATE:
        return _late(name)
    if name == 'RIGHTS_LEVELS':
        return _rights_levels()
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')



def save_soon(user_db):
    """ Save the user DB from a background thread, on disk within 1 s (UserDB.save_data_soon); single sysop
        changes saved the whole DB in the GUI thread before (1.1-1.8 s per click at 12 000 entries) """
    from UserDB.UserDBmain import save_soon as _save_soon      # late: UserDBmain imports this module
    _save_soon(user_db)


def _save_change(user_db, revoke: bool):
    """ revoke=True (a change that takes a right away: password/role removed or replaced, lower level, telnet
        access narrowed): saved at once, SECURITY>USERDB-21 - after a crash in that second the revoked access
        must not come back. Grants go through save_soon (background, within 1 s). """
    if revoke:
        user_db.save_data()
    else:
        save_soon(user_db)


_GUI_ROLE_RANK = {'viewer': 0, 'operator': 1, 'admin': 2}
_TN_MODE_RANK = {'off': 0, 'password': 1, 'call': 2}       # telnet_auth.TN_ACCESS_*: how much a mode lets in


def level_lowered(old, new) -> bool:
    """ SECURITY>USERDB-21: new rights level below the old one (rank as cfg_transfer.RIGHT_LEVEL_RANK); an
        unknown level on either side (custom tables, renamed levels, none before) counts as lowered """
    from cfg.cfg_transfer import RIGHT_LEVEL_RANK
    if old not in RIGHT_LEVEL_RANK or new not in RIGHT_LEVEL_RANK:
        return True
    return RIGHT_LEVEL_RANK[new] < RIGHT_LEVEL_RANK[old]
#from prp.prp_const import PRP_NACK, PRP_OPT_STATE_UPDATE  # Für NACK-Responses
PRP_NACK                = b'F'
PRP_OPT_STATE_UPDATE    = 26 # State Update > PRP Einstellungen/Zustände ändern
PRP_ADMIN_FNC           = 'prp_admin'  # PRP-Admin Funktion

# DEV-Rechte R4: the public checks of PRPRightsManager decide through core/rights (one decision for every
# access path). False = the previous implementation (_legacy_*), kept until R13 for the comparison test.
CORE_RIGHTS = True
# User decision N60: the rights stay exactly as they are - no cap by access path (NO_CAPS). RIGHTS_CAPS = True
# switches the caps of core/rights on (option, default off): without login at most 'user', the telnet guest
# never gets air/monitor/mail commands even if the sysop adds them to its level.
RIGHTS_CAPS = False
_CAPS_OPTION = dict(CAPS)
# the facade gives the telnet guest the rights of the level TELNET_GUEST_LEVEL (editable): no fixed role here
_CAPS_OPTION[('telnet', 'claimed', '*')] = Cap('guest', deny_tags=TELNET_GUEST_DENY)


def fixed_rights_level(conn) -> str:
    """ L3: rights level bound to a connection instead of its call ('' = the call's rights).
    A telnet guest gets TELNET_GUEST_LEVEL (TelnetPort sets conn.fixed_rights_level); the level
    travels with the user over local links (core/routing/local_link.py) and sysop aliases. Fail-safe: a port
    that knows guests (is_guest_user) but cannot answer gives TELNET_GUEST_LEVEL. """
    level = getattr(conn, 'fixed_rights_level', '')
    if isinstance(level, str) and level:
        return level
    check = getattr(getattr(conn, 'own_port', None), 'is_guest_user', None)
    if not callable(check):
        return ''
    try:
        return TELNET_GUEST_LEVEL if check(conn) is True else ''
    except Exception as ex:
        logger.error(f'PoPT Rights: guest check failed: {ex}')
        return TELNET_GUEST_LEVEL


def _is_explicit_item(item) -> bool:
    """ a legacy item whose right is explicit_only (only from the entry's own rights); errors: True (fail closed) """
    try:
        from core.rights.legacy import _explicit_only
        return right_of(item) in _explicit_only(shared_registry())
    except Exception as ex:     # noqa: BLE001 - counts as explicit: an opening is reported rather than missed
        log_throttled(logger, logging.WARNING, ('rights_explicit_item', type(ex).__name__),
                      f'PoPT Rights: explicit check failed ({type(ex).__name__})')
        return True


def _without_explicit(rights: dict, registry) -> dict:
    """ the custom rights without the items of explicit_only rights (core/rights registry); a copy """
    from core.rights.legacy import _explicit_only
    explicit = _explicit_only(registry)
    out = dict(rights)
    for key in ('no_login', 'with_login'):
        items = rights.get(key)
        if isinstance(items, (list, tuple)):
            out[key] = [item for item in items if right_of(item) not in explicit]
    return out


def _explicit_rights(entry):
    """ R17 M2: rights the sysop has set on this entry, else None (None, '' and {} = not set). """
    rights = getattr(entry, 'rights', None) if entry is not None else None
    if isinstance(rights, (str, dict)) and rights:
        return rights
    return None


def inherited_rights(user_db, call_str: str):
    """ What an entry gets without own rights: the base call's rights for an SSID entry, else the default
    level. -> (level name or 'custom', custom dict or None). Shown and compared by the rights tab. """
    base_call = _base_call_of(call_str)
    if base_call != str(call_str or '').upper():
        rights = _explicit_rights(user_db.get_entry(base_call, add_new=False))
        if isinstance(rights, dict):
            return 'custom', rights
        if rights:
            return rights, None
    return _cfg().global_rights.get('default_level', 'basic'), None


def blocked_reason(call_str: str, user_db=None, global_rights=None) -> str:
    """ Why a station is blocked: '' = not blocked, 'block_list' = global block list (the call or its base
    call), 'user_db' = blocked flag on the base call's entry or the call's own entry.
    No global PRP switch, no PRP answer - one check for PRP, telnet, BBS web and GUI login. """
    call = str(call_str or '').upper()
    if not call:
        return ''
    base_call = _base_call_of(call)
    if global_rights is None:
        global_rights = _cfg().global_rights
    block_list = [str(c).upper() for c in (global_rights.get('block_list') or [])]
    if call in block_list or base_call in block_list:
        return 'block_list'
    if user_db is None:
        user_db = _default_db()
    for key in (base_call, call):
        entry = user_db.get_entry(key, add_new=False)
        if entry and bool(getattr(entry, 'blocked', False)):
            return 'user_db'
    return ''


def remote_access_off(global_rights=None) -> bool:
    """ True if "Remote-Zugriff grundsätzlich erlaubt" (global_rights remote_access_allowed) is off. Default
    POPT_CFG; an error raises (the callers fail closed). The same test as is_remote_access_allowed. """
    if global_rights is None:
        global_rights = _cfg().global_rights
    return not (global_rights or {}).get('remote_access_allowed', True)


def own_station_call(call_str: str) -> bool:
    """ E12.58: the base call of call_str is one of the station's own calls (station config) - never blocked (the
    sysop would lock himself out; handbook). An unreadable config counts as own (fail closed: refuse the block). """
    try:
        own = {_base_call_of(c) for c in _cfg().get_stat_CFG_keys() if c}
    except Exception as ex:     # noqa: BLE001 - refused, see above
        logger.warning(f"PoPT Rights: own calls not known ({type(ex).__name__}), block refused")
        return True
    return _base_call_of(str(call_str or '').upper()) in own


def is_blocked(call_str: str, user_db=None, global_rights=None) -> bool:
    """ True if the station must not get access (see blocked_reason). Defaults: USER_DB, POPT_CFG. """
    return bool(blocked_reason(call_str, user_db, global_rights))


def stab_reader(call_str: str, neighbours, user_db=None, global_rights=None) -> str:
    """ N107 b (CLI STAB, read only): why this station may read the stability report on top of its rights
    level - 'neighbour': its base call is a routing neighbour, on every way the same (N107 b names the sysops
    of neighbour nodes, not a way; test_node_conn_matrix: the same rights on every way); 'node_sysop': the user DB names its base call as Sysop_Call of a routing neighbour's entry (set at this
    station, never by the station itself); '' none. The own sysop (SYS login) and a level with STAB (the
    option "everybody") come through the normal rights. A blocked station: ''. Never raises: in doubt ''.
    The caller passes only a proven call (no telnet guest, no call taken over by an alias). """
    try:
        base = _base_call_of(call_str)
        if not base or is_blocked(call_str, user_db, global_rights):
            return ''
        nbr = {_base_call_of(c) for c in (neighbours or ()) if _base_call_of(c)}
        if not nbr:
            return ''
        if base in nbr:
            return 'neighbour'
        if user_db is None:
            user_db = _default_db()
        for node in sorted(nbr):
            entry = user_db.get_entry(node, add_new=False)
            if entry is not None and _base_call_of(str(getattr(entry, 'Sysop_Call', '') or '')) == base:
                return 'node_sysop'
        return ''
    except Exception as ex:     # noqa: BLE001  fail-closed: the normal rights stay
        log_throttled(logger, logging.WARNING, ('stab_reader',), f'rights: STAB reader not decided: {ex!r}')
        return ''


# L20: sysop roles for the GUI / system web / later PRP-admin (DEV-Core §7.8, H6). A BBS web account
# (web_state, web_pw_hash) never gives one of them.
GUI_ROLES = ('admin', 'operator', 'viewer')
GUI_PW_MIN_LEN = 10
GUI_ADMIN_PW_MIN_LEN = 12     # KOORDINATION (SECURITY>KOORDINATION-433): a new or changed admin password
GUI_PW_ITERATIONS = 200000
# PRIO 104 K-4 (SECURITY>PRP-66): the PRP console warns below this length; stored is only the bool (prp_pw_len_ok)
PRP_PW_GOOD_LEN = 10
PRP_PW_LEN_FIELD = 'prp_pw_len_ok'


def gui_role_of(call_str: str, user_db=None, global_rights=None) -> str:
    """ L20: the sysop role of a station, '' = none. Only gui_role of the base call's entry, only while it has
    its own secret gui_pw_hash, never for a blocked station. Not taken from web_pw_hash/web_state or rights. """
    if user_db is None:
        user_db = _default_db()
    entry = user_db.get_entry(_base_call_of(call_str), add_new=False) if call_str else None
    if not entry:
        return ''
    role = getattr(entry, 'gui_role', '')
    if role not in GUI_ROLES or not getattr(entry, 'gui_pw_hash', None):
        return ''
    if blocked_reason(call_str, user_db, global_rights):
        return ''
    return role


_GUI_DUMMY_SALT = b'PoPT-gui-salt-L20'


def dummy_gui_verify(password='') -> bool:
    """ CORE-262 (E11.20): the work of a check against a stored GUI password (GUI_PW_ITERATIONS, not the telnet
    DEFAULT_ITERATIONS: half of it showed an unknown, role-less or blocked call by the answer time). False """
    import hashlib
    hashlib.pbkdf2_hmac('sha256', str(password or '').encode('utf-8', 'replace'), _GUI_DUMMY_SALT,
                        GUI_PW_ITERATIONS)
    return False


def verify_gui_password(password, stored) -> bool:
    """ CORE-262: like telnet_auth.verify_password, but a hash it cannot read and a password that is no valid
    UTF-8 (a lone surrogate from JSON) cost the GUI iterations and count as wrong; never raises """
    from ax25.ax25_ports.telnet.telnet_auth import parse_hash, verify_password
    try:
        ok_text = isinstance(password, str) and bool(password.encode('utf-8'))
    except UnicodeEncodeError:
        ok_text = False
    if not ok_text or parse_hash(stored) is None:
        if ok_text and stored:
            log_throttled(logger, logging.WARNING, ('gui_bad_hash',),
                          'PoPT Rights: stored GUI password hash not readable - login refused (set a new password)')
        return dummy_gui_verify(password)
    try:
        return verify_password(password, stored)
    except Exception as ex:     # noqa: BLE001 - refused after the same work
        log_throttled(logger, logging.ERROR, ('gui_pw_check', type(ex).__name__),
                      f'PoPT Rights: GUI password check failed ({type(ex).__name__}) - refused')
        return False


def check_gui_login(call_str: str, password: str, user_db=None, global_rights=None) -> str:
    """ L20: login for a sysop role: the role if the password matches gui_pw_hash, else '' (same cost for an
    unknown call, a call without role or a blocked one: CORE-262, dummy_gui_verify). Never checks web_pw_hash,
    telnet or PRP passwords. """
    if user_db is None:
        user_db = _default_db()
    role = gui_role_of(call_str, user_db, global_rights)
    if not role:
        dummy_gui_verify(password)
        return ''
    entry = user_db.get_entry(_base_call_of(call_str), add_new=False)
    if not verify_gui_password(password, getattr(entry, 'gui_pw_hash', None)):
        return ''
    note_short_admin_password(call_str, role, password)
    return role


def note_short_admin_password(call_str: str, role: str, password: str) -> bool:
    """ KOORDINATION: an admin logged in with a password shorter than GUI_ADMIN_PW_MIN_LEN (set before the rule) -
    it stays valid; a security notice asks to change it, once per call and day. Call it after a successful login
    only (System-Web login too). Never the password. True if a notice was sent. Never raises. """
    if role != 'admin' or len(str(password or '')) >= GUI_ADMIN_PW_MIN_LEN:
        return False
    base = _base_call_of(call_str)
    try:
        import time
        from core.security import get_security
        day = time.strftime('%Y%m%d', time.gmtime())
        get_security().notice('rights', 'gui_pw_short', text_key='sec_ntc_gui_pw_short',
                              args={'call': base, 'n': GUI_ADMIN_PW_MIN_LEN}, severity='info',
                              ref=f'call:{base}', key=f'rights|gui_pw_short|{base}|{day}')
        return True
    except Exception as ex:     # noqa: BLE001 - only a hint, the login stands
        log_throttled(logger, logging.WARNING, ('gui_pw_short_notice', type(ex).__name__),
                      f"PoPT Rights: notice 'admin password short' failed ({type(ex).__name__})")
        return False


def set_gui_access(call_str: str, role: str, password: str = None, user_db=None, by: str = 'local') -> str:
    """ L20, sysop only (local): sets gui_role and, if given, the own GUI password (hash) on the base call.
    role '' removes the role and the password. '' = ok, else an error key. """
    from ax25.ax25_ports.telnet.telnet_auth import check_password_rules, hash_password
    from fnc.str_fnc import conv_time_DE_str
    if role and role not in GUI_ROLES:
        return 'gui_err_role'
    if user_db is None:
        user_db = _default_db()
    entry = user_db.get_entry(_base_call_of(call_str), add_new=bool(role)) if call_str else None
    if not entry:
        return 'gui_err_call'
    old_role, old_hash = str(getattr(entry, 'gui_role', '') or ''), getattr(entry, 'gui_pw_hash', None)
    if not role:
        entry.gui_role, entry.gui_pw_hash, entry.gui_pw_set = '', None, ''
    else:
        if password is not None:
            error = check_password_rules(password)
            if error == 'tn_pw_short' or (not error and len(password) < GUI_PW_MIN_LEN):
                error = 'gui_pw_short'          # the telnet text names the telnet minimum
            elif not error and role == 'admin' and len(password) < GUI_ADMIN_PW_MIN_LEN:
                error = 'gui_pw_short_admin'    # set or changed now; a shorter one stored before stays valid
            if not error and _base_call_of(call_str) and _base_call_of(call_str) in password.upper():
                error = 'gui_pw_call'           # like web.auth.check_web_password (SECURITY>RECHTE-9)
            if error:
                return error
            entry.gui_pw_hash = hash_password(password, GUI_PW_ITERATIONS)
            entry.gui_pw_set = conv_time_DE_str()
        entry.gui_role = role
    revoke = bool(old_role) and (not role or _GUI_ROLE_RANK.get(role, -1) < _GUI_ROLE_RANK.get(old_role, 3)
                                 or (password is not None and bool(old_hash)))
    _save_change(user_db, revoke=revoke)   # revoke: at once; else background, on disk within 1 s
    logger.info(f"PoPT Rights: GUI role of {_base_call_of(call_str)}: {role or '-'}"
                f"{' (new password)' if role and password is not None else ''}")
    # SECURITY>RECHTE-9 (SOLL W7): service 'web_sys', never the password
    _audit_gui_access('gui_role_set', call_str, by=by, role=role or '-')
    if role and password is not None:
        _audit_gui_access('gui_pw_set', call_str, by=by, role=role)
    return ''


def get_gui_access(call_str: str, user_db=None) -> dict:
    """ L20 / KOORDINATION>RECHTE-18: {'call', 'role', 'pw_set', 'pw_date'} of the base call for the user DB
    window; None without a call or entry. 'pw_set': an own GUI password (hash) is stored - without it nobody can
    log in to System-Web with that role. Never returns the hash. """
    if user_db is None:
        user_db = _default_db()
    base = _base_call_of(call_str) if call_str else ''
    entry = user_db.get_entry(base, add_new=False) if base else None
    if not entry:
        return None
    role = str(getattr(entry, 'gui_role', '') or '')
    return {'call': base, 'role': role if role in GUI_ROLES else '',
            'pw_set': bool(getattr(entry, 'gui_pw_hash', None)), 'pw_date': str(getattr(entry, 'gui_pw_set', '') or '')}


def clear_gui_password(call_str: str, user_db=None, by: str = 'local') -> str:
    """ Removes the own GUI password of the base call; the role stays (no System-Web login until a new
    password is set). '' = ok, else an error key. Local only (user DB window). """
    if user_db is None:
        user_db = _default_db()
    entry = user_db.get_entry(_base_call_of(call_str), add_new=False) if call_str else None
    if not entry:
        return 'gui_err_call'
    entry.gui_pw_hash, entry.gui_pw_set = None, ''
    _save_change(user_db, revoke=True)     # a removal: at once (SECURITY>USERDB-21)
    logger.info(f"PoPT Rights: GUI password of {_base_call_of(call_str)} removed")
    _audit_gui_access('gui_pw_removed', call_str, by=by, role=str(getattr(entry, 'gui_role', '') or '-'))
    return ''


# ---------------------------------------------------------------- R68 remote admin (DEV-Core net_admin ARG_RULES)
# Pure checks for core/ui_port/net_admin.py (RECHTE>CORE-9): they read the user DB and the config, never change
# them. The caller runs them on the checked arguments before the command; an error there means core_only.

def _db_items(user_db):
    db = getattr(user_db, 'db', None)
    return list(db.items()) if isinstance(db, dict) else []


def _admin_of(entry, base: str, block_list, blocked=None, pw=None, role=None) -> bool:
    """ gui_role_of == 'admin' for the base entry, with the given values in place of the stored ones """
    if entry is None and role is None:
        return False
    role = str(getattr(entry, 'gui_role', '') or '') if role is None else role
    pw = bool(getattr(entry, 'gui_pw_hash', None)) if pw is None else pw
    blocked = bool(getattr(entry, 'blocked', False)) if blocked is None else blocked
    return role == 'admin' and pw and not blocked and base not in block_list


def _block_list_of(global_rights) -> frozenset:
    return frozenset(str(c).upper() for c in (global_rights.get('block_list') or []))


def gui_admins(user_db=None, global_rights=None) -> frozenset:
    """ base calls whose account is admin in effect (gui_role_of == 'admin': role, own password, not blocked) """
    if user_db is None:
        user_db = _default_db()
    if global_rights is None:
        global_rights = _cfg().global_rights
    return frozenset(str(key) for key, _entry in _db_items(user_db)
                     if '-' not in str(key) and gui_role_of(str(key), user_db, global_rights) == 'admin')


def gui_admins_after(cmd: str, args: dict, user_db=None, global_rights=None) -> frozenset:
    """ gui_admins as they would be after cmd with args (A(1) last admin, A(2) own account): userdb.sysweb_access_set,
    userdb.sysweb_password_clear, userdb.entry_set (fields.blocked), userdb.entry_delete, rights.block_list_set.
    Any other command: as now. Raises on bad arguments (the caller: core_only). """
    if user_db is None:
        user_db = _default_db()
    if global_rights is None:
        global_rights = _cfg().global_rights
    now = gui_admins(user_db, global_rights)
    args = args if isinstance(args, dict) else {}
    block_list = _block_list_of(global_rights)
    if cmd == 'rights.block_list_set':
        new_list = [str(c).upper().strip() for c in args['calls']]
        return gui_admins(user_db, dict(global_rights, block_list=new_list))     # taken off the list: back
    if cmd == 'userdb.entry_delete':
        gone = {str(c).upper().strip() for c in args['calls']}
        return frozenset(b for b in now if b not in gone)
    if cmd not in ('userdb.sysweb_access_set', 'userdb.sysweb_password_clear', 'userdb.entry_set'):
        return now
    call = str(args['call']).upper().strip()
    base = _base_call_of(call)
    entry = user_db.get_entry(base, add_new=False) if base else None
    after = set(now)
    if cmd == 'userdb.entry_set':
        fields = args.get('fields')
        if not isinstance(fields, dict) or 'blocked' not in fields:
            return now
        target = user_db.get_entry(call, add_new=False)
        if target is None or target is not entry:
            return now                  # an SSID entry of its own: not the account
        admin = _admin_of(entry, base, block_list, blocked=bool(fields['blocked']))
    elif cmd == 'userdb.sysweb_password_clear':
        admin = False
    else:
        role = str(args.get('role') or '')
        password = str(args.get('password') or '')
        if not role:
            admin = False
        elif role not in GUI_ROLES:
            return now                  # refused by set_gui_access: nothing changes
        else:
            has_pw = bool(password) or bool(getattr(entry, 'gui_pw_hash', None))
            admin = _admin_of(entry, base, block_list, pw=has_pw, role=role,
                              blocked=bool(getattr(entry, 'blocked', False)) if entry is not None else False)
    (after.add if admin else after.discard)(base)
    return frozenset(after)


OWN_ACCOUNT_CMDS = ('userdb.sysweb_access_set', 'userdb.sysweb_password_clear', 'userdb.entry_set',
                    'userdb.entry_delete', 'rights.block_list_set')


def own_account_hit(cmd: str, args: dict, own_base: str, user_db=None) -> bool:
    """ SECURITY>RECHTE-40 MUSS 1: True if cmd touches the logged-in account's own base entry or access - any role or
    password of it (sysweb_access_set, sysweb_password_clear), blocking it (entry_set fields.blocked), deleting it,
    its call on the block list. Remote: core_only whatever the admin set does; the own password only through
    change_own_gui_password (D). Raises on bad arguments (the caller: core_only). """
    own = _base_call_of(str(own_base or ''))
    if not own:
        raise ValueError('no own account')
    args = args if isinstance(args, dict) else {}
    if cmd in ('userdb.sysweb_access_set', 'userdb.sysweb_password_clear'):
        return _base_call_of(str(args['call'])) == own
    if cmd == 'userdb.entry_set':
        fields = args['fields']
        if not isinstance(fields, dict) or 'blocked' not in fields:
            return False
        if user_db is None:
            user_db = _default_db()
        call = str(args['call']).upper().strip()
        target = user_db.get_entry(call, add_new=False)
        return target is not None and target is user_db.get_entry(own, add_new=False)
    if cmd == 'userdb.entry_delete':
        return own in {str(c).upper().strip() for c in args['calls']}
    if cmd == 'rights.block_list_set':
        return any(_base_call_of(str(c).upper().strip()) == own for c in args['calls'])
    return False


# KOORDINATION R71 (after SECURITY>KOORDINATION-458): F5 also covers the other passwords of another admin's call -
# SYS, PRP, mail and telnet; set or cleared. telnet_access_set counts only with a password (a mode alone is none).
# SECURITY>KOORDINATION-462 SOLL: the GUI/system web password cleared too, and every other way to a password of
# that call: the BBS mail server password (bbs.mailsrv_set_pw) and the fields sys_pw / bbs_pw of
# userdb.entry_set (ENTRY_PW_FIELDS, set or emptied). Not passwords of an account: access switches
# (mail_access_set, mailsrv_set_access), sync and PRP UI keys (udbsync.*, prp.ui_key_*), chan.priv_login
F5_PASSWORD_CMDS = frozenset({'userdb.prp_password_set', 'userdb.sys_password_set', 'userdb.mail_pw_set',
                              'userdb.mail_pw_clear', 'userdb.telnet_access_set', 'userdb.telnet_password_clear',
                              'userdb.sysweb_password_clear', 'bbs.mailsrv_set_pw'})
ENTRY_PW_FIELDS = ('sys_pw', 'bbs_pw')
F5_CMDS = frozenset({'userdb.sysweb_access_set', 'userdb.entry_set'}) | F5_PASSWORD_CMDS


def f5_action(cmd: str, args: dict, own_base: str, user_db=None, global_rights=None) -> str:
    """ SECURITY>RECHTE-40 SOLL 2 (F5, step-up always): 'admin_grant' - another account becomes admin;
    'admin_pw' - a password for another account that is admin now (the GUI password of sysweb_access_set, and
    since R71 the SYS, PRP, mail and telnet password of that call, set or cleared: F5_PASSWORD_CMDS); ''
    otherwise - also for the own call (own_account_hit, or the switch gui.step_up for the other passwords).
    Any other cmd: '' without looking at args. Raises on bad arguments. """
    if cmd not in F5_CMDS:
        return ''
    if user_db is None:
        user_db = _default_db()
    own = _base_call_of(str(own_base or ''))
    base = _base_call_of(str(args['call']))
    if not base or base == own:
        return ''                       # the own account: own_account_hit (core_only) or the switch
    entry = user_db.get_entry(base, add_new=False)
    stored_role = str(getattr(entry, 'gui_role', '') or '') if entry is not None else ''
    if cmd == 'userdb.entry_set':
        fields = args.get('fields')
        if stored_role != 'admin' or not isinstance(fields, dict):
            return ''
        return 'admin_pw' if any(key in fields for key in ENTRY_PW_FIELDS) else ''
    if cmd in F5_PASSWORD_CMDS:
        if stored_role != 'admin':
            return ''
        if cmd == 'userdb.telnet_access_set' and not str(args.get('password') or ''):
            return ''                   # only the access mode
        return 'admin_pw'
    role, password = str(args.get('role') or ''), str(args.get('password') or '')
    if role == 'admin' and stored_role != 'admin':
        return 'admin_grant'
    if password and (stored_role == 'admin' or role == 'admin'):
        return 'admin_pw'
    return ''


def _effective(user_db, call: str, rights):
    """ what a station gets with rights (None: inherited) - level name or custom dict """
    if rights is None or rights == '' or rights == {}:
        level, custom = inherited_rights(user_db, call)
        return custom if custom is not None else level
    return rights


def rights_opening(cmd: str, args: dict, user_db=None, global_rights=None, levels=None) -> str:
    """ C (gui.step_up): '' if cmd with args opens nothing, else a short reason. Openings: telnet access to
    'call' or from 'off' to 'password' ('telnet_open'), blocked False on a blocked entry ('unblock'), a shorter
    rights block list ('block_list_shorter'), more rights for a station ('rights_more') or for every station
    without own rights ('default_level', 'level_more'), deleting a blocked entry or one with fewer rights than it
    would inherit ('delete_opens'), remote access on / login no longer needed ('remote_access'). cfg.set is
    cmd 'cfg.set' with args {'area', 'value'} per area. Raises on bad arguments (the caller: core_only). """
    if user_db is None:
        user_db = _default_db()
    if global_rights is None:
        global_rights = _cfg().global_rights
    if levels is None:
        levels = _cfg().right_level_tab
    args = args if isinstance(args, dict) else {}
    if cmd == 'userdb.telnet_access_set':
        from ax25.ax25_ports.telnet.telnet_auth import access_state
        mode = str(args['mode'])
        entry = user_db.get_entry(_base_call_of(str(args['call'])), add_new=False)
        old = access_state(entry)['mode'] if entry is not None else 'off'
        return 'telnet_open' if _TN_MODE_RANK.get(mode, 0) > _TN_MODE_RANK.get(old, 0) else ''
    if cmd == 'rights.block_list_set':
        new = {str(c).upper().strip() for c in args['calls']}
        return 'block_list_shorter' if _block_list_of(global_rights) - new else ''
    if cmd == 'userdb.entry_set':
        call = str(args['call']).upper().strip()
        fields = args['fields']
        entry = user_db.get_entry(call, add_new=False)
        if entry is None:
            return ''
        if 'blocked' in fields and not fields['blocked'] and bool(getattr(entry, 'blocked', False)):
            return 'unblock'
        if 'rights' in fields:
            key = str(getattr(entry, 'call_str', '') or call)
            old = _effective(user_db, key, _explicit_rights(entry))
            if rights_opened(old, _effective(user_db, key, fields['rights']), levels):
                return 'rights_more'
        return ''
    if cmd == 'userdb.entry_delete':
        stored = dict(_db_items(user_db))
        for call in args['calls']:
            key = str(call).upper().strip()
            entry = stored.get(key)
            if entry is None:
                continue
            if bool(getattr(entry, 'blocked', False)):
                return 'delete_opens'
            own = _explicit_rights(entry)
            if own is not None:
                del_db = _WithoutEntry(user_db, key)
                if rights_opened(own, _effective(del_db, key, None), levels):
                    return 'delete_opens'
        return ''
    if cmd == 'cfg.set':
        area, value = args['area'], args['value']
        if area == 'glb_rights':
            if not isinstance(value, dict):
                raise ValueError('glb_rights: no dict')
            # cfg.set puts the whole area: a missing key is what loading makes of it (SECURITY>RECHTE-40 KANN 1)
            old_level = str(global_rights.get('default_level', 'basic') or 'basic')
            new_level = str(value.get('default_level', 'basic') or 'basic')
            if rights_opened(old_level, new_level, levels):
                return 'default_level'
            if _block_list_of(global_rights) - _block_list_of(value):
                return 'block_list_shorter'
            if value.get('remote_access_allowed', True) and not global_rights.get('remote_access_allowed', True):
                return 'remote_access'
            if not value.get('login_required_for_extended', True) \
                    and global_rights.get('login_required_for_extended', True):
                return 'remote_access'
            return ''
        if area == 'right_level_tab':
            if not isinstance(value, dict):
                raise ValueError('right_level_tab: no dict')
            if not isinstance(levels, dict):
                return ''
            fallback = next((n for n in ('minimal', 'guest') if isinstance(value.get(n), dict)), None)
            for name in levels:
                if isinstance(value.get(name), dict):
                    # a station with this level gets more (a new level gives nothing until a station has it)
                    new_sets = _grant_sets(name, value)
                elif fallback is not None:
                    # removed: its stations get 'minimal', then 'guest' (_level_rights) (SECURITY>RECHTE-40 KANN 2)
                    new_sets = _grant_sets(fallback, value)
                else:
                    continue                    # removed without a fallback: no rights at all
                if _opened(_grant_sets(name, levels), new_sets):
                    return 'level_more'
            # R80: a level new in the table that stations already have (rights.level_rename to a new name came
            # first): today they get the fallback of a missing level ('minimal', then 'guest')
            have = {getattr(e, 'rights', None) for _c, e in _db_items(user_db)}
            now = next((n for n in ('minimal', 'guest') if isinstance(levels.get(n), dict)), None)
            for name, table in value.items():
                if name in levels or name not in have or not isinstance(table, dict):
                    continue
                now_sets = _grant_sets(now, levels) if now is not None else (set(), set(), False)
                if _opened(now_sets, _grant_sets(name, value)):
                    return 'level_more'
            return ''
    return ''


class _WithoutEntry:
    """ the user DB as it would be without one entry (rights_opening of a delete) """

    def __init__(self, user_db, key):
        self._udb, self._key = user_db, key

    def get_entry(self, call_str, add_new=False, **_kw):
        if str(call_str).upper() == self._key:
            return None
        return self._udb.get_entry(call_str, add_new=False)


def change_own_gui_password(call_str: str, old: str, new: str, user_db=None, by: str = 'local') -> str:
    """ R68 D (RECHTE>CORE-9): the own account changes its GUI password with the old one instead of a step-up.
    call_str is the logged-in account (never from the command's arguments). The role stays. '' = ok, else an
    error key: 'gui_err_old' (old password wrong or no role in effect), set_gui_access's keys for the new one.
    The caller puts it behind the login brake. """
    if user_db is None:
        user_db = _default_db()
    role = check_gui_login(call_str, str(old or ''), user_db)
    if not role:
        return 'gui_err_old'
    if str(new or '') == str(old or ''):
        return 'gui_err_same'
    return set_gui_access(call_str, role, str(new or ''), user_db=user_db, by=by)


def _audit_gui_access(action: str, call_str: str, by: str = 'local', **detail):
    """ one audit line (never the password); an audit error never stops the change """
    try:
        from core.security import get_security
        get_security().audit('web_sys', action, call=_base_call_of(call_str), by=by, **detail)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('gui_access_audit', type(ex).__name__),
                      f"PoPT Rights: audit of the GUI access failed ({type(ex).__name__})")


def _audit_password(action: str, call_str: str, by: str = 'local'):
    """ U7 (SECURITY>RECHTE-24 SOLL): a SYS/PRP password set or removed - the call only, never the password
    (nor its length). Without a running engine (console) this goes nowhere; the console writes audit_offline. """
    try:
        from core.security import get_security
        get_security().audit('rights', action, call=_base_call_of(call_str), by=by)
    except Exception as ex:     # an audit error never stops the change
        log_throttled(logger, logging.WARNING, ('rights_pw_audit', type(ex).__name__),
                      f"PoPT Rights: audit of the password change failed ({type(ex).__name__})")


def _factory_levels() -> tuple:
    from cfg.default_config import getNew_RightLevelTab
    return tuple(level for level in getNew_RightLevelTab() if level != TELNET_GUEST_LEVEL)


# H3 (Lücken-Audit R42 Teil 4): levels a station can be given (factory; the telnet guest level is fixed and
# belongs to no station). The sysop's own levels: known_rights_levels().
# Computed at the first use (cfg.default_config is core runtime) and kept on the module.
def _rights_levels() -> tuple:
    levels = globals().get('RIGHTS_LEVELS')
    if levels is None:
        levels = globals().setdefault('RIGHTS_LEVELS', _factory_levels())
    return levels


def known_rights_levels() -> tuple:
    """ Levels of the current configuration a station can be given (factory and own ones, sorted) """
    levels = _cfg().right_level_tab
    names = levels.keys() if isinstance(levels, dict) else _rights_levels()
    return tuple(sorted(str(level) for level in names if level != TELNET_GUEST_LEVEL))


def set_rights_level(call_str: str, level: str, user_db=None, by: str = 'local') -> str:
    """ H3, sysop only (local: GUI rights tab, console --set-level): sets the rights level of exactly this
    call (an SSID entry overrides its base call, as in the rights tab); no single rights, no TYP. The entry
    is made if missing. '' = ok, else an error key: 'rights_err_level' (not a known level), 'rights_err_call'. """
    level = str(level or '')
    if level not in known_rights_levels():
        return 'rights_err_level'
    if user_db is None:
        user_db = _default_db()
    call = str(call_str or '').upper().strip()
    entry = user_db.get_entry(call, add_new=True, with_ssid=True) if call else None
    stored = getattr(user_db, 'db', {})
    if not entry or getattr(entry, 'call_str', '') != call or stored.get(call) is not entry:
        return 'rights_err_call'        # no valid call, or a held call (volatile entry, never saved)
    old = getattr(entry, 'rights', None)
    old = old if isinstance(old, str) and old else ('custom' if isinstance(old, dict) and old else '-')
    entry.rights = level
    # lower (or unknown) level: at once (SECURITY>USERDB-21); higher or the same: background, within 1 s
    _save_change(user_db, revoke=level_lowered(old, level))
    logger.info(f"PoPT Rights: level of {call}: {old} -> {level} ({by})")
    try:
        from core.security import get_security
        get_security().audit('rights', 'level_set', call=call, by=by, level=level, old=old)
    except Exception as ex:     # an audit error never stops the change (like _audit_gui_access)
        log_throttled(logger, logging.WARNING, ('rights_level_audit', type(ex).__name__),
                      f"PoPT Rights: audit of the level change failed ({type(ex).__name__})")
    return ''


def custom_rights_items() -> tuple:
    """ L-R2: the items custom rights per call may name - what the rights tab offers (CLI commands of the
    'all' list, PRP functions, function rights), every CLI command the registry knows, and 'all' """
    from cli.cli_const import CLI_DEF_CMD_ALL, CLI_EXPLICIT_RIGHTS, CLI_FUNCTION_RIGHTS
    from prp.prp_const import PRP_FNC_TAB
    from core.rights.registry import CLI_PREFIX, FUNCTION_RIGHTS
    cmds = set(CLI_DEF_CMD_ALL) | {name[len(CLI_PREFIX):] for name in shared_registry().names()
                                   if name.startswith(CLI_PREFIX)}
    return (tuple(sorted(cmds)) + tuple(sorted(set(PRP_FNC_TAB) | set(CLI_FUNCTION_RIGHTS) | set(CLI_EXPLICIT_RIGHTS) | set(FUNCTION_RIGHTS)))
            + ('all',))


def normalize_custom_items(items) -> tuple:
    """ -> (items in their stored spelling, first occurrence kept; unknown items as given). CLI commands are
    upper case, PRP functions and function rights lower case, as in the rights tab. """
    known = {item.upper(): item for item in custom_rights_items()}
    found, unknown = [], []
    for item in items or ():
        text = str(item).strip()
        if not text:
            continue
        name = known.get(text.upper())
        if name is None:
            if text not in unknown:
                unknown.append(text)
        elif name not in found:
            found.append(name)
    return found, unknown


def _grant_sets(rights, levels: dict) -> tuple:
    """ (items without login, items with login, PRP admin) a level name or custom dict grants - for comparing
    old and new rights; 'all' stays an item (granted() replaces it without login by the 'basic' list) """
    if isinstance(rights, dict):
        table, custom = rights, True
    else:
        table = levels.get(rights) if isinstance(levels, dict) else None
        table, custom = (table if isinstance(table, dict) else {}), False
    without = set(granted(table, False, levels))
    with_ = set(granted(table, True, levels))
    prp_admin = 'prp_admin' in with_ or (custom and 'all' in with_) or (not custom and rights == PRP_ADMIN_LEVEL)
    return without, with_, prp_admin


def rights_opened(old, new, levels: dict) -> list:
    """ L-R2/L-R4 (SECURITY>RECHTE-12): what new rights (level name or custom dict) give that the old ones did not
    - sorted items, '<item> (without login)' for a right that was only given with login before. 'all' after the
    login covers every item but the PRP admin (N54). [] = no opening (the same or less). """
    return _opened(_grant_sets(old, levels), _grant_sets(new, levels))


def _opened(old_sets, new_sets) -> list:
    """ rights_opened on two _grant_sets results """
    old_wo, old_w, old_admin = old_sets
    new_wo, new_w, new_admin = new_sets
    opened = []

    def covered(item, old) -> bool:
        # SECURITY>KOORDINATION-540 K2: 'all' never gives an explicit_only right (gpio_*), so it covers none
        return item in old or ('all' in old and not _is_explicit_item(item))

    for item in sorted(new_w - {'prp_admin'}):
        if not covered(item, old_w):
            opened.append(item)
    for item in sorted(new_wo):
        if item not in old_wo and item not in opened:
            opened.append(f'{item} (without login)' if covered(item, old_w) else item)
    if new_admin and not old_admin:
        opened.append('prp_admin')
    return opened


def set_custom_rights(call_str: str, no_login, with_login, user_db=None, by: str = 'local') -> str:
    """ L-R2, sysop only (console --set-rights): own rights of exactly this call as the rights tab stores them
    ('Custom': lists without / with login, the routing marker set so nothing is merged in again). Items are
    checked against custom_rights_items(); an item in both lists is refused (the tab ticks one of the two).
    The entry is made if missing. '' = ok, else an error key: 'rights_err_item', 'rights_err_both',
    'rights_err_call'. Saved at once when it takes something away (SECURITY>USERDB-21). """
    no_login, bad_wo = normalize_custom_items(no_login)
    with_login, bad_w = normalize_custom_items(with_login)
    if bad_wo or bad_w:
        return 'rights_err_item'
    if set(no_login) & set(with_login):
        return 'rights_err_both'
    if user_db is None:
        user_db = _default_db()
    call = str(call_str or '').upper().strip()
    entry = user_db.get_entry(call, add_new=True, with_ssid=True) if call else None
    stored = getattr(user_db, 'db', {})
    if not entry or getattr(entry, 'call_str', '') != call or stored.get(call) is not entry:
        return 'rights_err_call'        # no valid call, or a held call (volatile entry, never saved)
    old_rights = _explicit_rights(entry)
    if old_rights is None:
        level, custom = inherited_rights(user_db, call)
        old_rights = custom if custom is not None else level
    old = old_rights if isinstance(old_rights, str) else 'custom'
    new = {'no_login': sorted(no_login), 'with_login': sorted(with_login), 'cli_rights': CUSTOM_CLI_RIGHTS}
    levels = _cfg().right_level_tab
    taken = bool(rights_opened(new, old_rights, levels))       # anything less than before
    given = bool(rights_opened(old_rights, new, levels))       # anything more
    entry.rights = new
    # USERDB>RECHTE-10: background only for a pure grant; less, mixed or unchanged: at once (in doubt revoke)
    _save_change(user_db, revoke=taken or not given)
    logger.info(f"PoPT Rights: custom rights of {call}: {len(no_login)} without, {len(with_login)} with login ({by})")
    try:
        from core.security import get_security
        get_security().audit('rights', 'custom_set', call=call, by=by, no_login=new['no_login'],
                             with_login=new['with_login'], old=old)
    except Exception as ex:     # an audit error never stops the change (like set_rights_level)
        log_throttled(logger, logging.WARNING, ('rights_custom_audit', type(ex).__name__),
                      f"PoPT Rights: audit of the custom rights failed ({type(ex).__name__})")
    return ''


# == R80 (KOORDINATION>RECHTE-57, CORE>RECHTE-7, SECURITY>CORE-173): the target of rights.level_rename and the
# fallback of rights.level_clear. Pure: they read the levels and the User-DB, never write. Fail closed: an unknown
# level or an error counts as 'grants more' (the core then asks for the step-up, net_admin.STEP_UP_IF).

def level_rename_target_error(old, new, levels=None) -> str:
    """ '' if rights.level_rename(old, new) may run, else the reason. new is a level of the table a station can
    be given (known_rights_levels: not the fixed telnet guest level), or - the level itself is renamed, as the
    rights level editor does it - old is such a level and new is no level yet (the window puts old's table under
    the new name right after). The same as old, an unknown old with an unknown new, or the telnet guest: refused. """
    if levels is None:
        levels = _cfg().right_level_tab
    if not isinstance(levels, dict):
        return 'no rights table'
    names = {str(name) for name in levels if name != TELNET_GUEST_LEVEL and isinstance(levels[name], dict)}
    if new == old:
        return 'the same level'
    if new in names:
        return ''
    if new not in levels and old in names:
        return ''
    return 'not a level of the rights table'


def level_grants_more(old_level, new_level, levels=None) -> bool:
    """ True if a station moved from old_level to new_level gets any right it did not have (rights_opened, the
    PRP admin included). An unknown or not comparable level on either side, or an error: True (fail closed). """
    try:
        if levels is None:
            levels = _cfg().right_level_tab
        if not isinstance(levels, dict) or not isinstance(old_level, str) or not isinstance(new_level, str):
            return True
        if not isinstance(levels.get(old_level), dict) or not isinstance(levels.get(new_level), dict):
            return True
        return bool(rights_opened(old_level, new_level, levels))
    except Exception as ex:     # noqa: BLE001 - fail closed
        log_throttled(logger, logging.WARNING, ('rights_level_more', type(ex).__name__),
                      f'PoPT Rights: level comparison failed ({type(ex).__name__})')
        return True


def level_clear_grants_more(level, user_db=None, levels=None, global_rights=None) -> bool:
    """ True if rights.level_clear(level) gives any entry with this level more: its fallback (an SSID entry: the
    base call's own rights unless they are this level too; else the default level) grants a right the level does
    not. No entry with the level: False (nothing changes). An unknown level or fallback, or an error: True. """
    try:
        if user_db is None:
            user_db = _default_db()
        if levels is None:
            levels = _cfg().right_level_tab
        if global_rights is None:
            global_rights = _cfg().global_rights
        if not isinstance(level, str) or user_db is None or not isinstance(levels, dict):
            return True
        if not isinstance(getattr(user_db, 'db', None), dict):
            return True
        stored = dict(_db_items(user_db))
        default = str((global_rights or {}).get('default_level', 'basic') or 'basic')
        level_sets = None
        for call, entry in stored.items():
            if getattr(entry, 'rights', None) != level:
                continue
            if level_sets is None:
                if not isinstance(levels.get(level), dict):
                    return True
                level_sets = _grant_sets(level, levels)
            key = str(getattr(entry, 'call_str', '') or call).upper()
            base = _base_call_of(key)
            fallback = None
            if base != key:
                fallback = _explicit_rights(stored.get(base))
                if fallback == level:
                    fallback = None             # cleared too: the base gets the default level
            if fallback is None:
                fallback = default
            if isinstance(fallback, str) and not isinstance(levels.get(fallback), dict):
                return True                     # the fallback is no level of the table (or the one cleared)
            if fallback == level or _opened(level_sets, _grant_sets(fallback, levels)):
                return True
        return False
    except Exception as ex:     # noqa: BLE001 - fail closed
        log_throttled(logger, logging.WARNING, ('rights_clear_more', type(ex).__name__),
                      f'PoPT Rights: level clear comparison failed ({type(ex).__name__})')
        return True


def rights_overview(user_db=None, global_rights=None, levels=None) -> dict:
    """ L-W1 (System-Web section 'rights', read only, role admin; DEV-Web shows it): the rights of this station
    as plain data - never a password, hash or IP. Calls: only entries with something set (own rights, blocked,
    a password, telnet mode or System-Web role). Tk-free, never raises for a broken entry. """
    if user_db is None:
        user_db = _default_db()
    glb = global_rights if isinstance(global_rights, dict) else _cfg().global_rights
    levels = levels if isinstance(levels, dict) else _cfg().right_level_tab
    level_rows = []
    for name in sorted(levels if isinstance(levels, dict) else ()):
        table = levels.get(name) if isinstance(levels.get(name), dict) else {}
        no_login, with_login = _as_list(table.get('no_login')), _as_list(table.get('with_login'))
        level_rows.append({'name': str(name), 'no_login': len([i for i in no_login if i != 'all']),
                           'with_login': len([i for i in with_login if i != 'all']),
                           'all': 'all' in no_login + with_login, 'protected': name in PROTECTED_LEVELS})
    try:
        from ax25.ax25_ports.telnet.telnet_auth import access_state
    except ImportError:
        access_state = None

    def _count(rights, key) -> int:
        return len([i for i in _as_list(rights.get(key)) if i != 'all']) if isinstance(rights, dict) else 0
    calls = []
    db = getattr(user_db, 'db', None)
    for call in sorted(db if isinstance(db, dict) else ()):
        entry = db.get(call)
        try:
            rights = _explicit_rights(entry)
            tn = access_state(entry) if access_state is not None else {}
            row = {'call': str(call),
                   'rights': rights if isinstance(rights, str) else ('custom' if rights else ''),
                   'custom_no_login': _count(rights, 'no_login'), 'custom_with_login': _count(rights, 'with_login'),
                   'custom_all': isinstance(rights, dict) and 'all' in _as_list(rights.get('no_login'))
                   + _as_list(rights.get('with_login')),
                   'blocked': bool(getattr(entry, 'blocked', False)),
                   'prp_pw': bool(getattr(entry, 'prp_pw_sha256', None)),       # N169: the PRP secret
                   'sys_pw': bool(getattr(entry, 'auth_password', None)),
                   # row keys of the System-Web rights view (web/sys_facade.py, sys.js), no string-tab keys: in
                   # double quotes, test_telnet_gui reads every 'tn_...' in single quotes here as a text key
                   "tn_mode": str(tn.get('mode') or 'off'), "tn_pw": bool(tn.get('pw_set')),
                   'gui_role': str(getattr(entry, 'gui_role', '') or '') if str(getattr(entry, 'gui_role', '') or '')
                   in GUI_ROLES else '',
                   'gui_pw': bool(getattr(entry, 'gui_pw_hash', None))}
        except Exception as ex:     # noqa: one broken entry never hides the others
            log_throttled(logger, logging.WARNING, ('rights_overview', type(ex).__name__),
                          f"PoPT Rights: overview skips an entry ({type(ex).__name__})")
            continue
        if row['rights'] or row['blocked'] or row['prp_pw'] or row['sys_pw'] or row["tn_mode"] != 'off' \
                or row["tn_pw"] or row['gui_role'] or row['gui_pw']:
            calls.append(row)
    return {'default_level': str(glb.get('default_level', 'basic') or 'basic'),
            'remote_locked': bool(remote_control_locked()),
            'remote_access_allowed': bool(glb.get('remote_access_allowed', True)),
            'login_required_for_extended': bool(glb.get('login_required_for_extended', True)),
            'block_list': [str(c).upper() for c in (glb.get('block_list') or ())],
            'levels': level_rows, 'calls': calls}


def _base_call_of(call_str: str) -> str:
    return call_tuple_fm_call_str(str(call_str or ''))[0]


def merge_routing_cmds(rights: dict) -> bool:
    """Once per custom right set (marker 'cli_rights', like routing['cli_rights'] for the
    levels): the routing display and IP commands, but only if the user has all commands of
    the old 'basic' level without login. Removing them later is respected. True = changed."""
    from cli.cli_const import CLI_DEF_CMD_ALL, CLI_ROUTING_CMDS, CLI_IP_CMDS
    if int(rights.get('cli_rights', 0) or 0) >= CUSTOM_CLI_RIGHTS:
        return False
    rights['cli_rights'] = CUSTOM_CLI_RIGHTS
    no_login = rights.get('no_login')
    if not isinstance(no_login, list):
        return True
    if 'all' not in no_login and not all(cmd in no_login for cmd in CLI_DEF_CMD_ALL
                                         if cmd not in CLI_ROUTING_CMDS + CLI_IP_CMDS):
        return True
    for cmd in CLI_ROUTING_CMDS + CLI_IP_CMDS:
        if cmd not in no_login:
            no_login.append(cmd)
    return True


# N54 (user decision): 'all' in no_login never counts without login - there the station gets the
# no_login list of this level instead ("like a user"); with the SYS/PRP login 'all' counts.
NO_LOGIN_ALL_FALLBACK = 'basic'
# N54: PRP admin only for the level PRP_ADMIN_LEVEL (UserDB/rights_values.py)


def _as_list(value) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def granted(rights: dict, is_logged_in: bool, levels: dict) -> list:
    """ N54: the items a rights dict grants (copy). Without login: no_login, where 'all' is replaced by
    the no_login list of NO_LOGIN_ALL_FALLBACK (without 'all'). With login: no_login + with_login, 'all' kept. """
    no_login = _as_list((rights or {}).get('no_login'))
    if is_logged_in:
        result = no_login
        for item in _as_list((rights or {}).get('with_login')):
            if item not in result:
                result.append(item)
        return result
    if 'all' not in no_login:
        return no_login
    fallback = (levels or {}).get(NO_LOGIN_ALL_FALLBACK) if isinstance(levels, dict) else None
    result = [item for item in no_login if item != 'all']
    for item in _as_list((fallback or {}).get('no_login') if isinstance(fallback, dict) else None):
        if item != 'all' and item not in result:
            result.append(item)
    return result


# Global switch 'lock remote control' (core/security/remote_lock, DEV-Security; spec DEV-Rechte
# berichte/SPEC_FERNSTEUERUNG_SPERREN.md): PRP functions refused while locked - admin, log download and the
# remote monitors (they show other stations' traffic) and the user DB sync. cli_esc (compression of the CLI
# stream) stays.
REMOTE_LOCK_PRP_FUNCTIONS = frozenset({'prp_admin', 'prp_log_dl', 'gui_rem_mon', 'cli_rem_mon', 'remote_monitor',
                                       'userdb_sync'})   # PRIO 91 S3e: the user DB sync writes the DB


def remote_control_locked() -> bool:
    """ True while remote control is locked; only asks core/security/remote_lock (which never raises and counts
    an error as locked). """
    try:
        return _late('is_remote_locked')() is not False
    except Exception as ex:     # R59 SECURITY-295: the late import (or the call) failed: locked, fail closed
        log_throttled(logger, logging.WARNING, ('rights_remote_lock', type(ex).__name__),
                      f"PoPT Rights: remote lock not readable ({type(ex).__name__}), counted as locked")
        return True


def _report_lock_refused(what: str, call_str: str) -> None:
    """ Tell core/security/remote_lock about a refusal; an error of it never undoes the refusal """
    try:
        _late('remote_lock_refused')(what, call_str)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('rights_remote_lock_report', type(ex).__name__),
                      f"PoPT Rights: report of a remote lock refusal failed ({type(ex).__name__})")


class PRPRightsManager:
    """
    by Grok AI
    Zentrale Rechteverwaltung für PoPT.
    - Vordefinierte Levels (z. B. 'guest', 'basic') mit no_login/with_login-Rechten.
    - Benutzerdefinierte Levels (überschreiben in User-DB).
    - Kombiniert globale Config (POPT_CFG) mit User-DB.
    - Alle DB-Zugriffe gekapselt → später auf dict umstellbar.
    - Sendet Responses bei verbotenen Aktionen (z. B. NACK).
    - Speichert Auth-Passwort in User-DB-Rechten.
    """

    def __init__(self,
                 popt_handler,
                 prp_root=None,
                 ):
        self._prp_root = prp_root
        self._user_db  = popt_handler.userDB

        # N54: no more prp_admin for every level (_ensure_prp_admin_rights wrote it into with_login of
        # all levels on every start); PRP admin needs the level 'admin', see _prp_admin_allowed
        # Rights hunt R42 (DEV-Rechte): levels and global rights are read live (properties below). One manager
        # lives as long as its connection, and the rights editor replaces both dicts (set_right_level_tab,
        # set_global_rights): a block list entry, 'remote access off', a lower default level or a right taken
        # out of a level did not reach open CLI/PRP sessions until they reconnected.

    # A value set on the instance (tests) overrides the live config; production never sets one.
    @property
    def _predefined_levels(self):
        override = self.__dict__.get('_levels_override')
        return _cfg().right_level_tab if override is None else override

    @_predefined_levels.setter
    def _predefined_levels(self, value):
        self.__dict__['_levels_override'] = value

    @property
    def _global_rights(self):
        override = self.__dict__.get('_glb_override')
        return _cfg().global_rights if override is None else override

    @_global_rights.setter
    def _global_rights(self, value):
        self.__dict__['_glb_override'] = value

    # ===================================================================
    # Öffentliche API
    # ===================================================================
    def is_remote_access_allowed(self, call_str: str):
        """Prüft generellen Remote-Zugriff (globale + block)"""
        if not self._global_rights.get('remote_access_allowed', True):
            logger.info(f"PoPT Rights: Global remote access disabled for {call_str}")
            #self._send_denied_response("Remote access globally disabled")
            return False

        # U8 / F6: the block list and the base call's flag also block all SSIDs (one check: blocked_reason)
        reason = blocked_reason(call_str, self._user_db, self._global_rights)
        if reason == 'block_list':
            logger.info(f"PoPT Rights: Remote blockiert (globale Blockliste): {call_str}")
            self._send_denied_response("Blocked by global blocklist")
            return False
        if reason:
            logger.info(f"PoPT Rights: Remote blockiert (User-DB): {call_str}")
            self._send_denied_response("Blocked in user database")
            return False

        return True

    def is_blocked(self, call_str: str) -> bool:
        return bool(blocked_reason(call_str, self._user_db, self._global_rights))

    def is_function_allowed(self, call_str: str, function: str):
        """ PRP function (e.g. 'gui_rem_mon', 'prp_admin', a PRP state key) for the station on the PRP link.
        Remote lock: admin, log download and the remote monitors are refused (REMOTE_LOCK_PRP_FUNCTIONS). """
        if function in REMOTE_LOCK_PRP_FUNCTIONS and remote_control_locked():
            # R59 SECURITY-295: refuse first, then report (the report cannot stop the refusal)
            self._send_denied_response(f"Function <{function}> refused: remote control is locked")
            _report_lock_refused(f'PRP function {function}', call_str)
            return False
        if not CORE_RIGHTS:
            return self._legacy_is_function_allowed(call_str, function)
        if self._prp_root is None:
            return False
        if not self.is_remote_access_allowed(call_str):
            return False
        # L3: a telnet guest (also behind a local link) has guest rights and no PRP login
        fixed = fixed_rights_level(getattr(self._prp_root, 'connection', None))
        if fixed:
            login = None
        else:
            login = 'prp' if self._prp_root.prp_auth.is_authenticated(call_str) else None
        allowed = self._core_allowed(call_str, [function], 'prp', login, fixed) == [function]
        if not allowed:
            self._send_denied_response(f"Function <{function}> not allowed for your access level")
        return allowed

    def get_allowed_cli_commands(self, call_str: str, cli_type: str, is_auth: bool, level: str = ''):
        """ CLI commands of this CLI type the station may use.
        is_auth: SYS login of this connection. level: fixed rights level of the connection instead of the
        call's (L3: telnet guest); then a PRP login of that call elsewhere does not count.
        Remote lock: no login counts (only the lists without login), whatever is_auth says. """
        locked = remote_control_locked()
        if locked:
            is_auth = False
        if not CORE_RIGHTS:
            return self._legacy_get_allowed_cli_commands(call_str, cli_type, is_auth, level)
        if not self.is_remote_access_allowed(call_str):
            return []
        if is_auth:
            login = 'sys'
        elif locked:
            login = None
        elif not level and self._prp_root is not None and self._prp_root.prp_auth.is_authenticated(call_str):
            login = 'prp'
        else:
            login = None
        return self._core_allowed(call_str, list(self._get_base_cli_commands(cli_type)), 'ax25', login, level)

    def is_cli_right(self, call_str: str, right: str, is_auth: bool, level: str = '') -> bool:
        """ Function right for CLI commands (e.g. CLI_RIGHT_ROUTING_SYSOP), without PRP. is_auth: SYS login.
        level: see get_allowed_cli_commands. A right unknown to core/rights (a typo, a right never
        registered) is refused, also through 'all' after the login (fail closed, Fehlerjagd R42). """
        if not self._known_cli_right(right):
            return False
        if not CORE_RIGHTS:
            return self._legacy_is_cli_right(call_str, right, is_auth, level)
        if not self.is_remote_access_allowed(call_str):
            return False
        return self._core_allowed(call_str, [right], 'ax25', 'sys' if is_auth else None, level,
                                  merge_base=False) == [right]

    def sys_login_sysop(self, call_str: str, level: str = '') -> bool:
        """ E12.08 (DEV-Security): does the SYS login make this station the station sysop? Only the level admin
        (PRP_ADMIN_LEVEL) and custom rights of the call with 'all' (manual: "Alle Sysop-Befehle gibt es mit der
        Stufe admin"). SYS on any other level - guest, basic, extended, own levels, even with 'all' in their
        lists - gives only that level's rights. level: a fixed level of the connection (telnet guest, a call
        taken over by an alias): never the sysop. Remote access off: False. Errors: False (fail closed). """
        try:
            if level or not self._global_rights.get('remote_access_allowed', True):
                return False
            name, custom = self._get_user_level(call_str)
            if custom:
                return 'all' in _as_list(custom.get('no_login')) + _as_list(custom.get('with_login'))
            return name == PRP_ADMIN_LEVEL
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('sys_login_sysop', type(ex).__name__),
                          f"PoPT Rights: sysop check after SYS failed ({type(ex).__name__}), refused")
            return False

    def cli_right_named(self, call_str: str, right: str, is_auth: bool, level: str = '') -> bool:
        """ E12.08: the function right is named in the station's rights (level or custom; with is_auth the 'with
        login' list too) - 'all' does not count here: below the sysop (sys_login_sysop) a sysop function right
        (security_sysop, routing_sysop ...) is given one by one, never through 'all' of a level like extended.
        Errors: False (fail closed). """
        try:
            if level:
                rights = self._level_rights(level)
            else:
                name, custom = self._get_user_level(call_str)
                rights = custom if custom else self._level_rights(name)
            return right in granted(rights, is_auth, self._predefined_levels)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('cli_right_named', type(ex).__name__),
                          f"PoPT Rights: named right check failed ({type(ex).__name__}), refused")
            return False

    def _known_cli_right(self, right) -> bool:
        """ is_cli_right: a CLI command or a function right registered in core/rights (FUNCTION_RIGHTS);
            else False and one throttled warning per name. Errors: False. """
        try:
            if isinstance(right, str) and right and self._core_registry().known(right_of(right)):
                return True
        except Exception as ex:      # fail closed, like every other error of the rights check
            log_throttled(logger, logging.ERROR, ('cli_right_known', type(ex).__name__),
                          f"PoPT Rights: right lookup failed ({type(ex).__name__}), refused")
            return False
        log_throttled(logger, logging.WARNING, ('cli_right_unknown', str(right)[:40]),
                      f"PoPT Rights: unknown right {str(right)[:40]!r} asked, refused (fail closed)")
        return False

    # == R4: the decision through core/rights ======================================================
    def _core_registry(self) -> RightsRegistry:
        reg = getattr(self, '_core_base_registry', None)
        if reg is None:
            reg = self._core_base_registry = shared_registry()
        return reg

    def _core_allowed(self, call_str: str, items, path: str, login, fixed_level: str = '',
                      merge_base: bool = True) -> list:
        """ The legacy items (CLI commands, function names) of the list this station may use.
        path: 'ax25' (CLI) or 'prp'; a fixed level TELNET_GUEST_LEVEL is the telnet guest (path telnet,
        claimed); another fixed level replaces the call's rights. Blocking is checked by the caller.
        Legacy items unknown to the registry (PRP state keys, own names in the levels) only come through the
        lists or 'all' - like before. merge_base=False: custom rights without their base 'minimal' (is_cli_right
        always worked so). Fail closed: an error gives nothing. """
        try:
            levels = self._predefined_levels if isinstance(self._predefined_levels, dict) else {}
            if fixed_level:
                level, custom = fixed_level, None
            else:
                level, custom = self._get_user_level(call_str)
            if not custom:
                self._level_rights(level)       # U17: warns once about a missing level
            registry, role_tab = self._core_tables(items, levels, custom)
            user = user_rights_from_legacy(custom if custom else level, levels, registry, merge_base)
            policy = Policy(registry, caps=_CAPS_OPTION if RIGHTS_CAPS else NO_CAPS, lookup=lambda _identity: user,
                            role_tab=role_tab)
            if fixed_level == TELNET_GUEST_LEVEL:
                identity = make_identity(call_str, 'telnet', 'in', 'claimed')
            else:
                identity = make_identity(call_str, path, 'in', 'link')
            if login:
                identity = with_login(identity, login)
            allowed = set(policy.allowed(identity, [right_of(item) for item in items]))
            return [item for item in items if right_of(item) in allowed]
        except Exception as ex:
            logger.error(f"PoPT Rights: check failed for {call_str}: {ex}")
            return []

    def _core_tables(self, items, levels: dict, custom):
        """ (registry, role table) for the levels as they are now; cached by content (the rights editor
        changes the level table in place - a changed table builds new ones). """
        registry = self._core_registry_for(items, levels, custom)
        key = (repr(levels), tuple(sorted(registry.names())) if registry is not self._core_registry() else ())
        cached = getattr(self, '_core_cache', None)
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]
        role_tab = role_tab_from_levels(levels, registry)
        self._core_cache = (key, registry, role_tab)
        return registry, role_tab

    def _core_registry_for(self, items, levels: dict, custom) -> RightsRegistry:
        """ The registry plus every legacy name of the request, the levels and the custom rights it does not
        know (min role 'restricted': they come only through the explicit lists or 'all'). """
        base = self._core_registry()
        names = set(items)
        for rights in list(levels.values()) + [custom]:
            if isinstance(rights, dict):
                for key in ('no_login', 'with_login'):
                    names.update(_as_list(rights.get(key)))
        extra = [right_of(name) for name in names if name != 'all' and not base.known(right_of(name))]
        if not extra:
            return base
        registry = RightsRegistry(base.rights())
        for name in set(extra):
            registry.register(Right(name, 'legacy', 'restricted'))
        return registry

    def _legacy_is_function_allowed(self, call_str: str, function: str):
        """Prüft eine spezifische Funktion (z. B. 'remote_monitor')"""
        if self._prp_root is None :
            return False

        # == Generell kein Remote Access
        if not self.is_remote_access_allowed(call_str):
            return False

        # == User level und Custom CMDs von UserDB holen
        # L3: a telnet guest (also behind a local link) has guest rights and no PRP login
        fixed = fixed_rights_level(getattr(self._prp_root, 'connection', None))
        if fixed:
            level, custom = fixed, None
        else:
            level, custom = self._get_user_level(call_str)
        rights = custom or self._level_rights(level)

        # == PRP Auth-Check
        is_logged_in = False if fixed else self._prp_root.prp_auth.is_authenticated(call_str)  # Auth-Check

        if function == PRP_ADMIN_FNC:
            # N54: only the level 'admin' or custom rights that name it; no automatic grant with the login
            allowed = self._prp_admin_allowed(level, custom, is_logged_in)
        else:
            # == Rechte-Prüfung: eingeloggte User erben no_login + with_login; 'all' only with login (N54)
            def _check_rights(src):
                items = granted(src, is_logged_in, self._predefined_levels)
                return function in items or 'all' in items

            allowed = _check_rights(rights)
            if not allowed and custom:
                # Fallback: Custom-Rechte überschreiben vordefinierte nicht vollständig.
                # Wenn die Funktion im Custom-Dict fehlt, im vordefinierten Level suchen.
                allowed = _check_rights(self._custom_base_rights())
        if not allowed:
            msg = f"Function <{function}> not allowed for your access level"
            self._send_denied_response(msg)
        return allowed

    def _prp_admin_allowed(self, level: str, custom, is_logged_in: bool) -> bool:
        """ N54: PRP admin for the level 'admin' and for custom rights per call that name 'prp_admin' or
        'all' (set locally by the sysop). Never through another level, 'all' without login does not count. """
        if custom:
            items = granted(custom, is_logged_in, self._predefined_levels)
        elif level == PRP_ADMIN_LEVEL:
            items = granted(self._level_rights(level), is_logged_in, self._predefined_levels)
        else:
            return False
        return PRP_ADMIN_FNC in items or 'all' in items

    # == CLI CMD's
    def _legacy_get_allowed_cli_commands(self, call_str: str, cli_type: str, is_auth: bool, level: str = ''):
        """Filtert CLI-Commands pro User/Level/CLI-Typ.
        level: fixed rights level instead of the call's (L3: telnet guest -> 'guest'); then a PRP
        login of that call elsewhere does not count, only is_auth of this connection."""
        fixed = bool(level)
        if fixed:
            custom = None
        else:
            level, custom = self._get_user_level(call_str)
        rights = custom or self._level_rights(level)

        # == Generell kein Remote Access
        if not self.is_remote_access_allowed(call_str):
            return []

        if self._prp_root is None or fixed:
            is_logged_in = is_auth
        else:
            is_logged_in = self._prp_root.prp_auth.is_authenticated(call_str) or is_auth

        # Custom-Rechte mit vordefiniertem Level mergen (als Ergänzung) - on a copy: the stored custom
        # rights of the entry stay as the sysop set them
        if custom:
            # L22: merged into new lists - the stored custom dict stays as the sysop set it.
            # N54: the base of custom rights is 'minimal', not the (now larger) guest list
            predefined = self._custom_base_rights()
            merged = {}
            for k in ('no_login', 'with_login'):
                merged[k] = _as_list(rights.get(k))
                for cmd in predefined.get(k, []):
                    if cmd not in merged[k]:
                        merged[k].append(cmd)
            rights = merged

        allowed = granted(rights, is_logged_in, self._predefined_levels)

        # CLI-Typ-spezifische Basis (aus deiner CLI-Liste)
        base_commands = self._get_base_cli_commands(cli_type)

        # Filtern: Nur erlaubte aus Base zurückgeben
        if 'all' in allowed:      # God Mode (N54: only after the login)
            return base_commands  # Alle des CLI-Typs

        return [cmd for cmd in base_commands if cmd in allowed]

    def _legacy_is_cli_right(self, call_str: str, right: str, is_auth: bool, level: str = '') -> bool:
        """Funktions-Recht für CLI-Befehle (z. B. CLI_RIGHT_ROUTING_SYSOP), ohne PRP:
        Level/Custom-Rechte des Users, 'all' gilt als erlaubt (N54: nur nach dem Login).
        level: see get_allowed_cli_commands."""
        if not self.is_remote_access_allowed(call_str):
            return False
        if level:
            custom = None
        else:
            level, custom = self._get_user_level(call_str)
        if _is_explicit_item(right):
            # SECURITY>KOORDINATION-540 K3: as core/rights - only the call's own rights, only after the login,
            # never a level and never 'all'
            own = custom if isinstance(custom, dict) else {}
            items = list(own.get('no_login') or []) + list(own.get('with_login') or [])
            return bool(is_auth) and right in items
        rights = custom or self._level_rights(level)
        allowed = granted(rights, is_auth, self._predefined_levels)
        return right in allowed or 'all' in allowed

    # == Passwort-Management
    # N169 (doc/protokolle/prp.md 3.2a): the SYS password (auth_password, clear text) and the PRP secret
    # (prp_pw_sha256, H = SHA256(password) only) are apart; changing one never changes the other.
    def get_auth_password(self, call_str: str):
        """ the SYS password of call_str (clear text; SYS login of the CLI only since N169) or None """
        # U8 / F6: the login password belongs to the base call; an older one on the SSID entry still works
        base, entry = self._rights_entries(call_str)
        for src in (base, entry):
            value = getattr(src, 'auth_password', None) if src is not None else None
            if value:
                return value
        return None

    def get_sys_login_password(self, call_str: str):
        """ N169: the SYS password (the same as get_auth_password, the clearer name) """
        return self.get_auth_password(call_str)

    def get_prp_secret(self, call_str: str):
        """ N169: H = SHA256(PRP password) of call_str, 32 bytes, base call first, else the SSID entry; None if
        none or unreadable (fail closed). The PRP login needs only H, never the password. """
        from UserDB.prp_secret import entry_secret
        base, entry = self._rights_entries(call_str)
        for src in (base, entry):
            value = entry_secret(src)
            if value:
                return value
        return None

    def set_auth_password(self, call_str: str, password: str):
        """ the SYS password in clear text on the base call, without checks (old interface; prefer
        set_sys_login_password) """
        # R17: stored on the base call, where get_auth_password looks first (like set_telnet_access)
        entry = self._user_db.get_entry(self._base_call(call_str), add_new=True)
        if entry:
            replaced = bool(getattr(entry, 'auth_password', None))
            setattr(entry, 'auth_password', password)
            # a replaced password revokes the old one: at once (SECURITY>USERDB-21); a first one: background
            _save_change(self._user_db, revoke=replaced)
            logger.info(f"PoPT Rights: SYS password of {call_str} set")

    def set_sys_login_password(self, call_str: str, password: str, by: str = 'local') -> str:
        """ N169 / N50 (console_access.SYS_SETTER): the SYS password, '' = stored, else an error text. Same rules as
        the PRP password (prp/prp_password.py); an older one on an SSID entry goes (U7). The PRP secret stays. """
        from prp.prp_password import SYS_PW_MIN_LEN, check_prp_password, sys_password_warning
        error = check_prp_password(password, min_len=SYS_PW_MIN_LEN)
        if error:
            return error
        call_str = self._base_call(call_str)
        if not self._user_db.get_entry(call_str, add_new=True):
            return f"no user DB entry for '{call_str}'"
        self.set_auth_password(call_str, password)
        if self._clear_ssid_field(call_str, 'auth_password'):
            _save_change(self._user_db, revoke=True)
        self._keep_sync(call_str)
        _audit_password('sys_pw_set', call_str, by)
        if sys_password_warning(password):
            logger.warning(f"PoPT Rights: SYS password of {call_str} set, but shorter than recommended (BayCom)")
        return ''

    def clear_sys_login_password(self, call_str: str, by: str = 'local'):
        """ N169: the SYS password off on the base call and every SSID entry of it (no SYS login); PRP stays """
        if self._clear_field(call_str, 'auth_password'):
            self._keep_sync(self._base_call(call_str))
            logger.info(f"PoPT Rights: SYS password of {call_str} removed")
            _audit_password('sys_pw_removed', self._base_call(call_str), by)

    def has_sys_login_password(self, call_str: str) -> bool:
        return self._has_field(call_str, 'auth_password')

    def set_prp_password(self, call_str: str, password: str, by: str = 'local') -> str:
        """ PRP login password for GUI and console tools: '' = stored, else an error text.
        Checks the rules (prp/prp_password.py, min. 10 characters, C6). N169: stored only as H = SHA256(password) in
        prp_pw_sha256 of the base call, never in clear text; the SYS password stays as it is.
        U7 (SECURITY>RECHTE-24): an older secret on an SSID entry of the call is removed - it would come back
        once the base call's is removed (get_prp_secret falls back to it). One audit line, never the password. """
        from prp.prp_password import check_prp_password
        from UserDB.prp_secret import PRP_SECRET_FIELD, prp_hash_hex
        error = check_prp_password(password)
        if error:
            return error
        call_str = self._base_call(call_str)
        entry = self._user_db.get_entry(call_str, add_new=True)
        if not entry:
            return f"no user DB entry for '{call_str}'"
        replaced = bool(getattr(entry, PRP_SECRET_FIELD, None))
        setattr(entry, PRP_SECRET_FIELD, prp_hash_hex(password))
        # PRIO 104 K-4 (SECURITY>PRP-66): only whether it was long enough, never the length or the password
        setattr(entry, PRP_PW_LEN_FIELD, len(str(password)) >= PRP_PW_GOOD_LEN)
        replaced = self._clear_ssid_field(call_str, PRP_SECRET_FIELD) or replaced
        self._clear_flag(call_str, PRP_PW_LEN_FIELD, keep_base=True)
        # a replaced secret revokes the old one: at once (SECURITY>USERDB-21); a first one: background
        _save_change(self._user_db, revoke=replaced)
        self._keep_sync(call_str)
        logger.info(f"PoPT Rights: PRP password of {call_str} set")
        _audit_password('prp_pw_set', call_str, by)
        return ''

    def clear_prp_password(self, call_str: str, by: str = 'local'):
        """ Removes the PRP secret of call_str: on the base call AND on every SSID entry of it (U7,
        SECURITY>RECHTE-24). N169: the SYS password stays (clear_sys_login_password). Saved at once. """
        from UserDB.prp_secret import PRP_SECRET_FIELD
        self._clear_flag(call_str, PRP_PW_LEN_FIELD)            # K-4: first, so the save below takes it along
        removed = self._clear_field(call_str, PRP_SECRET_FIELD)
        if removed:
            self._note_revoked(self._base_call(call_str), True)
            logger.info(f"PoPT Rights: PRP password of {call_str} removed")
            _audit_password('prp_pw_removed', self._base_call(call_str), by)

    def _note_revoked(self, base: str, revoked: bool):
        """ R68 (SECURITY>KOORDINATION-405 KANN): the user DB keeps the removed PRP passwords apart, so a downgrade
        and upgrade never migrates one back from the SYS password; a user DB without that list: nothing """
        note = getattr(self._user_db, 'note_prp_revoked', None)
        if callable(note):
            try:
                note(base, revoked)
            except Exception as ex:     # noqa: BLE001 - the password change itself is saved
                logger.warning(f"PoPT Rights: list of removed PRP passwords not updated ({type(ex).__name__})")

    def _keep_sync(self, base: str):
        """ R68 (DEV-PRP F1): an own PRP password (not the SYS one) is kept apart with H(SYS) of now, so a downgrade
        and upgrade gives it back instead of migrating the SYS password over it """
        sync = getattr(self._user_db, 'prp_keep_sync', None)
        if callable(sync):
            try:
                sync([base])
            except Exception as ex:     # noqa: BLE001 - the password change itself is saved
                logger.warning(f"PoPT Rights: kept PRP password not updated ({type(ex).__name__})")

    def prp_same_as_sys(self, call_str: str) -> bool:
        """ R68 (SECURITY>KOORDINATION-405 S6): the PRP password of the base call is its SYS password (left so by
        the N169 migration, or set alike) - removing one leaves the other; the console and the rights tab say so
        and offer to remove both. Never a password or hash out of here. """
        from UserDB.prp_secret import same_as_sys
        return same_as_sys(self._user_db.get_entry(self._base_call(call_str), add_new=False) or None)

    def prp_pw_len_ok(self, call_str: str):
        """ PRIO 104 K-4 (SECURITY>PRP-66): True/False whether the PRP password in use (base call first, else the
        SSID entry, as get_prp_secret) had at least PRP_PW_GOOD_LEN characters when it was set; None = unknown
        (no PRP password, set before R71, migrated from the SYS password or an error). Only the console's warning
        reads it - it never refuses anything. """
        from UserDB.prp_secret import entry_secret
        try:
            base, entry = self._rights_entries(call_str)
            for src in (base, entry):
                if entry_secret(src):
                    value = getattr(src, PRP_PW_LEN_FIELD, None)
                    return value if isinstance(value, bool) else None
        except Exception as ex:     # noqa: BLE001 - unknown, the console says pw_unknown
            log_throttled(logger, logging.WARNING, ('prp_pw_len_ok', type(ex).__name__),
                          f"PoPT Rights: PRP password length mark unreadable ({type(ex).__name__})")
        return None

    def has_prp_password(self, call_str: str) -> bool:
        """ a PRP secret on the base call or on any of its SSID entries (what clear_prp_password removes) """
        from UserDB.prp_secret import PRP_SECRET_FIELD
        return self._has_field(call_str, PRP_SECRET_FIELD)

    def _ssid_entries(self, base: str) -> list:
        stored = getattr(self._user_db, 'db', None)
        if not isinstance(stored, dict):
            return []
        return [entry for key, entry in list(stored.items()) if str(key).startswith(base + '-')]

    def _has_field(self, call_str: str, field: str) -> bool:
        base = self._base_call(call_str)
        entry = self._user_db.get_entry(base, add_new=False)
        if entry and getattr(entry, field, None):
            return True
        return any(getattr(e, field, None) for e in self._ssid_entries(base))

    def _clear_ssid_field(self, base: str, field: str) -> bool:
        """ field off on every entry <base>-<ssid>; True if one had it """
        removed = False
        for entry in self._ssid_entries(base):
            if getattr(entry, field, None):
                setattr(entry, field, None)
                removed = True
        return removed

    def _clear_field(self, call_str: str, field: str) -> bool:
        """ field off on the base call and every SSID entry; saved at once; True if one had it """
        base = self._base_call(call_str)
        entry = self._user_db.get_entry(base, add_new=False)
        removed = bool(entry and getattr(entry, field, None))
        if removed:
            setattr(entry, field, None)
        removed = self._clear_ssid_field(base, field) or removed
        if removed:
            _save_change(self._user_db, revoke=True)
        return removed

    def _clear_flag(self, call_str: str, field: str, keep_base: bool = False):
        """ field to None (False too) on every SSID entry and, unless keep_base, on the base call; without a save
        of its own (the caller saves) """
        base = self._base_call(call_str)
        entries = self._ssid_entries(base)
        if not keep_base:
            entries.append(self._user_db.get_entry(base, add_new=False))
        for entry in entries:
            if entry is not None and getattr(entry, field, None) is not None:
                setattr(entry, field, None)

    def _clear_ssid_passwords(self, base: str) -> bool:
        """ the SYS password off on every entry <base>-<ssid> (old name) """
        return self._clear_ssid_field(base, 'auth_password')

    # == Telnet port access (passwords only as hash, see ax25/ax25_ports/telnet/telnet_auth.py)
    def get_telnet_state(self, call_str: str) -> dict:
        from ax25.ax25_ports.telnet.telnet_auth import access_state
        return access_state(self._user_db.get_entry(call_str.split('-')[0], add_new=False))

    def set_telnet_access(self, call_str: str, mode: str, password: str = None) -> str:
        """ Sysop: access mode (off/password/call), optional new password. '' = ok, else error key. """
        from ax25.ax25_ports.telnet.telnet_auth import set_access, apply_password, access_state
        from fnc.str_fnc import conv_time_DE_str
        entry = self._user_db.get_entry(call_str.split('-')[0], add_new=True)
        if not entry:
            return 'tn_err_call'
        old = access_state(entry)
        if password:
            error = apply_password(entry, password, conv_time_DE_str(), call=call_str)
            if error:
                return error
        set_access(entry, mode)
        # narrowed (off < password < call) or a password replaced: at once (SECURITY>USERDB-21)
        new_mode = access_state(entry)['mode']
        revoke = _TN_MODE_RANK.get(new_mode, 0) < _TN_MODE_RANK.get(old['mode'], 0) or (bool(password)
                                                                                         and old['pw_set'])
        _save_change(self._user_db, revoke=revoke)
        logger.info(f"PoPT Rights: Telnet access for {call_str}: {mode}{' (new password)' if password else ''}")
        return ''

    def clear_telnet_password(self, call_str: str):
        from ax25.ax25_ports.telnet.telnet_auth import clear_password
        entry = self._user_db.get_entry(call_str.split('-')[0], add_new=False)
        if entry:
            clear_password(entry)
            _save_change(self._user_db, revoke=True)
            logger.info(f"PoPT Rights: Telnet password of {call_str} removed")

    def get_sys_password(self, call_str: str):
        """ Client PW """
        """Holt das gespeicherte Passwort aus User-DB (gekapselt)"""
        return self._get_user_prop(call_str, 'sys_pw', None)

    # == PRP-Optionen
    def get_prp_handshake_always(self, call_str: str):
        """User-Override vor globaler PRP-Option."""
        user_value = self._get_user_prop(call_str, 'prp_handshake_always', None)
        if user_value is not None:
            return bool(user_value)
        return bool(_cfg().prp_cfg.get('handshake_always', False))

    def get_prp_cli_esc_always(self, call_str: str):
        """User-Override vor globaler PRP-Option."""
        user_value = self._get_user_prop(call_str, 'prp_cli_esc_always', None)
        if user_value is not None:
            return bool(user_value)
        return bool(_cfg().prp_cfg.get('cli_esc_always', True))

    def get_prp_auto_login(self, call_str: str):
        """PRP-Auto-Login ist ausschließlich User-spezifisch."""
        return bool(self._get_user_prop(call_str, 'prp_auto_login', False))

    def get_prp_handshake_timeout(self):
        """Handshake-Timeout in Sekunden (global, 60-3600)."""
        try:
            timeout = int(_cfg().prp_cfg.get('handshake_timeout', 90))
        except (TypeError, ValueError):
            timeout = 90
        return max(60, min(timeout, 3600))

    # ===================================================================
    # Interne Helfer (gekapselt)
    # ===================================================================
    def _level_rights(self, level: str) -> dict:
        """ U17: rights of a level. A missing level falls back to 'minimal' (N54: the old 'guest' - the new
        'guest' has CONNECT and more, a missing level must not gain that), then 'guest'; if both are missing,
        to no rights at all - never a KeyError for every station. """
        levels = self._predefined_levels if isinstance(self._predefined_levels, dict) else {}
        rights = levels.get(level)
        if isinstance(rights, dict):
            return rights
        for name in ('minimal', 'guest'):
            if isinstance(levels.get(name), dict):
                return levels[name]
        warned = getattr(self, '_missing_level_warned', None)
        if warned is None:
            warned = self._missing_level_warned = set()
        if level not in warned:
            warned.add(level)
            logger.warning(f"PoPT Rights: rights level '{level}' and levels 'minimal'/'guest' are missing - no rights")
        return {}

    def _custom_base_rights(self) -> dict:
        """ What custom rights per call are merged with. Before N54 that was the 'guest' fallback of the
        level name 'custom' (= quit/help); the new 'guest' has the read-only commands, so custom rights take
        the level 'minimal' (the old guest) - a station with custom rights gains nothing. """
        levels = self._predefined_levels if isinstance(self._predefined_levels, dict) else {}
        for name in ('custom', 'minimal'):
            if isinstance(levels.get(name), dict):
                return levels[name]
        from cli.cli_const import CLI_DEF_CMD_BASIC
        return {'no_login': list(CLI_DEF_CMD_BASIC), 'with_login': []}

    @staticmethod
    def _base_call(call_str: str) -> str:
        return _base_call_of(call_str)

    def _rights_entries(self, call_str: str):
        """ U8 / F6: (entry of the base call, entry found for the call itself). Either may be None;
        without an own SSID entry both are the same object. """
        base = self._user_db.get_entry(self._base_call(call_str), add_new=False)
        entry = self._user_db.get_entry(call_str, add_new=False)
        return base or None, entry or None

    def _get_user_level(self, call_str: str):
        """Holt Level oder custom Dict aus User-DB (gekapselt).
        U8 / F6, R17 M2 variant (a): an entry with rights set by the sysop keeps them (an SSID may be
        restricted below or raised above the base call). An SSID entry without own rights gets the base
        call's - before it got the default level even when the sysop had restricted the base call."""
        base, entry = self._rights_entries(call_str)
        for src in (entry, base):
            rights = _explicit_rights(src)
            if isinstance(rights, dict):
                # L22: a copy - a check must not change the stored custom rights (the routing commands are
                # merged in for the check; the rights tab stores them with the marker when the sysop saves)
                rights = copy.deepcopy(rights)
                merge_routing_cmds(rights)
                if src is base and self._base_call(call_str) != str(call_str or '').upper().strip():
                    # SECURITY>KOORDINATION-540 K1: explicit rights (gpio_*) count for exactly this call - an
                    # SSID never takes them from the base call's entry
                    rights = _without_explicit(rights, self._core_registry())
                return 'custom', rights  # Benutzerdefiniert
            if rights:
                return rights, None  # Vordefiniertes Level
        return self._global_rights.get('default_level', 'basic'), None

    def _get_user_prop(self, call_str: str, prop: str, default: any):
        """Gekapselter Zugriff auf User-DB-Props → später austauschbar"""
        entry = self._user_db.get_entry(call_str, add_new=False)
        return getattr(entry, prop, default) if entry else default

    @staticmethod
    def _get_base_cli_commands(cli_type: str):
        """Base-Commands pro CLI-Typ (aus deinen Beispielen)"""
        defaults = {
            CLI_TYP_NODE:      _late('CLI_DEF_CMD_NODE'),
            CLI_TYP_SYSOP:     _late('CLI_DEF_CMD_SYSOP'),
            CLI_TYP_BOX:       _late('CLI_DEF_CMD_BOX'),
            CLI_TYP_MCAST:     _late('CLI_DEF_CMD_MCAST'),
            CLI_TYP_CONVERSE:  _late('CLI_DEF_CMD_CONV'),
        }
        return defaults.get(cli_type, _late('CLI_DEF_CMD_BASIC'))

    def _send_denied_response(self, message: str):
        """Sendet eine NACK-Response oder Error-MSG via PRP (z. B. bei State-Update)"""
        if not self._prp_root:
            return
        # Rekursionsschutz VOR dem Log, um doppelte WARN-Einträge zu vermeiden
        if getattr(self, '_denied_recursion_guard', False):
            return
        self._denied_recursion_guard = True
        try:
            logger.warning(f"PoPT Rights: Access denied - {message}")
            # NACK senden bei State-Update
            if self._prp_root.prp_state_manager.pending_states.get(PRP_OPT_STATE_UPDATE):
                self._prp_root.prp_tx(PRP_OPT_STATE_UPDATE, tx_flag=False, data=PRP_NACK, prio=True)
            # Error-Text nur via CLI-ESC senden, wenn CLI-ESC aktiv ist
            if self._prp_root.prp_state_manager.own.get('cli_esc', False):
                error_payload = f" # Access denied: {message}\r\n".encode('utf-8')
                self._prp_root.prp_cli_esc.send_cli_data(error_payload)
        except Exception as ex:
            # Best effort: the access stays denied either way, only the notice to the peer is lost.
            log_throttled(logger, logging.WARNING, ('rights_denied_notice', type(ex).__name__),
                          f"PoPT Rights: denied notice not sent ({type(ex).__name__}: {ex})")
        finally:
            self._denied_recursion_guard = False




# ---------------------------------------------------------------------- PRIO 175: own telnet password
# SKIZZE_P175_TELPW.md, SECURITY>USERDB-50. (a) TELPW at the box, Telnet with TLS only, old password known;
# (b) "password forgotten" on the BBS web page, confirmed by WEBCODE on the air after the BBS login (web/register.py
# target 'telnet'). Never a value in log, audit or PN.
TELPW_NOT_PRIVILEGED = 'telnet_reset_sysop'     # MUSS 2: no web reset for sysop / admin calls - the sysop does it


def telnet_password_error(call_str: str, password: str) -> str:
    """ '' if password may become the telnet password of call_str, else the error key (rules of the telnet
        dialog: telnet_auth.check_password_rules) """
    from ax25.ax25_ports.telnet.telnet_auth import check_password_rules
    return check_password_rules(password, _base_call_of(call_str))


def hash_telnet_password(password: str) -> str:
    """ the stored form of a telnet password (the format the telnet login checks) """
    from ax25.ax25_ports.telnet.telnet_auth import hash_password
    return hash_password(password)


def _privileged_entry(entry) -> bool:
    """ MUSS 2: a call with sysop or admin means - GUI role, SYS / PRP login secret, a CLI level that opens 'all'
        after the login (extended, admin, a custom level with 'all') """
    if entry is None:
        return False
    if str(getattr(entry, 'gui_role', '') or '') or getattr(entry, 'gui_pw_hash', None):
        return True
    for name in ('sys_pw', 'auth_password', 'prp_pw_sha256'):
        if getattr(entry, name, None):
            return True
    rights = getattr(entry, 'rights', None)
    if isinstance(rights, str) and rights in ('extended', 'admin'):
        return True
    if isinstance(rights, dict) and any('all' in (rights.get(k) or ()) for k in ('no_login', 'with_login')):
        return True
    return False


def _own_station_bases(own_calls=None) -> frozenset:
    """ SOLL B (SECURITY>USERDB-52): the base calls of this station (UserDB.sync.hub._own_calls, rule 0); raises when
        they cannot be read - the caller refuses then (fail closed) """
    if own_calls is None:
        from UserDB.sync.hub import _own_calls
        own_calls = _own_calls()
    return frozenset(_base_call_of(c) for c in own_calls if c)


def telnet_reset_allowed(call_str: str, user_db=None, own_calls=None) -> str:
    """ (b) '' if a web reset may set the telnet password of call_str, else the error key: no entry, blocked,
        telnet access off, a sysop / admin call (MUSS 2). The BBS login of the confirming session (MUSS 1) is checked
        by register.py / the box, not here. """
    from ax25.ax25_ports.telnet.telnet_auth import access_state
    if user_db is None:
        user_db = _default_db()
    base = _base_call_of(call_str)
    entry = user_db.get_entry(base, add_new=False) if base else None
    if not entry:
        return 'tn_err_call'
    if is_blocked(base, user_db=user_db):
        return 'tn_err_call'                    # the same text as no entry (SOLL 1)
    if access_state(entry).get('mode') == 'off':          # '' (never set) is off as well: no access, no reset
        return 'telnet_reset_off'
    if _privileged_entry(entry):
        return TELPW_NOT_PRIVILEGED
    try:
        own = _own_station_bases(own_calls)
        if not own or base in own:          # SOLL B: an own call (any SSID); none known counts as unknown (KANN 53)
            return TELPW_NOT_PRIVILEGED
    except Exception:       # noqa: BLE001 - own calls unknown: fail closed
        return TELPW_NOT_PRIVILEGED
    return ''


def _telnet_pw_done(user_db, base: str, action: str, way: str, ip: str, event: str, notify):
    from fnc.str_fnc import conv_time_DE_str
    _save_change(user_db, revoke=True)
    logger.info(f"PoPT Rights: Telnet password of {base} {action} ({way}); open telnet sessions of this call keep "
                f"running")             # KOORDINATION>USERDB-112 F3: a hint, no ending (no session list yet)
    try:
        from core.security import get_security
        get_security().audit('telnet', action, call=base, ip=str(ip or ''), via=str(way or ''))
    except Exception as ex:     # an audit error never stops the change
        log_throttled(logger, logging.WARNING, ('telpw_audit', type(ex).__name__),
                      f"PoPT Rights: audit of the telnet password failed ({type(ex).__name__})")
    if callable(notify):
        try:
            notify(base, event, dict(time=conv_time_DE_str(), ip=str(ip or ''), via=str(way or '')))
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('telpw_notify', type(ex).__name__),
                          f"PoPT Rights: PN on the telnet password failed ({type(ex).__name__})")


def set_own_telnet_password(call_str: str, old: str, new: str, way: str, ip: str = '', user_db=None,
                            notify=None) -> str:
    """ (a) TELPW: the station sets its own telnet password, the old one known. way must be 'telnet_tls' (the box
        checks it too). '' = set, else the error key; a wrong old password and an unknown / blocked call give the
        same key (SOLL 1). notify(call, event, info): the PN hook (bbs.web_notify). """
    from ax25.ax25_ports.telnet.telnet_auth import verify_password
    from fnc.str_fnc import conv_time_DE_str
    if way != 'telnet_tls':
        return 'box_telpw_not_here'
    if user_db is None:
        user_db = _default_db()
    base = _base_call_of(call_str)
    entry = user_db.get_entry(base, add_new=False) if base else None
    stored = getattr(entry, 'telnet_pw_hash', None) if entry else None
    ok = verify_password(str(old or ''), stored)            # constant time, also without a hash (same work)
    if not entry or not stored:
        return 'box_telpw_none' if entry and not is_blocked(base, user_db=user_db) else 'box_telpw_wrong'
    if not ok or is_blocked(base, user_db=user_db):
        return 'box_telpw_wrong'
    error = telnet_password_error(base, new)
    if error:
        return error
    entry.telnet_pw_hash = hash_telnet_password(new)
    entry.telnet_pw_set = conv_time_DE_str()
    _telnet_pw_done(user_db, base, 'telnet_pw_self', way, ip, 'telnet_pw_changed', notify)
    return ''


def set_telnet_hash_confirmed(call_str: str, pw_hash: str, *, bbs_login_proven, ip: str = '', via: str = '',
                              user_db=None, notify=None, own_calls=None) -> str:
    """ (b) a web reset confirmed by WEBCODE after the BBS login: the hash register.py made from the password (never
        the clear text). bbs_login_proven (keyword, no default): the confirming radio session is logged in with the
        BBS password - else refused (MUSS 1, SOLL A). Checks telnet_reset_allowed again. '' = set, else the error key. The mode stays (a 'call'
        access keeps 'call', KOORDINATION>USERDB-112 F1). """
    from ax25.ax25_ports.telnet.telnet_auth import parse_hash
    from fnc.str_fnc import conv_time_DE_str
    if bbs_login_proven is not True:                       # SOLL A: MUSS 1 also here - no second caller forgets it
        return 'telnet_reset_login'
    if user_db is None:
        user_db = _default_db()
    error = telnet_reset_allowed(call_str, user_db=user_db, own_calls=own_calls)
    if error:
        return error
    if parse_hash(pw_hash) is None:
        return 'telnet_reset_invalid'
    base = _base_call_of(call_str)
    entry = user_db.get_entry(base, add_new=False)
    entry.telnet_pw_hash = str(pw_hash)
    entry.telnet_pw_set = conv_time_DE_str()
    _telnet_pw_done(user_db, base, 'telnet_pw_reset', via or 'webcode', ip, 'telnet_pw_reset', notify)
    return ''
