"""
Roles (PLAN_RECHTE 2.2, R1 decision E): ordered, a higher role contains the lower one.

restricted = stations the sysop restricted (N54 level 'minimal'), guest = unknown stations (N54, like TNN).
"""
ROLES = ('restricted', 'guest', 'user', 'viewer', 'operator', 'admin')
_RANK = {name: i for i, name in enumerate(ROLES)}


def role_rank(name) -> int:
    """ Unknown role (also '' = no role) = -1: below every known role (fail closed). """
    return _RANK.get(name, -1)


def role_min(*names) -> str:
    """ The lowest of the roles (the first one on a tie). """
    if not names:
        raise ValueError('rights: role_min() without roles')
    return min(names, key=role_rank)
