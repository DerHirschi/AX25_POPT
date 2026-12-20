"""
The one decision (PLAN_RECHTE 2.5): may this identity use this right?

Pure over data: registry, caps, role table and a lookup for the call's rights. Order of check() - the first
rule that applies decides:
  1 blocked  2 local_only  3 deny of the call  4 tag blocked by the cap  5 explicit_only without grant
  6 right above the cap (also with a grant: a grant never lifts a cap)  7 role table or grant
needs_login rights come through the login_rights of the role table (or a login_grant); a grant of the sysop
counts without login - the cap (6) still limits it.
"""
from typing import NamedTuple

from cfg.logger_config import logger
from core.rights.caps import cap_for
from core.rights.registry import RightsRegistry, CLI_PREFIX, cli_right
from core.rights.roles import ROLES, role_rank, role_min


class UserRights(NamedTuple):
    """ The rights of one call, built by the facade from the user DB (SSID inheritance there). """
    role: str
    grant: frozenset = frozenset()          # rights in addition
    deny: frozenset = frozenset()           # rights blocked
    login_grant: frozenset = frozenset()    # rights in addition only with a login that counts
    login_role: str = ''                    # role with a login that counts ('' = the role table's)
    blocked: bool = False                   # blocked_reason() of the facade (base call, block list)


class RoleDef(NamedTuple):
    rights: frozenset = frozenset()
    login_rights: frozenset = frozenset()
    login_role: str = ''                    # with a login that counts the role becomes this one


class Decision(NamedTuple):
    ok: bool
    reason: str      # ok | blocked | local_only | deny | cap_tag | explicit_only | cap_role | role
    role: str        # effective role


# N54: PRP admin only for the role 'admin' itself - not for a role that gets 'everything' after the login
ADMIN_ROLE_ONLY = frozenset(('prp.admin',))


def everything_after_login(registry: RightsRegistry) -> frozenset:
    """ What 'all' in with_login gives a role below admin today: every right except explicit_only and
    ADMIN_ROLE_ONLY (the role stays as it is; the cap still limits). """
    return frozenset(r.name for r in registry.rights() if not r.explicit_only and r.name not in ADMIN_ROLE_ONLY)


def default_role_tab(registry: RightsRegistry) -> dict:
    """ Role table ex works from the minimum roles: each role has every right up to its rank.
    operator gets everything but ADMIN_ROLE_ONLY with a login (extended with_login 'all' today, F3/N54). """
    tab = {}
    for role in ROLES:
        rights, login_rights = set(), set()
        for right in registry.rights():
            if right.explicit_only or role_rank(right.min_role) > role_rank(role):
                continue
            (login_rights if right.needs_login else rights).add(right.name)
        if role == 'operator':
            login_rights = set(everything_after_login(registry)) - rights
        tab[role] = RoleDef(frozenset(rights), frozenset(login_rights))
    return tab


_EMPTY_ROLE = RoleDef()


class _Ctx(NamedTuple):
    user: UserRights
    cap: object
    logged_in: bool
    role: str
    trust: str


class Policy:
    def __init__(self, registry: RightsRegistry, caps=None, lookup=None, role_tab=None, default_role='guest',
                 audit=None):
        """ lookup(identity) -> UserRights | None (None = unknown call: default_role)
            audit(identity, right, decision) on every refusal of has_right() (facade: security audit) """
        self.registry = registry
        self.caps = caps
        self.role_tab = default_role_tab(registry) if role_tab is None else role_tab
        self._lookup = lookup
        self.default_role = default_role
        self._audit = audit

    # -- context of one identity ----------------------------------------------------------------------
    def _context(self, identity) -> _Ctx:
        user = None
        if self._lookup is not None:
            try:
                user = self._lookup(identity)
            except Exception as ex:
                logger.error(f'Rights: lookup failed for {identity.call}: {ex}')
                user = UserRights('', blocked=True)         # fail closed
        if user is None:
            user = UserRights(self.default_role)
        cap = cap_for(identity, self.caps)
        if cap.fixed_role is not None:
            user = UserRights(cap.fixed_role, blocked=user.blocked)
        # local GUI/console counts as logged in (the person at the computer)
        logged_in = bool(cap.login and (identity.login or identity.trust == 'local'))
        role = user.role
        if logged_in:
            role = user.login_role or self.role_tab.get(role, _EMPTY_ROLE).login_role or role
        role = role_min(role, cap.max_role)
        return _Ctx(user, cap, logged_in, role, identity.trust)

    def effective_role(self, identity) -> str:
        return self._context(identity).role

    def _check(self, ctx: _Ctx, name: str) -> Decision:
        user, cap, logged_in, role, trust = ctx
        right = self.registry.get(name)
        if user.blocked:
            return Decision(False, 'blocked', role)
        if right.local_only and trust != 'local':
            return Decision(False, 'local_only', role)
        if name in user.deny:
            return Decision(False, 'deny', role)
        if cap.deny_tags and cap.deny_tags.intersection(right.tags):
            return Decision(False, 'cap_tag', role)
        granted = name in user.grant or (logged_in and name in user.login_grant)
        if right.explicit_only and not granted:
            return Decision(False, 'explicit_only', role)
        if role_rank(right.min_role) > role_rank(cap.max_role):
            return Decision(False, 'cap_role', role)
        role_def = self.role_tab.get(role, _EMPTY_ROLE)
        if granted or name in role_def.rights or (logged_in and name in role_def.login_rights):
            return Decision(True, 'ok', role)
        return Decision(False, 'role', role)

    # -- public ----------------------------------------------------------------------------------------
    def check(self, identity, right: str) -> Decision:
        return self._check(self._context(identity), right)

    def has_right(self, identity, right: str) -> bool:
        decision = self.check(identity, right)
        if not decision.ok and self._audit is not None:
            try:
                self._audit(identity, right, decision)
            except Exception as ex:
                logger.error(f'Rights: audit failed: {ex}')
        return decision.ok

    def allowed(self, identity, rights) -> list:
        """ The rights of the list this identity has, in list order (no audit: a list is no refusal). """
        ctx = self._context(identity)
        return [name for name in rights if self._check(ctx, name).ok]

    def allowed_cli(self, identity, cmds) -> list:
        """ CLI command names (e.g. the default list of a CLI type) this identity may use. """
        names = self.allowed(identity, [cli_right(cmd) for cmd in cmds])
        return [name[len(CLI_PREFIX):] for name in names]
