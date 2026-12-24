"""
Central rights check (DEV-Rechte R1, planung/RECHTE/PLAN_RECHTE.md, planung/RECHTE/R1_SCHNITTSTELLEN.md).

Tk-free, stdlib only, no access to POPT_CFG or the user DB: the decision is a pure function over data. The
facade UserDB/rights_manager.py builds the data from config and user DB (R4); until then nothing calls this.
"""
from core.rights.identity import Identity, make_identity, with_login, PATHS, DIRECTIONS, TRUSTS, LOGINS
from core.rights.roles import ROLES, role_rank, role_min
from core.rights.registry import Right, RightsRegistry, default_registry, shared_registry, FrozenRegistry, cli_right, CLI_PREFIX
from core.rights.caps import Cap, CAPS, cap_for
from core.rights.policy import UserRights, RoleDef, Decision, Policy, default_role_tab

__all__ = ['Identity', 'make_identity', 'with_login', 'PATHS', 'DIRECTIONS', 'TRUSTS', 'LOGINS',
           'ROLES', 'role_rank', 'role_min',
           'Right', 'RightsRegistry', 'default_registry', 'shared_registry', 'FrozenRegistry', 'cli_right', 'CLI_PREFIX',
           'Cap', 'CAPS', 'cap_for',
           'UserRights', 'RoleDef', 'Decision', 'Policy', 'default_role_tab']
