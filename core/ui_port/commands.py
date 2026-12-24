"""
S2 (Fern-GUI, M3): the one table of commands a user interface may send to the core, and dispatch().

    @command('chan.set_rnr', role='operator', args={'ch_id': int, 'on': bool})
    def _set_rnr(core, ch_id, on): ...

    job_id = dispatch(core, origin='local', role='admin', name='chan.set_rnr', args={'ch_id': 3, 'on': True},
                      client='gui1')

Rules:
  * Every command is in COMMANDS: name, argument check, lowest role (viewer < operator < admin), short or long
    (slow: the worker thread), local_only (never from the network).
  * dispatch() refuses (CommandRefused) an unknown name, a role too low, a local_only command from 'net', and every
    failed argument check - before anything runs. origin is 'local' only for the LocalClient in the same process;
    a network client is always 'net', also over 127.0.0.1.
  * The command never runs in the caller's thread: always through the core's JobRunner (core tasker round or worker
    thread). The job name carries the client ('gui1:chan.set_rnr'), so one client does not block another; the
    result is the event job_done(name, ok, error, id, tag=client), sent only to that client's subscription.
  * A command gets plain arguments and returns nothing to the caller: no live object ever goes back.

Tk-free, standard library only (Python >= 3.8).
"""
from core.ui_port.plain import plain

ROLES = ('viewer', 'operator', 'admin')
ORIGINS = ('local', 'net')
_REQUIRED = object()


class CommandRefused(ValueError):
    """ the command was not queued: unknown, role, origin, arguments, or the job queue refused it """


def role_rank(role) -> int:
    try:
        return ROLES.index(str(role))
    except ValueError:
        raise CommandRefused(f'unknown role {role!r}') from None


class Command:
    __slots__ = ('name', 'fnc', 'role', 'slow', 'local_only', 'args', 'doc')

    def __init__(self, name, fnc, role, slow, local_only, args, doc=''):
        self.name, self.fnc, self.role, self.slow, self.local_only = name, fnc, role, bool(slow), bool(local_only)
        self.args = dict(args or {})        # name -> type | (type, default)
        self.doc = doc

    def check_args(self, args) -> dict:
        """ plain, known, complete and of the right type - else CommandRefused """
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise CommandRefused(f"{self.name}: arguments must be a dict")
        try:
            args = plain(args)
        except TypeError as ex:
            raise CommandRefused(f"{self.name}: {ex}") from None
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
            if typ is float and isinstance(value, int) and not isinstance(value, bool):
                value = float(value)
            if not isinstance(value, typ) or (typ is int and isinstance(value, bool)):
                raise CommandRefused(f"{self.name}: argument '{arg}' must be {typ.__name__}")
            out[arg] = value
        return out


COMMANDS = {}


def command(name: str, role: str = 'operator', slow: bool = False, local_only: bool = False, args=None):
    """ registers fnc(core, **args) as command name """
    role_rank(role)

    def deco(fnc):
        if name in COMMANDS:
            raise ValueError(f'command {name!r} registered twice')
        COMMANDS[name] = Command(name, fnc, role, slow, local_only, args, (fnc.__doc__ or '').strip())
        return fnc
    return deco


def check(origin: str, role: str, name: str, args=None) -> tuple:
    """ (Command, checked args) or CommandRefused - nothing runs """
    if origin not in ORIGINS:
        raise CommandRefused(f'unknown origin {origin!r}')
    cmd = COMMANDS.get(name)
    if cmd is None:
        raise CommandRefused(f'unknown command {name!r}')
    if role_rank(role) < role_rank(cmd.role):
        raise CommandRefused(f"{name}: needs role '{cmd.role}'")
    if cmd.local_only and origin != 'local':
        raise CommandRefused(f'{name}: only from the local user interface')
    return cmd, cmd.check_args(args)


def dispatch(core, origin: str, role: str, name: str, args=None, client: str = 'gui') -> int:
    """ queues the command on the core's JobRunner; job id (> 0). CommandRefused when it was not queued """
    cmd, args = check(origin, role, name, args)
    jobs = getattr(core, 'ui_jobs', None)
    if jobs is None:
        raise CommandRefused(f'{name}: the core takes no commands (no job runner)')
    client = str(client)
    job_id = jobs.submit(f'{client}:{name}', lambda: cmd.fnc(core, **args), slow=cmd.slow, tag=client)
    if not job_id:
        raise CommandRefused(f'{name}: not queued (the same command still waits, queue full or shutdown)')
    return job_id


# ---------------------------------------------------------------------------------------------- the commands
# First examples (S2 Auftrag 1); the window orders add theirs here, grouped by area.

ALARMS = ('dx', 'aprs_mail', 'pms_mail', 'pms_fwd', 'tracer', 'diesel')     # the bell: chan.bell_ack


def _live_conn(core, ch_id: int):
    conn = core.get_all_connections().get(ch_id)
    if conn is None:
        raise LookupError(f'no connection on channel {ch_id}')
    return conn


@command('alarm.reset', role='operator', args={'name': str})
def _alarm_reset(core, name):
    """ switches an alarm of the status bar off (the window's alarm button) """
    api = core.api
    setter = {'dx': api.set_dxAlarm, 'aprs_mail': api.set_aprsMailAlarm_PH, 'pms_mail': api.set_pmsMailAlarm,
              'pms_fwd': api.set_pmsFwdAlarm, 'tracer': api.set_tracerAlarm, 'diesel': api.set_diesel}.get(name)
    if setter is None:
        raise ValueError(f'unknown alarm {name!r}')
    setter(False)


@command('chan.bell_ack', role='operator', args={'ch_id': int})
def _chan_bell_ack(core, ch_id):
    """ the sysop heard the bell of a channel; the bell alarm goes off when no channel rings any more """
    conn = core.get_all_connections().get(ch_id)
    if conn is not None and conn.noty_bell:
        conn.noty_bell = False
        core.api.reset_noty_bell_PH()


@command('chan.set_rnr', role='operator', args={'ch_id': int, 'on': bool})
def _chan_set_rnr(core, ch_id, on):
    """ receive not ready on a channel (the side frame's RNR switch) """
    conn = _live_conn(core, ch_id)
    if on:
        conn.set_RNR()
    else:
        conn.unset_RNR()
