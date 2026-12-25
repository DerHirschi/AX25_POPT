"""
Notes of the rights editors and the F-RM1 sets, pure (split from core/rights/legacy.py, KOORDINATION>USERDB-72
R58, no change of logic): the User-DB window and the level editor import them without the core (the package
core.rights loads the registry). core.rights.legacy imports every name back. No import, no state
(tests/test_import_allowed_pure.py).

    no_login_warn_rights(items)     the writing/triggering function rights among the items of a no_login list
    level_notes(levels, name, default_level)            note keys of a level (R5', display only)
    entry_notes(rights, levels, default_level, inherited, base_call, blocked) -> [(key, format args)]
"""

ALL = 'all'


def _items(value) -> list:
    return [str(v) for v in value] if isinstance(value, (list, tuple)) else []


# ---------------------------------------------------------------- R5': notes for the rights level editor (display)
# What today's rules do with a level that the lists alone do not show (N60: nothing of it changes). Keys of
# cfg/string_tab_rights.py; the order is the order of the display.
NOTE_DEFAULT = 'rights_note_default'                    # level of unknown stations (glb_rights.default_level)
NOTE_MINIMAL = 'rights_note_minimal'                    # base of custom rights per call, fallback of a lost level
NOTE_TELNET_GUEST = 'rights_note_telnet_guest'          # fixed for the anonymous telnet guest
NOTE_ALL_NO_LOGIN = 'rights_note_all_no_login'          # 'all' without login = the no_login list of 'basic' (N54)
NOTE_ALL_WITH_LOGIN = 'rights_note_all_with_login'      # 'all' after the login = everything
NOTE_NO_PRP_ADMIN = 'rights_note_no_prp_admin'          # PRP admin only in the level 'admin' (N54)
NOTE_NO_LOGIN_WRITE = 'rights_note_no_login_write'      # F-RM1: a writing function right without login

# F-RM1 (decision DEV-Koordination 22.12., like TNN): a function right in a no_login list counts on every way,
# also where the call is only claimed (radio, AXIP, L4). The behaviour stays; the editors warn and ask once
# when one of these writing or triggering rights is put into a no_login list. Every function right of the
# editors is in exactly one of the two sets (tests/test_rights_frm1_warn.py): a new right must be classified.
NO_LOGIN_WARN_RIGHTS = frozenset({
    'routing_sysop', 'security_sysop', 'mesh_console', 'file_sysop', 'station_text',
    'bbs_hold_release', 'bbs_hold_discard', 'sched_admin', 'prp_admin', 'beacon_sysop', 'userdb_sync',
})
NO_LOGIN_READ_RIGHTS = frozenset({
    'bbs_hold_view', 'sched_view', 'gui_rem_mon', 'cli_rem_mon', 'cli_esc', 'prp_log_dl', 'udb_get',
})


def no_login_warn_rights(items) -> list:
    """ The writing/triggering function rights among the items of a no_login list (sorted). 'all' gives no
    function right without login (N54) and is not one of them. """
    if isinstance(items, (set, frozenset)):
        items = list(items)
    return sorted(NO_LOGIN_WARN_RIGHTS.intersection(_items(items)))


def level_notes(levels: dict, name: str, default_level: str = 'basic') -> list:
    """ Note keys for the level `name` (R5', display only). """
    rights = levels.get(name) if isinstance(levels, dict) else None
    rights = rights if isinstance(rights, dict) else {}
    no_login, with_login = _items(rights.get('no_login')), _items(rights.get('with_login'))
    notes = []
    if name == default_level:
        notes.append(NOTE_DEFAULT)
    if name == 'minimal':
        notes.append(NOTE_MINIMAL)
    if name == 'telnet_guest':
        notes.append(NOTE_TELNET_GUEST)
    if ALL in no_login:
        notes.append(NOTE_ALL_NO_LOGIN)
    if ALL in no_login or ALL in with_login:
        notes.append(NOTE_ALL_WITH_LOGIN)
    if name != 'admin' and (ALL in no_login or ALL in with_login or 'prp_admin' in no_login + with_login):
        notes.append(NOTE_NO_PRP_ADMIN)
    if no_login_warn_rights(no_login):
        notes.append(NOTE_NO_LOGIN_WRITE)
    return notes


NOTE_BLOCKED = 'rights_note_blocked'                    # entry blocked: no remote access at all
NOTE_FROM_BASE = 'rights_note_from_base'                # no own rights: those of the base call ({})
NOTE_FROM_DEFAULT = 'rights_note_from_default'          # no own rights: the default level ({})
NOTE_CUSTOM_BASE = 'rights_note_custom_base'            # custom rights: plus the base level (minimal)


def entry_notes(rights, levels: dict, default_level: str = 'basic', inherited: str = '', base_call: str = '',
                blocked: bool = False) -> list:
    """ R5' notes for one User-DB entry (display only) -> [(key, format args)].
    rights: what the tab shows (level name or custom dict); inherited: '' (own rights), 'base' or 'default'. """
    notes = []
    if blocked:
        notes.append((NOTE_BLOCKED, ()))
    if inherited == 'base':
        notes.append((NOTE_FROM_BASE, (base_call,)))
    elif inherited == 'default':
        notes.append((NOTE_FROM_DEFAULT, (str(rights),)))
    if isinstance(rights, dict):
        notes.append((NOTE_CUSTOM_BASE, ()))
        if ALL in _items(rights.get('no_login')):
            notes.append((NOTE_ALL_NO_LOGIN, ()))
        if ALL in _items(rights.get('no_login')) + _items(rights.get('with_login')):
            notes.append((NOTE_ALL_WITH_LOGIN, ()))
        if no_login_warn_rights(rights.get('no_login')):
            notes.append((NOTE_NO_LOGIN_WRITE, ()))
    elif rights:
        notes += [(key, ()) for key in level_notes(levels, str(rights), default_level) if key != NOTE_DEFAULT]
    return notes
