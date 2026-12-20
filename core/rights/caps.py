"""
Highest role per access path and login (PLAN_RECHTE 2.4, R1 decisions A-C).

effective role = min(role of the call, cap.max_role). A login only counts where the cap says so (cap.login):
then the role may rise to its login role and the needs_login rights apply.
"""
from typing import NamedTuple, Optional

from core.rights.registry import TAG_AIR, TAG_MONITOR, TAG_MAIL, TAG_CONVERSE, TAG_PROFILE, TAG_USERINFO, \
    TAG_ALIAS, TAG_GAME, TAG_APRS, TAG_LOGIN
from core.rights.roles import role_min

ANY = '*'


class Cap(NamedTuple):
    max_role: str
    deny_tags: frozenset = frozenset()  # rights with one of these tags are blocked on this path
    login: bool = False                 # the identity's login counts (login role, needs_login rights)
    fixed_role: Optional[str] = None    # role of every call on this path; own rights of the call do not count


# R-M2 / KOORDINATION>CLI-55 (A): the anonymous telnet guest (call not proven) - no way onto the air, no
# monitor, no mailbox, no converse, nothing stored for the claimed call; the result is today's 'telnet_guest'
TELNET_GUEST_DENY = frozenset((TAG_AIR, TAG_MONITOR, TAG_MAIL, TAG_CONVERSE, TAG_PROFILE, TAG_USERINFO, TAG_ALIAS,
                               TAG_GAME, TAG_APRS, TAG_LOGIN))

# (path, trust, login) -> Cap; '*' matches everything. Ex works, changeable locally later (R13).
CAPS = {
    ('local', ANY, ANY): Cap('admin', login=True, fixed_role='admin'),     # the person at the computer
    # radio and NET/ROM: without login at most 'user' (F5, decision C); SYS (or PRP) login: the call's role
    ('ax25', ANY, None): Cap('user'),
    ('ax25', ANY, 'sys'): Cap('admin', login=True),
    ('ax25', ANY, 'prp'): Cap('admin', login=True),
    ('netrom_l4', ANY, None): Cap('user'),
    ('netrom_l4', ANY, 'sys'): Cap('admin', login=True),
    ('netrom_l4', ANY, 'prp'): Cap('admin', login=True),
    ('prp', ANY, None): Cap('user'),
    ('prp', ANY, 'prp'): Cap('admin', login=True),
    # telnet: password = user (decision A: no SYS login), admin only after SYS; guest/call mode = guest (L3)
    ('telnet', 'claimed', ANY): Cap('guest', deny_tags=TELNET_GUEST_DENY, fixed_role='guest'),
    ('telnet', ANY, 'telnet_pw'): Cap('user'),
    ('telnet', ANY, 'sys'): Cap('admin', login=True),
    # BBS account: user, fixed (H6)
    ('web_bbs', ANY, ANY): Cap('user'),
}

# User decision N60: rights stay as they are today - no cap by path; a login only decides whether the
# with_login lists count. Used by the facade (UserDB/rights_manager.py) while CAPS is an option (default off).
NO_CAPS = {
    (ANY, ANY, None): Cap('admin'),
    (ANY, ANY, ANY): Cap('admin', login=True),
}

# no matching line: guest with the telnet guest's blocks (fail closed)
DEFAULT_CAP = Cap('guest', deny_tags=TELNET_GUEST_DENY)


def cap_for(identity, caps=None) -> Cap:
    """ The cap of this identity. Lookup from exact to general; an outgoing connection ('out': we called
    the other side) is at most 'guest' (PLAN_RECHTE 2.1, L2). """
    caps = CAPS if caps is None else caps
    path, trust, login = identity.path, identity.trust, identity.login
    cap = None
    for key in ((path, trust, login), (path, trust, ANY), (path, ANY, login), (path, ANY, ANY),
                (ANY, ANY, login), (ANY, ANY, ANY)):
        cap = caps.get(key)
        if cap is not None:
            break
    if cap is None:
        cap = DEFAULT_CAP
    if identity.direction == 'out':
        cap = cap._replace(max_role=role_min(cap.max_role, 'guest'), login=False)
    return cap
