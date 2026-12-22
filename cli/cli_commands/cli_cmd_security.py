"""
CLI command SEC: view and control of the security system (core/security).

    SEC                  overview            SEC BANS [ip]     bans / ban details
    SEC CALLS            call block list     SEC EV [n]        last events
    SEC TRAFFIC          traffic per service and top IPs     SEC RULES   rules (values per service)
    SEC BAN <ip|net> [min|P] [reason]   SEC BAN! ... (protected address)   SEC UNBAN <ip|net>
    SEC CALL <call> I|R [port|*] [min]  SEC CALL <call> - [port|*]
    SEC WAITS   login waits after failed logins      SEC UNLOCK <call> [service]
    SEC NOTICES open notices (C2)                    SEC ACK <id>|ALL
    SEC OWNCALL [KNOWN|DEL <call> [path]]  own calls heard from foreign paths, known devices (O1/O2)
    SEC ALLOW [port] [ON|OFF|DM|IGNORE|DIGI ON|OFF|NETROM ON|OFF|ADD <call>|DEL <call>]  allow list per port (R39)

The output shows IP addresses of other users: every SEC command needs the security sysop
(SYS login, or the user right 'security_sysop' / 'all'). Views come from the published
snapshot (no lock); changes go through the security admin (saved in the background).
"""
from cfg.logger_config import logger
from cli.cli_const import CLI_RIGHT_SECURITY_SYSOP
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP
from cli.cli_modulBase import CliModulBase
from core.security import get_security
from core.security import cli_view
from core.call_pattern import is_broad
from core.security.calls import is_pattern, norm_call


def _is_number(word: str) -> bool:
    """ Plain ASCII digits only ('²'.isdigit() is True, int('²') fails - review S11). """
    return bool(word) and word.isascii() and word.isdecimal() and len(word) <= 9

SUB_CMDS = ('BANS', 'CALLS', 'EV', 'TRAFFIC', 'RULES', 'WAITS', 'NOTICES', 'OWNCALL', 'ALLOW', 'UNLOCK', 'ACK', 'BAN', 'BAN!', 'UNBAN', 'CALL', 'HELP', '?')


class CliCmdSecurity(CliModulBase):
    # Commands of this module (registry, cli/cli_help/registry.py)
    CLI_CMDS = (
        CliCmd('SEC', 3, 'cmd_sec', short='Security: bans, calls, events (SEC ?)', area='sysop',
               access=ACCESS_SYSOP, log_args='mask', deny=('BOX', 'MCAST')),
    )
    SYSOP_REQUIRED = '\r # Sysop login (SYS) required\r'

    # ---- helpers ---------------------------------------------------------
    def _words(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', ' ').split()
        return words

    def _is_sec_sysop(self) -> bool:
        auth = getattr(self._cliMain, '_BaycomAuth_srv', None)
        if getattr(auth, 'is_auth', False):
            return True
        # RECHTE>SECURITY-2: a Telnet guest only claims its call - the rights of that call (also
        # 'security_sysop' without login) are never his; only a SYS login above proves him.
        # No guest check available = no right (fail closed, B-0318).
        guest = getattr(self._cliMain, 'is_unproven_guest', None)
        try:
            if not callable(guest) or guest():
                return False
        except Exception as ex:
            logger.error(f'{self._logTag}guest check failed: {ex}')
            return False
        check = getattr(getattr(self._cliMain, 'rights_manager', None), 'is_cli_right', None)
        if not callable(check):
            return False
        try:
            return bool(check(self._connection.to_call_str, CLI_RIGHT_SECURITY_SYSOP, False))
        except Exception as ex:
            logger.error(f'{self._logTag}security rights check failed: {ex}')
            return False

    @staticmethod
    def _sub(word: str) -> str:
        """ Abbreviations: B=BANS, C=CALLS, E=EV, T=TRAFFIC, R=RULES, W=WAITS, N=NOTICES; BAN/CALL/UNBAN/UNLOCK/ACK must be written out. """
        word = word.upper()
        if word in SUB_CMDS:
            return word
        for full in ('BANS', 'CALLS', 'EV', 'TRAFFIC', 'RULES', 'WAITS', 'NOTICES'):
            if full.startswith(word):
                return full
        return ''

    # ---- command ---------------------------------------------------------
    def cmd_sec(self):
        try:
            return self._cmd_sec()
        except Exception as ex:      # never let a command end the port thread (review S3/S11)
            logger.error(f'Security: SEC command failed: {ex!r}')
            return f'\r # SEC: error ({type(ex).__name__})\r'

    def _cmd_sec(self):
        if not self._is_sec_sysop():
            return self.SYSOP_REQUIRED
        sec = get_security()
        if not getattr(sec, 'active', False):
            return '\r # Security system is not running\r'
        words = self._words()
        snap = sec.snapshot() or {}
        if not words:
            return cli_view.show_overview(snap)
        sub, args = self._sub(words[0]), words[1:]
        if sub in ('HELP', '?'):
            return self._cliMain.help_page('SEC') or cli_view.HELP
        if sub == 'BANS':
            return cli_view.show_bans(snap, args[0] if args else '')
        if sub == 'CALLS':
            return cli_view.show_calls(snap)
        if sub == 'EV':
            count = int(args[0]) if args and _is_number(args[0]) else 20
            return cli_view.show_events(snap, count)
        if sub == 'TRAFFIC':
            return cli_view.show_traffic(snap)
        if sub == 'WAITS':
            return cli_view.show_waits(snap)
        if sub == 'UNLOCK':
            return self._unlock(sec, args, snap)
        if sub == 'NOTICES':
            return cli_view.show_notices(snap)
        if sub == 'OWNCALL':
            return self._owncall(sec, args, snap)
        if sub == 'ACK':
            return self._ack(sec, args, snap)
        if sub == 'ALLOW':
            return self._allow(sec, args)
        if sub == 'RULES':
            admin = getattr(sec, 'admin', None)
            return cli_view.show_rules(admin.get_cfg() if admin is not None else {})
        if sub in ('BAN', 'BAN!'):
            return self._ban(sec, args, force=sub == 'BAN!')
        if sub == 'UNBAN':
            return self._unban(sec, args)
        if sub == 'CALL':
            return self._call(sec, args)
        return '\r # SEC: unknown sub command' + cli_view.HELP

    # ---- changes ---------------------------------------------------------
    def _who(self) -> str:
        return f'CLI {self._to_call_str}'

    def _ban(self, sec, args, force: bool) -> str:
        if not args:
            return '\r # SEC BAN <ip|net> [min|P] [reason]\r'
        target, rest = args[0], args[1:]
        duration = None                                     # next step of the increasing ban time
        if rest and rest[0].upper() == 'P':
            duration = 0                                    # permanent only with P, never with 0 (S11)
            rest = rest[1:]
        elif rest and _is_number(rest[0]):
            minutes = int(rest[0])
            if minutes <= 0:
                return '\r # SEC BAN: minutes must be 1 or more (P = permanent)\r'
            duration = minutes * 60
            rest = rest[1:]
        reason = ' '.join(rest) or 'manual (CLI)'
        ban, err = sec.ban(target, duration, reason=reason, note=self._who(), force=force)
        if ban is None:
            if 'protected' in str(err):
                return f'\r # {err}\r # Use SEC BAN! to ban it anyway\r'
            return f'\r # Error: {err}\r'
        logger.info(f'Security: {self._who()} banned {ban["key"]} ({reason})')
        return cli_view.show_ban_detail(ban)

    def _unban(self, sec, args) -> str:
        if not args:
            return '\r # SEC UNBAN <ip|net>\r'
        if not sec.unban(args[0], who=self._who()):
            return f'\r # {args[0]} is not banned\r'
        logger.info(f'Security: {self._who()} unbanned {args[0]}')
        return f'\r # {args[0]} unbanned\r'

    def _unlock(self, sec, args, snap) -> str:
        if not args:
            return '\r # SEC UNLOCK <call> [service]\r'
        call = norm_call(args[0]).split('-')[0]               # waits are kept per base call
        admin = getattr(sec, 'admin', None)
        if not call or admin is None or not hasattr(admin, 'login_unlock'):
            return '\r # SEC UNLOCK <call> [service]\r'
        services = [args[1].lower()] if len(args) > 1 else sorted(
            {w.get('service', '') for w in snap.get('login_waits') or [] if w.get('call') == call})
        done = [svc for svc in services if svc and admin.login_unlock(svc, call, source=self._who())]
        if not done:
            return f'\r # {call} has no login wait\r'
        logger.info(f'Security: {self._who()} lifted the login wait of {call} ({",".join(done)})')
        return f'\r # Login wait of {call} lifted ({", ".join(done)})\r'

    def _ack(self, sec, args, snap) -> str:
        admin = getattr(sec, 'admin', None)
        if not args or admin is None or not hasattr(admin, 'notice_state'):
            return '\r # SEC ACK <id>|ALL\r'
        if args[0].upper() == 'ALL':
            ids = [n.get('id') for n in snap.get('notices') or [] if n.get('state') == 'open']
        else:
            ids = [a for a in args if a.isdigit()]
        done = admin.notice_state(ids, 'seen', who=self._who()) if ids else []
        if not done:
            return '\r # No open notice to mark\r'
        return f'\r # {len(done)} notice(s) marked as seen\r'

    def _owncall(self, sec, args, snap) -> str:
        """ O2: view; KNOWN/DEL <call> [path] = known device (A8) with audit (who = CLI <call>) """
        admin = getattr(sec, 'admin', None)
        known = admin.get_cfg().get('own_call_guard', {}).get('known', []) if admin is not None else []
        if not args:
            return cli_view.show_own_calls(snap, known=known)
        verb = args[0].upper()
        if verb not in ('KNOWN', 'DEL') or len(args) < 2 or admin is None:
            return '\r # SEC OWNCALL KNOWN|DEL <call> [path]\r'
        call, path = args[1].upper(), (args[2] if len(args) > 2 else '')
        if verb == 'DEL':
            if not admin.own_call_known_remove(call, path, who=self._who()):
                return f'\r # {call} {path or "*"} is not a known device\r'
        else:
            errors = admin.own_call_known(call, path, who=self._who())
            if errors:
                return '\r # Error: ' + '; '.join(f'{p}: {m}' for p, m in errors[:3]) + '\r'
        logger.info(f'Security: {self._who()} own call {verb.lower()} {call} {path or "*"}')
        known = admin.get_cfg().get('own_call_guard', {}).get('known', [])
        return cli_view.show_own_calls(snap, known=known)

    def _allow(self, sec, args) -> str:
        """ R39: allow list per port - view, and changes with audit (who = CLI <call>) """
        admin = getattr(sec, 'admin', None)
        if admin is None:
            return '\r # SEC ALLOW: no security admin\r'
        port_allow = admin.get_cfg().get('port_allow', {})
        if not args:
            return cli_view.show_allow(port_allow, sec.port_allow_state)
        if not _is_number(args[0]):
            return '\r # SEC ALLOW <port> ...\r'
        port_id, rest = int(args[0]), [a.upper() for a in args[1:]]
        if not rest:
            return cli_view.show_allow(port_allow, sec.port_allow_state, port_id)
        verb, value = rest[0], rest[1] if len(rest) > 1 else ''
        if verb in ('ON', 'OFF'):
            errors = admin.port_allow_set(port_id, who=self._who(), on=verb == 'ON')
        elif verb in ('DM', 'IGNORE'):
            errors = admin.port_allow_set(port_id, who=self._who(), action='reject' if verb == 'DM' else 'ignore')
        elif verb in ('DIGI', 'NETROM') and value in ('ON', 'OFF'):
            errors = admin.port_allow_set(port_id, who=self._who(), **{verb.lower(): value == 'ON'})
        elif verb == 'ADD' and value:
            errors = admin.port_allow_add(port_id, value, who=self._who())
        elif verb == 'DEL' and value:
            if not admin.port_allow_remove(port_id, value, who=self._who()):
                return f'\r # {value} is not on the allow list of port {port_id}\r'
            errors = []
        else:
            return ('\r # SEC ALLOW <port> ON|OFF|DM|IGNORE|DIGI ON|OFF|NETROM ON|OFF|ADD <call>|DEL <call>\r')
        if errors:
            return '\r # Error: ' + '; '.join(f'{path}: {msg}' for path, msg in errors[:3]) + '\r'
        logger.info(f'Security: {self._who()} allow list port {port_id}: {" ".join(rest)}')
        port_allow = admin.get_cfg().get('port_allow', {})
        return cli_view.show_allow(port_allow, sec.port_allow_state, port_id)

    def _call(self, sec, args) -> str:
        usage = ('\r # SEC CALL <call|pattern> I|R [port|*] [min]   /   SEC CALL <call|pattern> - [port|*]'
                 '\r # pattern: * and ? (MD2*, *-15), own calls are never hit\r')
        if len(args) < 2:
            return usage
        raw = str(args[0])
        force = raw.endswith('!')                   # a broad pattern ('D*') needs a trailing '!' (asked first)
        raw = raw.rstrip('!')
        call, action = norm_call(raw), args[1].upper()
        if not call and is_pattern(raw):
            return ('\r # Invalid pattern: * and ?, A-Z, 0-9, at most one -, up to 10 characters, at least one fixed'
                    ' character\r')
        if not call or action not in ('I', 'R', '-'):
            return usage
        ports = 'all'
        rest = args[2:]
        if rest and (_is_number(rest[0]) or rest[0] == '*'):
            ports = 'all' if rest[0] == '*' else [int(rest[0])]
            rest = rest[1:]
        if action == '-':
            done = sec.unblock_call(call, ports, source='manual', who=self._who())
            if not done:
                return f'\r # {call} is not blocked\r'
            return f'\r # {call} unblocked on port {",".join(str(p) for p in done)}\r'
        if is_broad(call) and not force:
            return (f'\r # {call} has fewer than 3 fixed characters and hits very many calls (never own calls).'
                    f'\r # To block it anyway: SEC CALL {call}! {action} ...\r')
        duration = int(rest[0]) * 60 if rest and _is_number(rest[0]) and int(rest[0]) > 0 else None
        reason = ' '.join(rest[1:] if duration else rest) or 'manual (CLI)'
        done = sec.block_call(call, 1 if action == 'I' else 2, ports, duration, reason=reason,
                              note=self._who())
        if not done:
            return (f'\r # Error: no such port{" or 200 patterns on it already" if is_pattern(call) else ""}\r')
        logger.info(f'Security: {self._who()} blocked call {call} ({action}) on {done}')
        return (f'\r # {call} {"ignored" if action == "I" else "rejected"} on port '
                f'{",".join(str(p) for p in done)}'
                f'{" for " + cli_view.fmt_duration(duration) if duration else ""}\r')
