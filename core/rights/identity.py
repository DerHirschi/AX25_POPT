"""
Identity of a session (PLAN_RECHTE 2.1): who is on the other side, how and how far it is proven.

Built once when the connection/session is set up, before a CLI, an auto login or a service starts (R3).
Immutable: a login gives a new Identity (with_login), never a changed one.
"""
from typing import NamedTuple, Optional

PATHS = ('local', 'ax25', 'netrom_l4', 'telnet', 'prp', 'web_bbs', 'web_sys', 'converse_host', 'mesh', 'mqtt',
         'telegram')
DIRECTIONS = ('in', 'out', 'local')
# trust of the connection, set by the transport (not changed by a later login):
#   local    - GUI/console on this computer
#   verified - the access itself proved the call (telnet password, web/BBS password)
#   link     - L2 sender on an own port (can be faked, but needs radio access)
#   claimed  - only claimed by the other side: L4 user call, telnet call/guest, mesh name, text
TRUSTS = ('local', 'verified', 'link', 'claimed')
LOGINS = (None, 'sys', 'prp', 'telnet_pw', 'web_pw', 'bbs_pw')


class Identity(NamedTuple):
    call: str                   # full call with SSID, from the transport only (never from user data, L8)
    base_call: str
    path: str
    direction: str
    trust: str
    port_id: int = -1
    login: Optional[str] = None


def _base_call(call: str) -> str:
    return call.split('-')[0]


def make_identity(call: str, path: str, direction: str, trust: str, port_id: int = -1,
                  login: Optional[str] = None) -> Identity:
    """ ValueError for an unknown path/direction/trust/login or an empty call. """
    call = str(call or '').strip().upper()
    if not call:
        raise ValueError('rights: empty call')
    for value, allowed, what in ((path, PATHS, 'path'), (direction, DIRECTIONS, 'direction'),
                                 (trust, TRUSTS, 'trust'), (login, LOGINS, 'login')):
        if value not in allowed:
            raise ValueError(f'rights: unknown {what} {value!r}')
    return Identity(call, _base_call(call), path, direction, trust, int(port_id), login)


def with_login(identity: Identity, kind: str) -> Identity:
    """ The identity after a login of this kind. Only login places call this (R6-R11). The trust of the
    connection stays: a telnet guest (claimed) stays a guest after SYS (cap, KOORDINATION>CLI-55). """
    if kind not in LOGINS or kind is None:
        raise ValueError(f'rights: unknown login {kind!r}')
    return identity._replace(login=kind)
