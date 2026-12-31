"""
S2 (Fern-GUI, M3): the one table of commands a user interface may send to the core, and dispatch().

    @command('chan.set_rnr', role='operator', args={'ch_id': int, 'on': bool})
    def _set_rnr(core, ch_id, on): ...

    job_id = dispatch(core, origin, role, 'chan.set_rnr', {'ch_id': 3, 'on': True}, client=client_id)
    # origin and role: the client's class constant and login; client_id: issued by the core (clients.registry)

Rules:
  * Every command is in COMMANDS: name, argument check, lowest role (viewer < operator < admin), short or long
    (slow: the worker thread), local_only (never from the network). Fail-closed defaults (R66, SECURITY>CORE-40):
    a command without a role is admin, and local_only=None means local only for commands, queries and snapshots
    alike; only an explicit local_only=False reaches the network, never in the areas of LOCAL_ONLY_PREFIXES
    (security.*, rights.*, cfg.*, port.*, system.* ...: S6, security review).
  * dispatch() refuses (CommandRefused) before anything runs: a client id the core did not issue with this origin
    and role (M2), an unknown name, a role too low, a local_only command from 'net', every failed argument check,
    and from 'net' arguments that are too large (S3). origin is 'local' only for the LocalClient in the same
    process; a network client is always 'net', also over 127.0.0.1 (M4).
  * The command never runs in the caller's thread: always through the core's JobRunner (core tasker round or worker
    thread), network clients in their own lane after the local one (M3). The job name carries the client
    ('local1:chan.set_rnr'), so one client does not block another; the result is the event
    job_done(name, ok, error, id, tag=client), sent only to that client's subscriptions.
  * 'net': commands share the client's rate with its queries (clients.RATE_PER_S, M5); every command is audited (client, role, name, redacted arguments; refusals throttled, S5; also in the security audit, R73); a failure
    reaches the client as a general text, the details stay in the local log (S1).
  * A command gets plain arguments and returns nothing to the caller: no live object ever goes back.
    result=True (KOORDINATION>CORE-96, cfg.import/cfg.export): what it returns goes out as job_done.result, plain
    data of at most queries.RESULT_MAX_BYTES in the wire form (else the job fails) - as the slow queries do; to
    the calling client only, client-less subscriptions get job_done without it (events.py).
  * Secrets in results (SECURITY>KOORDINATION-421, fern_gui.md 8): for a network client every result goes through
    leaks.redact_result (values of secret and address keys become '***', a bool or None stays) - for queries too
    (queries.py). A command whose result IS the secret (a new key, a one-time code, a free console answer)
    carries secret_result=True: from the network it is refused before it runs (check) - never run and the result
    dropped, a new key would replace the old one. A transition until secret_read (audit, brake, step-up; fern_gui.md
    8, S4), not a lasting rule: then a remote admin gets it as the local one, with switch, warning and audit (N172).

Tk-free, standard library only (Python >= 3.8).
"""
import logging
import math
import threading

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger
from core.ui_port import leaks
from core.ui_port.actor import running, who_of
from core.ui_port.clients import ORIGINS, registry
from core.ui_port.jobs import JobFailed, ResultLost, lost_text
from core.ui_port.plain import plain
from core.ui_port.roles import ROLES, rank  # noqa: F401  (ROLES: re-exported)

_REQUIRED = object()
# R62b (KOORDINATION>TNC-32): a handler registered with with_client=True gets the id of the calling client as
# keyword 'client': the id the core issued (clients.registry, 'local1' for the LocalClient of the GUI), never a
# value from the arguments - an argument 'client' is unknown to such a handler and refused (check_args).
# The id is a binding, not a permission, and no secret: role and local_only stay the check (SECURITY>KOORDINATION-306)
CLIENT_ARG = 'client'

# S6 (security review): areas whose commands and queries stay with the local user interface unless decided
# otherwise; a registration with local_only=False there is refused
LOCAL_ONLY_PREFIXES = ('security.', 'rights.', 'cfg.', 'port.', 'system.',
                       'tncterm.',     # R62b (KOORDINATION>TNC-32 (5)): the TNC terminal lends devices
                       'meshchat.',    # R63: the mesh chat log holds texts of users, sending goes on air
                       'web.')         # R67 (KOORDINATION>CORE-117): the web area runs the remote GUI's own listener

# S3: limits for arguments from the network
NET_MAX_STR = 4096
NET_MAX_ITEMS = 1000
NET_MAX_DEPTH = 8
NET_MAX_BYTES = 65536
# R83 (DEV-Web review W2-1): a number from the network fits in 64 bits (an int of 60 000 digits costs seconds in
# str(), ** or a range), a float is finite (inf/nan pass every < / > check)
NET_MAX_INT = 2 ** 63 - 1

NET_ERROR = 'the command failed (details in the log of the station)'   # S1, off since 29.12. (error_text)


class CommandRefused(ValueError):
    """ the command was not queued: unknown, role, origin, client, arguments, or the job queue refused it """


def role_rank(role) -> int:
    try:
        return rank(role)
    except ValueError as ex:
        raise CommandRefused(str(ex)) from None


def _check_size(name, value, depth=0):
    """ S3: what a network client may send """
    if depth > NET_MAX_DEPTH:
        raise CommandRefused(f'{name}: arguments nested too deep')
    if isinstance(value, str):
        if len(value) > NET_MAX_STR:
            raise CommandRefused(f'{name}: a text argument is too long')
    elif isinstance(value, bool):
        return
    elif isinstance(value, int):
        if not -NET_MAX_INT - 1 <= value <= NET_MAX_INT:
            raise CommandRefused(f'{name}: a number argument is too large')
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise CommandRefused(f'{name}: a number argument is not finite')
    elif isinstance(value, dict):
        if len(value) > NET_MAX_ITEMS:
            raise CommandRefused(f'{name}: too many items in an argument')
        for key, item in value.items():
            _check_size(name, key, depth + 1)
            _check_size(name, item, depth + 1)
    elif isinstance(value, list):
        if len(value) > NET_MAX_ITEMS:
            raise CommandRefused(f'{name}: too many items in an argument')
        for item in value:
            _check_size(name, item, depth + 1)


class Command:
    __slots__ = ('name', 'fnc', 'role', 'slow', 'local_only', 'args', 'doc', 'key', 'result', 'with_client',
                 'choices', 'secret_result')

    def __init__(self, name, fnc, role, slow, local_only, args, doc='', key=None, result=False, with_client=False,
                 choices=None, secret_result=False):
        self.name, self.fnc, self.role, self.slow, self.local_only = name, fnc, role, bool(slow), bool(local_only)
        self.result = bool(result)
        # 421: the answer is a secret - never to the network without reveal. 'redact' (WEB>CORE-20, cfg.get): without
        # reveal the answer goes out, its secrets '***' also for an admin on a safe transport (secret_gate.MASKED)
        self.secret_result = SECRET_REDACT if secret_result == SECRET_REDACT else bool(secret_result)
        self.args = dict(args or {})        # name -> type | (type, default)
        self.with_client = bool(with_client)
        if self.with_client and CLIENT_ARG in self.args:
            raise ValueError(f"{name!r}: with_client: the client id comes from the dispatcher, not an argument "
                             f"'{CLIENT_ARG}'")
        self.choices = {arg: tuple(values) for arg, values in (choices or {}).items()}  # arg -> allowed values
        unknown = sorted(set(self.choices) - set(self.args))
        if unknown:
            raise ValueError(f"{name!r}: choices for unknown argument(s) {', '.join(unknown)}")
        self.doc = doc
        self.key = _default_key(self.args) if key is None else (key or None)

    def call(self, core, client_id: str, args: dict):
        """ runs the handler: fnc(core, **args), with with_client also client=<the id the core issued> (R62b) """
        if self.with_client:
            return self.fnc(core, client=client_id, **args)
        return self.fnc(core, **args)

    def job_name(self, client_id: str, args: dict) -> str:
        """ '<client>:<name>' or '<client>:<name>:<target>': the job queue holds one waiting job per name, so the
        same command for another target (another channel, port, area, call) does not wait for the first one
        (CONFIG>KOORDINATION-141 point 24) """
        base = f'{client_id}:{self.name}'
        if self.key and self.key in args:
            return f'{base}:{str(args[self.key])[:64]}'
        return base

    def check_args(self, args, origin: str = 'local') -> dict:
        """ plain, known, complete, of the right type and (from the network) not too large - else CommandRefused """
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise CommandRefused(f"{self.name}: arguments must be a dict")
        try:
            args = plain(args)
        except TypeError as ex:
            raise CommandRefused(f"{self.name}: {ex}") from None
        if origin != 'local':
            _check_size(self.name, args)
            from core.ui_port.wire import dumps
            try:
                size = len(dumps(args).encode('utf-8'))
            except (TypeError, ValueError):     # NaN / Infinity: not JSON, not from a network client
                raise CommandRefused(f'{self.name}: arguments are not wire data') from None
            if size > NET_MAX_BYTES:
                raise CommandRefused(f'{self.name}: arguments too large')
        unknown = sorted(set(args) - set(self.args))
        if unknown:
            raise CommandRefused(f"{self.name}: unknown argument(s) {', '.join(map(str, unknown))}")
        out = {}
        for arg, spec in self.args.items():
            typ, default = spec if isinstance(spec, tuple) else (spec, _REQUIRED)
            if arg not in args:
                if default is _REQUIRED:
                    raise CommandRefused(f"{self.name}: argument '{arg}' missing")
                out[arg] = default
                continue
            value = args[arg]
            if value is None and default is None:   # None is the default: an explicit None means the same
                out[arg] = None
                continue
            if typ is float and type(value) is int:
                value = float(value)
            if not isinstance(value, typ) or (typ is int and isinstance(value, bool)):
                raise CommandRefused(f"{self.name}: argument '{arg}' must be {typ.__name__}")
            if arg in self.choices and value not in self.choices[arg]:
                raise CommandRefused(f"{self.name}: argument '{arg}' must be one of "
                                     f"{', '.join(map(str, self.choices[arg]))}")
            out[arg] = value
        return out


def local_only_for(name: str, local_only) -> bool:
    """ S6: None = local only (fail-closed, R66 SECURITY>CORE-40); only an explicit False opens a name to the
    network, and that is refused in the areas of LOCAL_ONLY_PREFIXES """
    restricted = name.startswith(LOCAL_ONLY_PREFIXES)
    if local_only is None:
        return True
    if restricted and not local_only:
        raise ValueError(f"{name!r}: commands and queries of this area stay local (S6) - "
                         f"change LOCAL_ONLY_PREFIXES only with DEV-Security")
    return bool(local_only)


COMMANDS = {}
TARGET_ARGS = ('ch_id', 'port_id', 'area', 'call')     # the first of these a command has is its target (job name)


def _default_key(args: dict):
    for name in TARGET_ARGS:
        if name in args:
            return name
    return None


def command(name: str, role: str = None, slow: bool = False, local_only=None, args=None, key=None,
            result: bool = False, with_client: bool = False, choices=None, secret_result: bool = False):
    """ registers fnc(core, **args) as command name. role: None = admin (fail-closed, R66). local_only: None = local
    only, False = also from the network (S6, R66). key: the argument that names
    the target, part of the job name (None: the first of TARGET_ARGS the command has; '' or False: none).
    result: its return value goes out as job_done.result (plain, sized). with_client: fnc(core, client=id, **args)
    with the id of the calling client (R62b). choices: {arg: allowed values}, any other value is refused before the
    command runs (CommandRefused, R63 sound.cue). secret_result: the result is a secret itself - refused from the
    network before it runs (421) """
    if role is None:
        role = 'admin'
    role_rank(role)
    local_only = local_only_for(name, local_only)

    def deco(fnc):
        if name in COMMANDS:
            raise ValueError(f'command {name!r} registered twice')
        COMMANDS[name] = Command(name, fnc, role, slow, local_only, args, (fnc.__doc__ or '').strip(), key=key,
                                 result=result, with_client=with_client, choices=choices,
                                 secret_result=secret_result)
        return fnc
    return deco


def check_client(core, origin: str, role: str, client):
    """ M2: the client id must be one the core issued, with this origin and role """
    if origin not in ORIGINS:
        raise CommandRefused(f'unknown origin {origin!r}')
    rec = registry(core).get(client)
    if rec is None or rec.origin != origin or rec.role != role:
        raise CommandRefused('unknown client')
    return rec


def names_for(origin: str, role: str) -> list:
    """ PRIO 137: the commands a client of this origin and role may send (the checks of check() that need no
    arguments: role, local_only below admin, the net_admin table's CORE_ONLY); sorted. The remote GUI gets them with
    its login: its own process has only the base commands in COMMANDS (the core loads the area modules), so its
    call_async took every area command for unknown. A REMOTE_SYSTEM name stays in the list (the switch may change
    during the login; the core checks each command anyway) """
    from core.ui_port import net_admin
    out = []
    for name, cmd in COMMANDS.items():
        try:
            if role_rank(role) < role_rank(cmd.role):
                continue
        except CommandRefused:
            continue
        if origin != 'local' and cmd.local_only and net_admin.refusal(cmd, origin, role, probe=True) in (
                net_admin.LOCAL_TEXT, net_admin.CORE_ONLY_TEXT):
            continue
        out.append(name)
    return sorted(out)


def check(origin: str, role: str, name: str, args=None, reveal: bool = False, rec=None) -> tuple:
    """ (Command, checked args) or CommandRefused - nothing runs. local_only from the net (S4, net_admin.py): shut
    below admin; for admin open but for the core's table (CORE_ONLY, REMOTE_SYSTEM, ARG_RULES on the checked
    arguments; rec: the login, for the rules on one's own account) """
    if origin not in ORIGINS:
        raise CommandRefused(f'unknown origin {origin!r}')
    cmd = COMMANDS.get(name)
    if cmd is None:
        raise CommandRefused(f'unknown command {name!r}')
    if role_rank(role) < role_rank(cmd.role):
        raise CommandRefused(f"{name}: needs role '{cmd.role}'")
    from core.ui_port import net_admin
    if cmd.local_only and origin != 'local' and role_rank(role) < role_rank('admin'):
        raise CommandRefused(f'{name}: {net_admin.LOCAL_TEXT}')
    if reveal and origin != 'local' and not cmd.result:
        raise CommandRefused(f'{name}: reveal - the command returns nothing')
    refuse_secret(cmd, origin, gate=True if reveal else None)    # the gate itself: dispatch (_reveal_gate)
    checked = cmd.check_args(args, origin)
    why = net_admin.refusal(cmd, origin, role, checked, rec)
    if why:
        raise CommandRefused(f'{name}: {why}')
    return cmd, checked


def _step_up_gate(rec, origin, role, cmd, args):
    """ S4 (SKIZZE §5): a network admin's command that needs the password again (net_admin.step_up_need) """
    if origin == 'local':
        return
    from core.ui_port import net_admin, secret_gate
    need = net_admin.step_up_need(cmd, args, rec)
    if need == 'always' or (need == 'switch' and secret_gate.step_up_on()):
        if not secret_gate.step_up_ok(rec):
            raise CommandRefused(f'{secret_gate.STEP_UP_REQUIRED}: {cmd.name}: enter the password again')


def _reveal_gate(rec, origin, role, cmd, args, reveal):
    """ S4: the gate of a reveal (None: none asked or local); its refusal as CommandRefused """
    from core.ui_port import secret_gate
    try:
        gate = secret_gate.open_gate(rec, origin, role, cmd, args, reveal=reveal)
        # PRIO 137: an admin on a safe transport gets the result plain (check() refused a secret_result already)
        return gate if gate is not None else secret_gate.standing(rec, origin, role)
    except secret_gate.Refused as ex:
        raise CommandRefused(str(ex)) from None


# secret_result=SECRET_REDACT: without reveal not refused, the secrets of the answer '***' (WEB>CORE-20)
SECRET_REDACT = 'redact'
# the listener maps it to HTTP 403 (DEV-Web, net/api.py): change only together with it
SECRET_REFUSED = 'its result is a secret: only with reveal (secret_read) or from the local user interface'


def refuse_secret(entry, origin: str, gate=None):
    """ 421: a command or query with secret_result never runs for a network client without a granted reveal
    (gate, S4 secret_read: admin, step-up, brake, audit - core/ui_port/secret_gate.py); a missing mark counts as
    no secret, the redact still applies """
    if origin != 'local' and getattr(entry, 'secret_result', False) is True and gate is None:
        raise CommandRefused(f'{entry.name}: {SECRET_REFUSED}')


# S5: audit of network commands. audit_hook(client, role, name, args) - args already redacted (set_audit_hook,
# tests). Default: the PoPT log. The security audit line (_security_audit, R73) is written besides, always.
def _log_audit(client, role, name, args):
    logger.info(f"UI audit: {client} ({role}) {name} {args}")


_audit = {'hook': _log_audit}
_audit_lock = threading.Lock()


def set_audit_hook(fnc):
    with _audit_lock:
        _audit['hook'] = fnc or _log_audit


def _short(value, n: int = 40) -> str:
    """ what a network client sent, safe for the log: repr, cut """
    text = value if isinstance(value, str) else repr(value)
    text = text.encode('unicode_escape', 'replace').decode('ascii', 'replace')
    return text if len(text) <= n else text[:n] + '...'


ARGS_NOT_AUDITED = frozenset({'gui.own_password_set'})
# arguments that carry a secret under a name leaks.SECRET_KEY does not take: '***' in the audit, the rest stays
# (SECURITY>CORE-73 MUSS 2; guard: tests/test_ui_port_net_admin_r69.py TestAuditGuard)
AUDIT_REDACT = {
    'udbsync.key_set': ('key',),        # the partner's sync key
    'bbs.fwdneg_start': ('code',),      # the forward code (bbs.fwdneg_code is secret_result)
    'chan.send': ('text',),             # PRIO 108: never the QSO text, only its length (net_chan.audit_send)
    'tncterm.send': ('data',),          # SECURITY>CORE-173: raw bytes to a TNC - the token and the port only
    # R80 (prp.md D.11, SECURITY>CORE-163): a console line may hold a password (su, the login of the peer
    # station) - never its text; '<key>_len' (AUDIT_LENGTH) gives its length
    'prp.shell_client_send': ('line',),
    'bbs.wp_ask_start': ('calls',),     # SECURITY (T4): never the calls, only their number (bbs_wp_ask audit)
    # R82 GUI-2-172: 'pinned' a switch whose name holds 'pin' - kept as a bool (AUDIT_SWITCH); SECURITY>GUI-2-33:
    # never the entry's text (up to 4096 raw characters before clean_text), only its length (AUDIT_LENGTH)
    'guestbook.add': ('pinned', 'text'),
    # R83 (DEV-Web review W2-1): the Priv login text sent to the peer node may hold its password (e.g. 'SYS <pw>')
    'chan.priv_login': ('login_cmd',),
    'pre.set': ('text',),               # A12 review D1: the pre-write text may hold a password - its length only
}
AUDIT_LENGTH = {'prp.shell_client_send': ('line',),     # '<key>_len': the length of a redacted text
                'guestbook.add': ('text',), 'chan.priv_login': ('login_cmd',), 'pre.set': ('text',)}
# R80 (PRP_GPIO.md, SECURITY>CORE-163): per switching the audit names the pin - 'pin' here is a GPIO number, no PIN
# code (SECRET_KEY would make it '***'). Only this entry: each new one needs a reading of DEV-Security (a test holds it)
AUDIT_PLAIN = {'prp.gpio_client_send': ('pin',)}
# R82 (KOORDINATION>GUI-2-172): a switch whose name looks like a secret ('pinned': keep the guestbook entry) - the
# audit names it as True / False, anything else stays '***' (AUDIT_REDACT). Each new entry needs a reading of
# DEV-Security (tests/test_guestbook_ui_port.py holds it)
AUDIT_SWITCH = {'guestbook.add': ('pinned',)}


def _audit_args(name, args):
    """ what the net audit keeps of a command's arguments: none (ARGS_NOT_AUDITED); every value '***' for a
    secret_result command (its arguments are as near to the secret as its answer: the names stay); else
    leaks.redact plus AUDIT_REDACT (AUDIT_PLAIN numbers / AUDIT_SWITCH bools back) """
    if name in ARGS_NOT_AUDITED:
        return {}
    cmd = COMMANDS.get(name)
    if cmd is not None and getattr(cmd, 'secret_result', False):
        return {k: leaks.REDACTED for k in args} if isinstance(args, dict) else leaks.REDACTED
    out = leaks.redact(args)
    hide = AUDIT_REDACT.get(name)
    if hide and isinstance(out, dict):
        out = {k: (leaks.REDACTED if k in hide else v) for k, v in out.items()}
    if isinstance(out, dict) and isinstance(args, dict):
        for k in AUDIT_LENGTH.get(name, ()):
            if k in out:
                out[k + '_len'] = len(str(args.get(k) or ''))
        for k in AUDIT_PLAIN.get(name, ()):
            if k in out and isinstance(args.get(k), int) and not isinstance(args.get(k), bool):
                out[k] = args[k]            # a number only: never a text through this door
        for k in AUDIT_SWITCH.get(name, ()):
            if k in out and isinstance(args.get(k), bool):
                out[k] = args[k]            # a bool only: never a text through this door
    return out


# R73 (SECURITY KANN 2, KOORDINATION): every network command also goes into the security audit, so the sysop
# sees what a remote GUI changed (and with whose login) in the security center, not only in the PoPT log.
# One line per command that ran: ('gui', 'net_command', call=account, ip=peer, role, command, args) - args as
# _audit_args gives them (redacted, '***' for a secret, nothing for ARGS_NOT_AUDITED), cut to AUDIT_ARGS_MAX.
# A refusal: ('gui', 'net_command_refused', ..., reason), at most one per client, command and reason per
# AUDIT_REFUSED_EVERY_S (a refused command costs no rate: no flood of the audit store). An audit error never
# stops or changes the command.
AUDIT_ARGS_MAX = 300
# commands with a security audit line of their own: no line per command here. chan.send: net_chan.audit_send
# writes 'chan_send' (call, ip, channel, length) summed per minute - never the QSO text, no line per QSO line
# (DEV-Core, PRIO 108). text.sysop_active: a remote GUI's idle report once a minute; its own line 'afk_end' only when
# it ends an AFK variant (core/text_variant_ui_port, CORE>GUI-63, PRIO 184 b2)
AUDIT_OWN_LINE = frozenset({'chan.send', 'text.sysop_active', 'pre.set'})     # pre.set: history._audit_pre
AUDIT_REFUSED_EVERY_S = 60.0
_REFUSED_AUDIT = Throttle(AUDIT_REFUSED_EVERY_S)
# SECURITY>RECHTE-49 SOLL 1: the audit store keeps at most MAX_AUDIT_LINES_DAY lines a day; a remote GUI that writes
# the same thing again and again (a slider, a script) must not use them up (audit_healthy would turn False and
# lines like login_fail would be lost). The same client, command and arguments ONE AFTER THE OTHER within
# AUDIT_SAME_EVERY_S: the first line counts, the repeats go into 'repeated' of the next same one, or 'repeated_prev'
# of the next other one. Any change of the arguments is a line at once (A, B, A: three lines; SECURITY>RECHTE-51)
AUDIT_SAME_EVERY_S = 60.0
AUDIT_RUNS_MAX = 4096           # clients x commands remembered (the oldest forgotten first)


class _SameRuns:
    """ SECURITY>RECHTE-51 SOLL 1: only a run of the SAME line one after the other is bundled - any change of the
    arguments writes at once, also back to an earlier value (A, B, A: three lines). Per (client, command) the last
    digest, the start of its window and the repeats swallowed. allow(key, digest) -> (write, extra detail) """

    def __init__(self, every: float = AUDIT_SAME_EVERY_S, clock=None, max_keys: int = AUDIT_RUNS_MAX):
        import collections
        import time
        self.every, self.max_keys = float(every), int(max_keys)
        self._clock = clock or time.monotonic
        self._runs = collections.OrderedDict()
        self._lock = threading.Lock()

    def allow(self, key, digest: str):
        now = self._clock()
        with self._lock:
            run = self._runs.get(key)
            if run is not None and run[0] == digest and now - run[1] < self.every:
                run[2] += 1
                return False, {}
            extra = {}
            if run is not None and run[2]:
                extra = {'repeated': run[2]} if run[0] == digest else {'repeated_prev': run[2]}
            self._runs[key] = [digest, now, 0]
            self._runs.move_to_end(key)
            while len(self._runs) > self.max_keys:
                self._runs.popitem(last=False)
            return True, extra


_SAME_AUDIT = _SameRuns()


def _digest(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest()[:16]


def _security_audit(rec, role, name, args, refused: str = ''):
    try:
        account = str(getattr(rec, 'account', '') or '')[:32]
        peer = str(getattr(rec, 'peer', '') or '')
        if refused:
            key = (_short(getattr(rec, 'id', '')), _short(name), _short(refused, 120))
            ok, swallowed = _REFUSED_AUDIT.allow(key)
            if not ok:
                return
            detail = {'reason': _short(refused, 120)}
            if swallowed:
                detail['suppressed'] = swallowed
            action = 'net_command_refused'
        else:
            if name in AUDIT_OWN_LINE:
                return
            text = _short(args, AUDIT_ARGS_MAX)
            ok, extra = _SAME_AUDIT.allow((_short(getattr(rec, 'id', '')), _short(name)), _digest(text))
            if not ok:
                return
            detail = dict({'args': text}, **extra)
            action = 'net_command'
        from core.security import get_security
        get_security().audit('gui', action, call=account, ip=peer, role=_short(role, 12), command=_short(name),
                             **detail)
    except Exception as ex:     # noqa: BLE001  the command stands without its audit line
        log_throttled(logger, logging.ERROR, 'ui_security_audit', f"UI audit: security audit failed: {ex!r}")


def _audit_net(client, role, name, args, refused: str = '', rec=None):
    if refused:
        # the client may be anything a network client sent: a str key for the throttle (SOLL 3, R53 hunt)
        log_throttled(logger, logging.WARNING, ('ui_net_refused', _short(client)),
                      f"UI audit: {_short(client)} ({_short(role, 12)}) {_short(name)} refused: {_short(refused, 120)}")
        _security_audit(rec if rec is not None else _Unknown(client), role, name, None, refused=refused)
        return
    try:
        # a name in ARGS_NOT_AUDITED: only its name, never an argument (gui.own_password_set: two passwords)
        kept = _audit_args(name, args)
    except Exception as ex:     # noqa: BLE001
        log_throttled(logger, logging.ERROR, 'ui_audit_hook', f"UI audit: arguments not readable: {ex!r}")
        kept = leaks.REDACTED
    try:
        _audit['hook'](client, role, name, kept)
    except Exception as ex:
        log_throttled(logger, logging.ERROR, 'ui_audit_hook', f"UI audit: hook failed: {ex!r}")
    _security_audit(rec, role, name, kept)


class _Unknown:
    """ a refusal before the client was known: its id only (no account, no peer) """
    account = ''
    peer = ''

    def __init__(self, client):
        self.id = client


def _net_guard(name, fnc, plain: bool = False):
    """ a network client learns why it failed, as the local user interface: 'Type: text' with secret values
    '***' (leaks.error_text). S1 (only 'failed') is off by the user's decision 29.12. (KOORDINATION>CORE-205/206):
    the remote admin manages the whole station; transport security is the user's (TLS, VPN, SSH tunnel) """
    def run():
        try:
            return fnc()        # a command with a result (command(result=True)) needs it (K1: was dropped)
        except JobFailed:
            raise
        except Exception as ex:
            from core.ui_port.jobs import expected_refusal
            if expected_refusal(ex):
                # KOORDINATION (GCV-4 acceptance): a wanted refusal inside a handler (CommandRefused) is no fault -
                # the job runner logs it as INFO in one line, as JobFailed; the client gets the same text
                from core.ui_port.queries import _err_addresses_plain
                raise JobFailed(leaks.error_text(ex, plain=plain or _err_addresses_plain())) from None
            log_throttled(logger, logging.ERROR, ('ui_net_job', name), f"UI jobs: '{name}' failed: {ex!r}",
                          exc_info=True)
            from core.ui_port.queries import _err_addresses_plain
            raise JobFailed(leaks.error_text(ex, plain=plain or _err_addresses_plain())) from None
    return run


def _with_result(name: str, fnc, net: bool = False, gate=None, limit=None):
    """ the command's return value as plain data that fits into one wire message (JobFailed else); for a network
    client redacted (421: leaks.redact_result), with a granted reveal (S4) gate.out """
    def run():
        from core.ui_port.queries import _sized
        value = plain(fnc())
        if net:
            value = gate.out(value) if gate is not None else leaks.redact_result(value)
        try:
            return _sized(name, value, limit=limit)
        except JobFailed as ex:     # it ran: ok stays, result_lost says why (fern_gui.md §5.3 M1, TW-R77-2)
            raise ResultLost(str(ex)) from None
    return run


_origin = threading.local()


def current_origin() -> str:
    """ the origin of the command this job thread runs ('local', 'net'; '' outside a command). For what a command
        does with a value (cfg.set: the redact mark from the net, KOORDINATION>CORE-135), never for rights """
    return getattr(_origin, 'origin', '') or ''


def _as_origin(fnc, origin: str):
    def run():
        old = getattr(_origin, 'origin', '')
        _origin.origin = origin
        try:
            return fnc()
        finally:
            _origin.origin = old
    return run


def _as_actor(fnc, who: str):
    def run():
        with running(who):
            return fnc()
    return run


def _with_end(fnc, on_end, with_result: bool):
    """ call_async (fern_gui.md 5.2b): on_end(ok, error, result) from the job thread when the command ended, with
    the texts job_done gets; an exception of on_end is logged, never changes the job """
    def end(ok, error, result):
        try:
            on_end(ok, error, result)
        except Exception as ex:     # noqa: BLE001  the command ran; only its waiter is lost
            logger.error(f'UI commands: on_end failed: {ex!r}')

    def run():
        try:
            result = fnc()
        except ResultLost as ex:        # it ran: never 'failed', but the caller learns why there is no result
            end(True, lost_text(str(ex)), None)
            raise
        except JobFailed as ex:
            end(False, str(ex), None)
            raise
        except Exception as ex:
            end(False, f'{type(ex).__name__}: {ex}', None)
            raise
        end(True, '', result if with_result else None)
        return result
    # K2 (R68 review): dropped unrun at shutdown (JobRunner.stop) - its waiter gets its end now, as a query's does
    run.on_drop = lambda: end(False, 'not run (shutdown)', None)
    return run


def dispatch(core, origin: str, role: str, name: str, args=None, client: str = '', on_end=None,
             reveal: bool = False) -> int:
    """ queues the command on the core's JobRunner; job id (> 0). CommandRefused when it was not queued.
    on_end(ok, error, result): only for a client of this process (LocalClient.call_async), from the job thread.
    reveal (S4 secret_read, net admin, a command with result): the result unredacted but for leaks.NEVER_READ,
    audited, job_done with secret=True; refused by the gate (StepUpRequired, brake) before it is queued """
    try:
        rec = check_client(core, origin, role, client)
        cmd, args = check(origin, role, name, args, reveal=reveal, rec=rec)
        _step_up_gate(rec, origin, role, cmd, args)
        gate = _reveal_gate(rec, origin, role, cmd, args, reveal)
    except CommandRefused as ex:
        if origin == 'net':
            known = None
            try:
                known = registry(core).get(client)      # the login of a known client (account, peer)
            except Exception:       # noqa: BLE001  the line then has the id only
                known = None
            _audit_net(client, role, name, None, refused=str(ex), rec=known)
        raise
    jobs = getattr(core, 'ui_jobs', None)
    if jobs is None:
        raise CommandRefused(f'{name}: the core takes no commands (no job runner)')
    job_name = cmd.job_name(rec.id, args)
    if origin == 'net':
        refused = rec.take_rate()       # M5: commands cost rate like queries (no audit flood)
        if refused:
            _audit_net(rec.id, role, name, None, refused=refused, rec=rec)
            raise CommandRefused(f'{name}: {refused}')
        _audit_net(rec.id, role, name, args, rec=rec)
        # addresses in the error text: plain with a gate (standing or a granted reveal) or with the switch
        # gui.error_addresses_plain on (default; KOORDINATION>CORE-216, the user corrects SECURITY>CORE-162)
        fnc = _net_guard(job_name, lambda: cmd.call(core, rec.id, args), plain=gate is not None)
    else:
        fnc = lambda: cmd.call(core, rec.id, args)     # noqa: E731
    fnc = _as_actor(fnc, who_of(origin, role, getattr(rec, 'account', '') or ''))   # PRIO 96 9.4: who, audit
    fnc = _as_origin(fnc, origin)
    if cmd.result:
        from core.ui_port.queries import _limit_of
        fnc = _with_result(cmd.name, fnc, net=origin != 'local', gate=gate, limit=_limit_of(rec))
    if on_end is not None:
        fnc = _with_end(fnc, on_end, cmd.result)
    fnc.secret = gate is not None       # S4: job_done carries secret=True (never cached or logged by the client)
    plan = False                        # S4: the notice is decided before the job may run (CORE-73 SOLL 4)
    if origin != 'local' and cmd.local_only:
        from core.ui_port import net_admin
        plan = net_admin.plan_notice(cmd, args, rec)
    job_id = jobs.submit(job_name, fnc, slow=cmd.slow, tag=rec.id, lane=origin, with_result=cmd.result)
    if not job_id:
        raise CommandRefused(f'{name}: not queued (the same command still waits, queue full or shutdown)')
    if plan is not False:
        from core.ui_port import net_admin
        net_admin.after_dispatch(cmd, args, rec, plan)     # S4: the notices of a remote admin (SKIZZE §3)
    return job_id


# ---------------------------------------------------------------------------------------------- the commands
# First examples (S2 Auftrag 1); the window orders add theirs here, grouped by area.

ALARMS = ('dx', 'aprs_mail', 'pms_mail', 'pms_fwd', 'tracer', 'diesel')     # the bell: chan.bell_ack


CONN_CHANGED = 'the connection on this channel changed'      # P151: a uid given and another connection there


def _live_conn(core, ch_id: int, uid: str = '', what: str = '', gen: int = 0):
    """ the connection of the channel; uid / gen given (P151): only if it is that one - else JobFailed
    CONN_CHANGED and a WARNING (the command was meant for a connection that left the channel: twin repair, move,
    reconnect; gen tells a reconnect of the same pair from the first connection, core/ui_port/conn_gen.py) """
    conn = core.get_all_connections().get(ch_id)
    if conn is None:
        raise LookupError(f'no connection on channel {ch_id}')
    if uid or gen:
        from core.ui_port.conn_gen import gen as conn_gen
        now = str(getattr(conn, 'uid', '') or '')
        if (uid and now != str(uid)) or (gen and conn_gen(conn) != gen):
            from cfg.log_helpers import log_throttled, safe_text
            log_throttled(logger, logging.WARNING, ('ui_conn_changed', what, ch_id),
                          f"UI commands: {what or 'command'} for channel {ch_id} refused: meant for "
                          f"{safe_text(str(uid), 80)}, the channel holds {safe_text(now, 80)} now")
            raise JobFailed(f'{CONN_CHANGED} (channel {ch_id})')    # JobFailed: the reason reaches a net client
    return conn


def net_live_conn(core, client, ch_id: int, uid: str = '', what: str = '', gen: int = 0):
    """ _live_conn for the chan.* names of the net. R78 F5: from the net below admin the rights come first - an
    empty channel and a connection the client may not use give the same WRITE_DENIED (with its audit), so neither
    LookupError nor CONN_CHANGED tells a net operator which channels hold a connection. Admin and local: as
    _live_conn """
    from core.ui_port import net_chan
    rec = net_chan.client_rec(core, client)
    if net_chan.net_below_admin(rec):
        conn = core.get_all_connections().get(ch_id)
        if conn is None or net_chan.net_chan_refusal(core, rec, conn, ch_id):
            check_writable(core, client, conn, ch_id, what)     # audits and raises WRITE_DENIED
            raise JobFailed(f'{what}: {WRITE_DENIED}')          # fail closed if the rule said yes by now
    return _live_conn(core, ch_id, uid, what, gen)


# ------------------------------------------------- channel commands of a client below admin (SECURITY>CORE-86, R71)
# A client below admin (or of an unknown role: fail closed) writes to, sets or ends a connection only if its own
# account built it (built_by_client = owner_key, chan.connect / routing.l4_connect; R72: not one of another remote
# operator) or a station called us - never
# a service channel, never a connection on which we logged in with SYS (cli.sysop_priv) or still do (cli._sys_login)
# or the other station did here (cli._BaycomAuth_srv.is_auth); a local link only by the mark of its uplink end.
# Else it might use the sysop session of admin, a forward or a scheduler run, or stop or end them. Reading stays.
# The local GUI is admin: unchanged. Commands: chan.send, chan.linkholder, chan.cli_remote, chan.disconnect,
# chan.disconnect_all (skips the others), chan.set_rnr (the one of them reachable from the net below admin).
WRITE_DENIED = 'only admin: connection of admin/forward/sysop'
# the GUI shows a refusal of the core in its language: key of cfg/string_tab_remote for a known text (the text
# itself stays English and fixed, the GUI and tests look for it)
SEND_LIMIT_DENIED = 'send limit: too much at once from the remote GUI, wait a moment'    # PRIO 108 (net_chan)
REFUSAL_KEYS = {WRITE_DENIED: 'rcon_chan_write_denied', SEND_LIMIT_DENIED: 'rcon_chan_send_limit',
                'channel not readable': 'rcon_chan_not_readable'}     # net_chan.NOT_READABLE (G2, PRIO 108)
RETRY_MARK = 'retry_s='     # G3: '... (retry_s=N)' after SEND_LIMIT_DENIED; N = -1: never, shorten the text


def retry_s_of(error):
    """ G3: the seconds a refused send limit names ('(retry_s=N)'), None when there are none """
    text = str(error or '')
    i = text.rfind(RETRY_MARK)
    if i < 0:
        return None
    digits = text[i + len(RETRY_MARK):].split(')', 1)[0].strip()
    try:
        return int(digits)
    except ValueError:
        return None


def refusal_key(error) -> str:
    """ the string table key of a known refusal text in error (a JobFailed / job_done error), else '' """
    text = str(error or '')
    return next((key for known, key in REFUSAL_KEYS.items() if known in text), '')
_WRITE_AUDIT_EVERY_S = 60.0
_WRITE_THROTTLE = Throttle(_WRITE_AUDIT_EVERY_S)
_WRITE_THROTTLE_AUDIT = Throttle(_WRITE_AUDIT_EVERY_S)


def client_is_admin(core, client) -> bool:
    """ the calling client's role is admin (an unknown client: False) """
    try:
        rec = registry(core).get(client)
        return rec is not None and rank(rec.role) >= rank('admin')
    except Exception:       # noqa: BLE001  fail closed: no role known means below admin
        return False


def owner_key(core, client) -> str:
    """ R72 (SECURITY>CORE-91, KOORDINATION): who a connection built by a client below admin belongs to - its
    login account ('account:<BASE CALL>', the same after the remote GUI connects again and for every SSID of the
    login: net_chan.account_key, SECURITY>CORE-106 SOLL 1), else the client id ('client:<id>', a local client below
    admin has no account, an account that is no call owns only its own); '' for an unknown client (owns nothing) """
    try:
        rec = registry(core).get(client)
        if rec is None:
            return ''
        from core.ui_port.net_chan import account_key
        return account_key(getattr(rec, 'account', '')) or f'client:{rec.id}'
    except Exception:       # noqa: BLE001  fail closed: an unknown owner owns nothing
        return ''


def _built_by(conn, owner: str) -> bool:
    """ the connection carries the owner key of the caller (auto_login_gate.blocked(owner), KANN 2: not
    auto_login_off, which also has other setters) """
    who = getattr(conn, 'built_by_client', '')
    return isinstance(who, str) and isinstance(owner, str) and owner != '' and who == owner


def write_refusal(conn, ch_id, owner: str) -> str:
    """ '' if the client below admin with owner_key owner may use the connection, else why not (for the audit) """
    from cfg.constant import SERVICE_CH_START
    try:
        if not isinstance(ch_id, int) or ch_id >= SERVICE_CH_START:
            return 'service channel'
        cli = getattr(conn, 'cli', None)
        if getattr(cli, 'sysop_priv', False) is not False:
            return 'sysop login'
        if getattr(cli, '_sys_login', None) is not None:
            return 'sysop login running'
        if getattr(getattr(cli, '_BaycomAuth_srv', None), 'is_auth', False) is not False:
            return 'remote sysop login'         # the other station logged in with SYS here (SECURITY>CORE-89 SOLL 1)
        if _built_by(conn, owner):
            return ''
        from ax25.ax25_netrom.local_link import LocalLinkSession
        if isinstance(conn, LocalLinkSession):
            # both ends are ours (CORE-89 MUSS 1): the target end is 'incoming' for whoever built the link - free
            # only if the other end (the uplink) was built by a client below admin; no other end: closed
            wire = getattr(conn, '_wire', None)
            if wire is not None and _built_by(wire, owner):
                return ''
            return 'local link not built by this client'
        if getattr(conn, 'is_incoming_conn', False) is True:
            return ''
        return 'not built by this client'
    except Exception:       # noqa: BLE001  fail closed
        return 'check failed'


def check_writable(core, client, conn, ch_id, action: str, send_bytes: int = None):
    """ raises JobFailed(WRITE_DENIED) when a client below admin may not use conn; audit (throttled per client).
    From the net below admin (PRIO 108): the stricter rule of net_chan.net_chan_refusal, and the limits per
    account - every channel command is an action, send_bytes (chan.send) also takes from the byte bucket and
    the connection's send buffer """
    if client_is_admin(core, client):
        return
    rec = None
    try:
        rec = registry(core).get(client)
    except Exception:       # noqa: BLE001  the audit below gets no account then
        rec = None
    from core.ui_port import net_chan
    net = rec is None or rec.origin != 'local'
    if net:
        why = net_chan.net_chan_refusal(core, rec, conn, ch_id)
    else:
        why = write_refusal(conn, ch_id, owner_key(core, client))
    if not why:
        if net:
            _net_limits(core, client, conn, ch_id, action, send_bytes)
        return
    account = str(getattr(rec, 'account', '') or '')
    log_throttled(logger, logging.WARNING, ('chan_write_denied', str(client)),
                  f'UI port: {action} on channel {ch_id} refused for {client!r} ({why})',
                  throttle=_WRITE_THROTTLE)
    if _WRITE_THROTTLE_AUDIT.allow(('audit', str(client), action, ch_id))[0]:
        try:
            from core.security import get_security
            get_security().audit('gui', 'chan_write_denied', call=account, ip=str(getattr(rec, 'peer', '') or ''),
                                 command=action, channel=ch_id, reason=why)
        except Exception as ex:     # noqa: BLE001  the refusal stands without its audit line
            logger.warning(f'UI port: audit chan_write_denied failed: {ex!r}')
    raise JobFailed(f'{action}: {WRITE_DENIED}')


def _net_limits(core, client, conn, ch_id, action: str, send_bytes):
    """ PRIO 108 F4: actions per minute and the bytes of chan.send per account (net_chan); JobFailed when used up """
    from core.ui_port import net_chan
    key = owner_key(core, client) or f'client:{client}'
    if net_chan.take_action(key) and (send_bytes is None or net_chan.take_send(key, conn, int(send_bytes))):
        return
    log_throttled(logger, logging.WARNING, ('chan_send_limit', str(client)),
                  f'UI port: {action} on channel {ch_id} over the remote limit for {client!r}',
                  throttle=_WRITE_THROTTLE)
    wait = net_chan.retry_s(key, conn, None if send_bytes is None else int(send_bytes))
    raise JobFailed(f'{action}: {SEND_LIMIT_DENIED} ({RETRY_MARK}{wait})')


@command('alarm.reset', role='operator', local_only=False, args={'name': str})
def _alarm_reset(core, name):
    """ switches an alarm of the status bar off (the window's alarm button) """
    api = core.api
    setter = {'dx': api.set_dxAlarm, 'aprs_mail': api.set_aprsMailAlarm_PH, 'pms_mail': api.set_pmsMailAlarm,
              'pms_fwd': api.set_pmsFwdAlarm, 'tracer': api.set_tracerAlarm, 'diesel': api.set_diesel,
              # the bell goes off when no channel rings any more (chan.bell_ack: one channel heard)
              'bell': lambda _off: api.reset_noty_bell_PH()}.get(name)
    if setter is None:
        raise ValueError(f'unknown alarm {name!r}')
    setter(False)


@command('chan.bell_ack', role='operator', local_only=False, args={'ch_id': int})
def _chan_bell_ack(core, ch_id):
    """ the sysop heard the bell of a channel; the bell alarm goes off when no channel rings any more """
    conn = core.get_all_connections().get(ch_id)
    if conn is not None and conn.noty_bell:
        conn.noty_bell = False
        core.api.reset_noty_bell_PH()


@command('chan.set_rnr', role='operator', local_only=False, args={'ch_id': int, 'on': bool}, with_client=True)
def _chan_set_rnr(core, client, ch_id, on):
    """ receive not ready on a channel (the side frame's RNR switch); below admin only on its own or incoming
    connections (check_writable); from the net below admin the rights before the lookup (R78 F5) """
    conn = net_live_conn(core, client, ch_id, '', 'chan.set_rnr')
    check_writable(core, client, conn, ch_id, 'chan.set_rnr')
    if on:
        conn.set_RNR()
    else:
        conn.unset_RNR()
