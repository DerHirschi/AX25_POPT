"""
Today's rights (right_level_tab, glb_rights, rights of the user DB entries) in the model - for the comparison
test (R1) and later the facade (R4). Pure: entries are any objects with .rights/.blocked.

Not here (facade, R4): merge_routing_cmds for custom rights, the PRP login state, remote_access_allowed
from POPT_CFG.
"""
from core.rights.policy import UserRights, RoleDef, Policy, everything_after_login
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


def role_tab_from_levels(levels: dict, registry=None) -> dict:
    """ Role table from right_level_tab. 'all' = every registered right; below the role admin without
    PRP admin (N54: only the level 'admin'). Without login the cap limits 'all' to 'user' (N54 granted()). """
    registry = registry or default_registry()
    tab = {}
    for level, role in LEVEL_ROLE.items():
        everything = everything_after_login(registry)
        if role == 'admin':
            everything = frozenset(r.name for r in registry.rights() if not r.explicit_only)
        rights = _level(levels, level)
        no_login, with_login = _items(rights.get('no_login')), _items(rights.get('with_login'))
        tab[role] = RoleDef(everything if ALL in no_login else _rights(no_login),
                            everything if ALL in with_login else _rights(with_login))
    tab['viewer'] = tab['user']         # no level today between basic and extended
    return tab


def _custom(rights: dict, role: str) -> UserRights:
    no_login, with_login = _items(rights.get('no_login')), _items(rights.get('with_login'))
    return UserRights('admin' if ALL in no_login else role, grant=_rights(no_login), login_grant=_rights(with_login),
                      login_role='admin' if ALL in with_login else '')


def user_rights_from_legacy(rights, levels: dict) -> UserRights:
    """ rights: level name or custom dict of an entry (already resolved: own, base call, default level).
    Custom dict: on top of 'minimal' (rights_manager._custom_base_rights) -> role restricted + grants.
    Own level of the sysop: exactly its lists -> no role ('') + grants. """
    if isinstance(rights, dict):
        return _custom(rights, 'restricted')
    name = str(rights or '')
    if name in LEVEL_ROLE:
        return UserRights(LEVEL_ROLE[name])
    if isinstance(levels, dict) and isinstance(levels.get(name), dict):
        return _custom(levels[name], '')
    return UserRights('restricted')     # missing level: 'minimal' (rights_manager._level_rights)


def _explicit(entry):
    rights = getattr(entry, 'rights', None) if entry is not None else None
    return rights if isinstance(rights, (str, dict)) and rights else None


def legacy_lookup(entries: dict, levels: dict, glb_rights: dict, ssid_may_raise: bool = True):
    """ lookup(identity) -> UserRights over today's data. entries: {call: entry}.
    SSID: own rights, else the base call's (R17 M2 a). ssid_may_raise=False (F4, decision B: switch, used
    from R5 on): an SSID entry never gets a higher role than its base call. """
    glb_rights = glb_rights or {}
    block_list = {str(c).upper() for c in (glb_rights.get('block_list') or [])}
    default_level = glb_rights.get('default_level', 'basic')

    def resolve(call):
        return user_rights_from_legacy(_explicit(entries.get(call)) or default_level, levels)

    def lookup(identity):
        call, base = identity.call, identity.base_call
        blocked = (not glb_rights.get('remote_access_allowed', True) and identity.trust != 'local') \
            or call in block_list or base in block_list \
            or any(bool(getattr(entries.get(key), 'blocked', False)) for key in (base, call))
        own = _explicit(entries.get(call))
        base_rights = _explicit(entries.get(base))
        if own is not None:
            user = user_rights_from_legacy(own, levels)
            if not ssid_may_raise and call != base:
                upper = resolve(base)
                if role_rank(user.role) > role_rank(upper.role):
                    user = upper
        elif base_rights is not None:
            user = user_rights_from_legacy(base_rights, levels)
        else:
            user = user_rights_from_legacy(default_level, levels)
        return user._replace(blocked=blocked)

    return lookup


def policy_from_legacy(levels: dict, glb_rights: dict, entries: dict, registry=None, caps=None, audit=None,
                       ssid_may_raise: bool = True) -> Policy:
    registry = registry or default_registry()
    return Policy(registry, caps=caps, lookup=legacy_lookup(entries, levels, glb_rights, ssid_may_raise),
                  role_tab=role_tab_from_levels(levels, registry), audit=audit)
