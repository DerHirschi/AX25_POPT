"""
Today's rights (right_level_tab, glb_rights, rights of the user DB entries) in the model - for the comparison
test (R1) and later the facade (R4). Pure: entries are any objects with .rights/.blocked.

Not here (facade, R4): merge_routing_cmds for custom rights, the PRP login state, remote_access_allowed
from POPT_CFG.
"""
from core.rights.policy import UserRights, RoleDef, Policy, ADMIN_ROLE_ONLY
from core.rights.registry import FUNCTION_RIGHTS, cli_right, default_registry
from core.rights.roles import role_rank

# levels of today -> roles (decision E: 'minimal' = restricted). Every other level name is an own level of
# the sysop and becomes rights without a role.
LEVEL_ROLE = {'minimal': 'restricted', 'guest': 'guest', 'basic': 'user', 'extended': 'operator', 'admin': 'admin'}
ALL = 'all'


def right_of(item: str) -> str:
    """ A legacy item (CLI command or function name) -> right name. """
    return FUNCTION_RIGHTS.get(item) or cli_right(item)


def _items(value) -> list:
    return [str(v) for v in value] if isinstance(value, (list, tuple)) else []


def _rights(items) -> frozenset:
    return frozenset(right_of(i) for i in items if i != ALL)


def _level(levels: dict, name: str) -> dict:
    """ rights_manager._level_rights: a missing level falls back to 'minimal', then 'guest'. """
    for key in (name, 'minimal', 'guest'):
        rights = levels.get(key) if isinstance(levels, dict) else None
        if isinstance(rights, dict):
            return rights
    return {}


def _basic_no_login(levels: dict) -> list:
    """ N54 granted(): without login 'all' stands for the no_login list of 'basic' (NO_LOGIN_ALL_FALLBACK). """
    basic = levels.get('basic') if isinstance(levels, dict) else None
    return [i for i in _items(basic.get('no_login')) if i != ALL] if isinstance(basic, dict) else []


def _everything(registry, prp_admin: bool) -> frozenset:
    """ What 'all' gives after the login: every registered right (explicit_only never); PRP admin only for the
    level 'admin' and custom rights (N54, rights_manager._prp_admin_allowed). """
    names = frozenset(r.name for r in registry.rights() if not r.explicit_only)
    return names if prp_admin else names - ADMIN_ROLE_ONLY


def _lists(no_login: list, with_login: list, levels: dict, everything: frozenset):
    """ (rights without login, rights with login) of legacy lists exactly like N54 granted():
    without login 'all' = the 'basic' no_login list, with login no_login + with_login and 'all' = everything. """
    without = _rights(no_login)
    if ALL in no_login:
        without |= _rights(_basic_no_login(levels))
    with_ = _rights(no_login + with_login) | without
    if ALL in no_login or ALL in with_login:
        with_ |= everything
    return without, with_


def role_tab_from_levels(levels: dict, registry=None) -> dict:
    """ Role table from right_level_tab: exactly today's lists of each level (N60: rights stay as they are);
    the role 'admin' alone has PRP admin. A missing level falls back like rights_manager._level_rights. """
    registry = registry or default_registry()
    tab = {}
    for level, role in LEVEL_ROLE.items():
        rights = _level(levels, level)
        without, with_ = _lists(_items(rights.get('no_login')), _items(rights.get('with_login')), levels,
                                _everything(registry, role == 'admin'))
        if role != 'admin':     # N54: prp_admin in another level does not count (rights_manager._prp_admin_allowed)
            without, with_ = without - ADMIN_ROLE_ONLY, with_ - ADMIN_ROLE_ONLY
        tab[role] = RoleDef(without, with_ - without)
    tab['viewer'] = tab['user']         # no level today between basic and extended
    return tab


def _custom(rights: dict, levels: dict, registry, base: dict = None, prp_admin: bool = True) -> UserRights:
    """ Exactly the lists (plus the base lists of custom rights): no role, grants (N60: like today). """
    base = base or {}
    base_no = [i for i in _items(base.get('no_login')) if i != 'prp_admin']
    base_with = [i for i in _items(base.get('with_login')) if i != 'prp_admin']
    without, with_ = _lists(_items(rights.get('no_login')) + base_no, _items(rights.get('with_login')) + base_with,
                            levels, _everything(registry, prp_admin))
    if not prp_admin:
        without, with_ = without - ADMIN_ROLE_ONLY, with_ - ADMIN_ROLE_ONLY
    return UserRights('', grant=without, login_grant=with_ - without)


def custom_base(levels: dict) -> dict:
    """ rights_manager._custom_base_rights: what custom rights per call are merged with - the level 'custom',
    else 'minimal', else quit/help. """
    for name in ('custom', 'minimal'):
        rights = levels.get(name) if isinstance(levels, dict) else None
        if isinstance(rights, dict):
            return rights
    from cli.cli_const import CLI_DEF_CMD_BASIC
    return {'no_login': list(CLI_DEF_CMD_BASIC), 'with_login': []}


def user_rights_from_legacy(rights, levels: dict, registry=None, merge_base: bool = True) -> UserRights:
    """ rights: level name or custom dict of an entry (already resolved: own, base call, default level).
    Custom dict: its lists plus custom_base() (get_allowed_cli_commands; is_cli_right: merge_base=False) ->
    no role + grants, PRP admin if named or 'all'. Level of today: its role. Own level of the sysop (or a
    missing one): exactly its lists, without PRP admin. """
    registry = registry or default_registry()
    if isinstance(rights, dict):
        return _custom(rights, levels, registry, custom_base(levels) if merge_base else None)
    name = str(rights or '')
    if name in LEVEL_ROLE and isinstance(levels, dict) and isinstance(levels.get(name), dict):
        return UserRights(LEVEL_ROLE[name])
    # own level of the sysop, or a missing level: 'minimal', then 'guest' (rights_manager._level_rights)
    return _custom(_level(levels, name), levels, registry, prp_admin=False)


def _explicit(entry):
    rights = getattr(entry, 'rights', None) if entry is not None else None
    return rights if isinstance(rights, (str, dict)) and rights else None


def legacy_lookup(entries: dict, levels: dict, glb_rights: dict, ssid_may_raise: bool = True, registry=None):
    """ lookup(identity) -> UserRights over today's data. entries: {call: entry}.
    SSID: own rights, else the base call's (R17 M2 a). ssid_may_raise=False (F4, decision B: switch, used
    from R5 on): an SSID entry never gets a higher role than its base call. """
    glb_rights = glb_rights or {}
    block_list = {str(c).upper() for c in (glb_rights.get('block_list') or [])}
    default_level = glb_rights.get('default_level', 'basic')
    registry = registry or default_registry()

    def resolve(call):
        return user_rights_from_legacy(_explicit(entries.get(call)) or default_level, levels, registry)

    def lookup(identity):
        call, base = identity.call, identity.base_call
        blocked = (not glb_rights.get('remote_access_allowed', True) and identity.trust != 'local') \
            or call in block_list or base in block_list \
            or any(bool(getattr(entries.get(key), 'blocked', False)) for key in (base, call))
        own = _explicit(entries.get(call))
        base_rights = _explicit(entries.get(base))
        if own is not None:
            user = user_rights_from_legacy(own, levels, registry)
            if not ssid_may_raise and call != base:
                upper = resolve(base)
                if role_rank(user.role) > role_rank(upper.role):
                    user = upper
        elif base_rights is not None:
            user = user_rights_from_legacy(base_rights, levels, registry)
        else:
            user = user_rights_from_legacy(default_level, levels, registry)
        return user._replace(blocked=blocked)

    return lookup


def policy_from_legacy(levels: dict, glb_rights: dict, entries: dict, registry=None, caps=None, audit=None,
                       ssid_may_raise: bool = True) -> Policy:
    registry = registry or default_registry()
    return Policy(registry, caps=caps, lookup=legacy_lookup(entries, levels, glb_rights, ssid_may_raise, registry),
                  role_tab=role_tab_from_levels(levels, registry), audit=audit)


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
    'bbs_hold_release', 'bbs_hold_discard', 'sched_admin', 'prp_admin', 'beacon_sysop',
})
NO_LOGIN_READ_RIGHTS = frozenset({
    'bbs_hold_view', 'sched_view', 'gui_rem_mon', 'cli_rem_mon', 'cli_esc', 'prp_log_dl',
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


def all_report(levels: dict, glb_rights: dict, entries: dict) -> dict:
    """ R5' report: which calls get rights through 'all' - {'no_login': [(call, level)], 'with_login': [...],
    'default': (level, number of entries without own rights)}. Blocked entries are left out; custom rights per
    call are named 'custom'. """
    glb_rights = glb_rights or {}
    default_level = glb_rights.get('default_level', 'basic')
    report = {'no_login': [], 'with_login': [], 'default': (default_level, 0)}
    following = 0
    for call in sorted(entries or {}):
        entry = entries[call]
        if getattr(entry, 'blocked', False):
            continue
        rights = _explicit(entry)
        if rights is None:
            following += 1
            continue
        if isinstance(rights, dict):
            name, lists = 'custom', rights
        else:
            name, lists = str(rights), _level(levels, str(rights))
        if ALL in _items(lists.get('no_login')):
            report['no_login'].append((call, name))
        elif ALL in _items(lists.get('with_login')):
            report['with_login'].append((call, name))
    report['default'] = (default_level, following)
    return report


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
