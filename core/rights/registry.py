"""
Rights registry (PLAN_RECHTE 2.3): every right has a name, a service and a minimum role ex works.

Fail closed: a right that is not registered needs 'admin' (get()) and is in no role table (policy).
There is no 'all' placeholder: 'admin' gets every registered right except the explicit_only ones.
"""
from typing import NamedTuple

from core.rights.roles import ROLES

CLI_PREFIX = 'cli.'

# Tags of CLI commands; a cap (caps.py) can block a tag on one access path (telnet guest, R-M2)
TAG_AIR = 'air'              # goes out on the air / to other hosts
TAG_MONITOR = 'monitor'
TAG_MAIL = 'mail'
TAG_CONVERSE = 'converse'
TAG_PROFILE = 'profile'      # stores something for the call (profile, session settings)
TAG_USERINFO = 'userinfo'    # shows other users and their connections
TAG_ALIAS = 'alias'
TAG_GAME = 'game'
TAG_APRS = 'aprs'
TAG_LOGIN = 'login'          # starts a login

CLI_TAGS = {
    # CQ sends a UI frame, BEACON may set beacons (T1 / KOORDINATION>CLI-74: never for the telnet guest)
    TAG_AIR: ('CONNECT', 'C!', 'AXIP', 'SETAXIP', 'PING', 'ACHAT', 'ABTX', 'CQ', 'BEACON'),
    TAG_MONITOR: ('MONITOR',),
    TAG_MAIL: ('LB', 'LT', 'LN', 'LM', 'LL', 'L<', 'L>', 'L@', 'R', 'FWDINFO', 'SP', 'SR', 'SB', 'K', 'KM', 'MR',
               'ALTER', 'PRMAIL', 'EMAIL', 'WEBCODE'),        # LT: PRIO 163, like LB (RECHTE>BBS-8)
    TAG_CONVERSE: ('CONV', 'CONVERS', 'L', 'H', 'U', 'CH', 'CHLIST', 'CHINFO', 'BELL', 'TALK'),  # TALK: to a user
    TAG_PROFILE: ('LANG', 'ANSI', 'UMLAUT', 'ENCODER', 'OP', 'NAME', 'QTH', 'LOC', 'ZIP'),     # ANSI: R83-2 like LANG
    TAG_USERINFO: ('USER', 'UDB', 'PATH', 'CSTAT', 'CHIST', 'LCSTATUS', 'RTT', 'ATR', 'KERNELIF'),
    TAG_ALIAS: ('ALIAS',),
    TAG_GAME: ('GAME', 'POKER'),
    TAG_APRS: ('AMSGS', 'ABLN'),
    TAG_LOGIN: ('SYS',),
}

# The non-CLI rights of today's levels/custom rights (legacy item -> right name), see legacy.py
FUNCTION_RIGHTS = {
    'cli_esc': 'prp.cli_esc',
    'gui_rem_mon': 'prp.mon_gui',
    'cli_rem_mon': 'prp.mon_cli',
    'prp_admin': 'prp.admin',
    'routing_sysop': 'routing.sysop',
    'security_sysop': 'security.sysop',
    'mesh_console': 'mesh.console',     # cli_const.CLI_RIGHT_MESH_CONSOLE (MESHTASTIC>RECHTE-2)
    'file_sysop': 'file.sysop',         # cli_cmd_share.RIGHT_FILE_SYSOP (FILETRANSFER>RECHTE-3)
    'station_text': 'station.text',     # cli_cmd_text.RIGHT_STATION_TEXT (TEXT, PRIO 52; CLI>RECHTE-8)
    # R41 held mails in the BOX (DEV-BBS, RECHTE>BBS-1): view / release / discard
    'bbs_hold_view': 'bbs.hold_view',
    'bbs_hold_release': 'bbs.hold_release',
    'bbs_hold_discard': 'bbs.hold_discard',
    # CLI SCHED (DEV-CLI, CLI>RECHTE-11, sketch scheduler F7): read / trigger, pause, resume
    'sched_view': 'sched.view',
    'sched_admin': 'sched.admin',
    # CLI beacons (PRIO 9 E3, DEV-CLI): set beacons without SYS, proven call like sched_admin
    'beacon_sysop': 'beacon.sysop',
    'udb_get': 'userdb.get',            # UDB GET, the public user DB as a file (PRIO 91 S3f, DEV-FileTransfer)
    # R72 PRIO 106 Fern-GPIO (KOORDINATION, DEV-PRP): explicit_only - only from the own rights of the entry, after
    # the login (core/rights/legacy.py); reading needs gpio_read, switching gpio_read and gpio_set
    'gpio_read': 'gpio.read',
    'gpio_set': 'gpio.set',
    'pacsat_tx': 'pacsat.tx',           # FS PACSAT (R72 PRIO 110, DEV-FileTransfer): explicit_only like gpio_*
}


class Right(NamedTuple):
    name: str
    service: str
    min_role: str                # ex works
    needs_login: bool = False    # only with a login that counts on this path (cap.login), like with_login today
    local_only: bool = False     # only trust 'local' (N51: never given remotely)
    explicit_only: bool = False  # only by a grant on the call, never through a role (A5 gpio_sysop)
    tags: tuple = ()


def cli_right(cmd: str) -> str:
    return CLI_PREFIX + str(cmd)


class RightsRegistry:
    def __init__(self, rights=()):
        self._rights = {}
        for right in rights:
            self.register(right)

    def register(self, right: Right) -> None:
        if not isinstance(right, Right):
            raise TypeError('rights: register() needs a Right')
        if right.name in self._rights:
            raise ValueError(f'rights: {right.name} registered twice')
        if right.min_role not in ROLES:
            raise ValueError(f'rights: {right.name}: unknown role {right.min_role!r}')
        self._rights[right.name] = right

    def known(self, name: str) -> bool:
        return name in self._rights

    def get(self, name: str) -> Right:
        """ Unknown right -> needs 'admin' (fail closed). """
        right = self._rights.get(name)
        if right is None:
            return Right(str(name), '?', 'admin')
        return right

    def names(self, service=None) -> tuple:
        return tuple(name for name, right in self._rights.items() if service is None or right.service == service)

    def rights(self) -> tuple:
        return tuple(self._rights.values())


class FrozenRegistry(RightsRegistry):
    """ A registry that refuses register() once built (R55 F2: one shared per process). Rights are
    NamedTuples, so nothing of it can change; who needs more rights builds RightsRegistry(reg.rights()). """
    def __init__(self, rights=()):
        self._frozen = False
        super().__init__(rights)
        self._frozen = True

    def register(self, right: Right) -> None:
        if getattr(self, '_frozen', False):
            raise TypeError('rights: the shared registry is read only, copy it with RightsRegistry(reg.rights())')
        super().register(right)


def _cli_tags(cmd: str) -> tuple:
    return tuple(tag for tag, cmds in CLI_TAGS.items() if cmd in cmds)


def cli_min_roles() -> dict:
    """ Command -> (min_role, needs_login) ex works, from today's default lists (cli/cli_const.py):
    quit/help (old guest, now 'minimal') -> restricted, N54 guest list -> guest, no_login of 'basic' -> user,
    SEC (with_login of 'basic' after the security migration) -> user with login, the rest of the CLI type
    lists -> admin. """
    from cli.cli_const import CLI_DEF_CMD_BASIC, CLI_GUEST_CMDS, CLI_DEF_CMD_ALL, CLI_DEF_CMD_SYSOP, \
        CLI_DEF_CMD_NODE, CLI_DEF_CMD_BOX, CLI_DEF_CMD_MCAST, CLI_DEF_CMD_CONV, CLI_TELNET_GUEST_CMDS
    from core.security.config import SECURITY_CLI_CMDS
    result = {}
    for cmd in (list(CLI_DEF_CMD_SYSOP) + list(CLI_DEF_CMD_NODE) + list(CLI_DEF_CMD_BOX) + list(CLI_DEF_CMD_MCAST)
                + list(CLI_DEF_CMD_CONV) + list(CLI_DEF_CMD_ALL) + list(CLI_GUEST_CMDS) + list(CLI_TELNET_GUEST_CMDS)
                + list(CLI_DEF_CMD_BASIC) + list(SECURITY_CLI_CMDS)):
        if cmd in result:
            continue
        if cmd in CLI_DEF_CMD_BASIC:
            result[cmd] = ('restricted', False)
        elif cmd in CLI_GUEST_CMDS:
            result[cmd] = ('guest', False)
        elif cmd in CLI_DEF_CMD_ALL:
            result[cmd] = ('user', False)
        elif cmd in SECURITY_CLI_CMDS:
            result[cmd] = ('user', True)
        else:
            result[cmd] = ('admin', True)
    return result


def default_registry() -> RightsRegistry:
    reg = RightsRegistry()
    for cmd, (min_role, needs_login) in cli_min_roles().items():
        reg.register(Right(cli_right(cmd), 'cli', min_role, needs_login=needs_login, tags=_cli_tags(cmd)))
    reg.register(Right('prp.cli_esc', 'prp', 'user'))
    reg.register(Right('prp.mon_gui', 'prp', 'user', needs_login=True))
    reg.register(Right('prp.mon_cli', 'prp', 'operator'))
    reg.register(Right('prp.admin', 'prp', 'admin', needs_login=True))
    reg.register(Right('routing.sysop', 'routing', 'admin', needs_login=True))
    reg.register(Right('security.sysop', 'security', 'admin', needs_login=True))
    reg.register(Right('mesh.console', 'mesh', 'admin', needs_login=True))
    reg.register(Right('file.sysop', 'file', 'admin', needs_login=True))
    reg.register(Right('station.text', 'station', 'admin', needs_login=True))
    # R41 held mails: ex works sysop only (admin after the login), like the other function rights
    for name in ('bbs.hold_view', 'bbs.hold_release', 'bbs.hold_discard'):
        reg.register(Right(name, 'bbs', 'admin', needs_login=True))
    # CLI SCHED: ex works in no level, sysop only (admin after the login)
    reg.register(Right('sched.view', 'sched', 'admin', needs_login=True))
    reg.register(Right('sched.admin', 'sched', 'admin', needs_login=True))
    reg.register(Right('beacon.sysop', 'beacon', 'admin', needs_login=True))     # PRIO 9 E3, in no level
    # PRIO 91 S3f UDB GET: like every function right ex works in no level, the sysop grants it (KOORDINATION, way A)
    reg.register(Right('userdb.get', 'userdb', 'admin', needs_login=True))
    # Automation A5: GPIO only for a call with this right given explicitly, never through 'admin'
    reg.register(Right('gpio.set', 'gpio', 'admin', needs_login=True, explicit_only=True))
    reg.register(Right('gpio.read', 'gpio', 'admin', needs_login=True, explicit_only=True))     # R72 PRIO 106
    reg.register(Right('pacsat.tx', 'pacsat', 'admin', needs_login=True, explicit_only=True))   # R72 PRIO 110
    # N51: never remotely, whatever the role
    reg.register(Right('system.run_cmd', 'system', 'admin', local_only=True))
    return reg


_SHARED = {}     # R59: holder of the shared registry, filled at the first use (no lock, no state at import)


def shared_registry() -> FrozenRegistry:
    """ R55 F2: the default registry, built once per process and read only (was ~101 Rights per manager,
    3 managers per connection). default_registry() still gives a fresh registry one may extend.
    Two threads building at once: dict.setdefault is atomic, both get the same object (the other one is dropped). """
    reg = _SHARED.get('reg')
    if reg is None:
        reg = _SHARED.setdefault('reg', FrozenRegistry(default_registry().rights()))
    return reg
