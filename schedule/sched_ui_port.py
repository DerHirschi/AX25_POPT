"""
S2 facade of the scheduler for the main window (core/ui_port/REGISTRIEREN.md; GUI>KOORDINATION-294 Q12): the
status bar field 'Next: Beacon MD1XXX in 4 min' (gui/guiMain/frames/status_next.py) without a live planner.

    sched.next   snapshot, operator: {available, running, paused, eid, kind, title, next_due}
                 - available False: no planner (start-up, headless)
                 - running False: the planner does not tick (the GUI shows its warning)
                 - otherwise the next active run as schedule.plan_view.status_next() picks it (eid None: none);
                   next_due in epoch seconds, the GUI counts 'in 4 min' itself (the value does not change every
                   second) and translates the kind itself
                 - paused: every run is held (planner.pause_all, the emergency brake of the side frame)
    sched.pause_all(on)  command, operator: on True holds every run, False lets them go on (planner.pause_all /
                 resume_all as the side frame, by 'gui'); a refusal of the planner is JobFailed with its reason

The planner window (gui/planner/window.py, R63):
    sched.plan           query, operator: {available, running, generation, gui_refresh_s, history_max, entries}
                         - entries: planner.upcoming(200, include_disabled=True) (plain rows)
    sched.history(limit) query, operator, slow: the newest history records (1..5000)
    sched.trigger(eid)   command, operator: run an existing entry now (it may SEND, e.g. a beacon): only a known
                         eid, at most once per TRIGGER_GAP_S and eid, written to the security audit; an entry of
                         the kind CMD (shell command) only for an admin client
    sched.suspend(eid, until)  command, operator: leave out its runs until 'until' (epoch; 0 = until resume;
                         otherwise now .. now + 1 year)
    sched.resume(eid)    command, operator
    sched.set_options(options)  command, admin: the window's planner options - checked completely first (one bad
                         value: nothing changes), then planner_cfg set, saved and applied in one step; audited

operator: titles name calls. local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot

NONE = {'available': True, 'running': True, 'paused': False, 'eid': None, 'kind': '', 'title': '', 'next_due': None}


def _planner(core):
    get = getattr(core, 'get_scheduled_tasker', None)
    tasker = get() if callable(get) else None
    get_planner = getattr(tasker, 'get_planner', None)
    return get_planner() if callable(get_planner) else None


@snapshot('sched.next', role='operator', local_only=True)
def _next(core):
    """ the next planned run for the status bar: {available, running, paused, eid, kind, title, next_due} """
    from schedule.plan_view import filter_entries
    from schedule.planner import MODE_RUN
    planner = _planner(core)
    if planner is None:
        return dict(NONE, available=False, running=False)
    paused = _paused(planner)
    if hasattr(planner, 'is_ticking') and not planner.is_ticking():
        return dict(NONE, running=False, paused=paused)
    for e in filter_entries(planner.upcoming(20), 'all', False):
        if e.get('mode') != MODE_RUN or e.get('next_due') is None or e.get('suspended_until') is not None:
            continue
        return dict(NONE, paused=paused, eid=str(e['eid']), kind=str(e.get('kind', '')), title=str(e.get('title') or e['eid']),
                    next_due=float(e['next_due']))
    return dict(NONE, paused=paused)


def _paused(planner) -> bool:
    is_paused = getattr(planner, 'is_paused_all', None)
    return bool(is_paused()) if callable(is_paused) else False


BY = 'gui'          # as the side frame (gui/guiMain/frames/side_global.py): a local window may resume


@command('sched.pause_all', role='operator', args={'on': bool}, local_only=True)
def _pause_all(core, on):
    """ hold every run (on True) or let them go on (False), as the planner switch of the side frame """
    planner = _planner(core)
    if planner is None:
        raise JobFailed('sched_no_planner: the scheduler is not running')
    ok, reason = (planner.pause_all if on else planner.resume_all)(by=BY)
    if not ok:
        raise JobFailed(f'sched_pause_refused: {reason}')
    snaps = getattr(core, 'ui_snapshots', None)
    if snaps is not None:
        snaps.mark_dirty('sched.next')


# ------------------------------------------------------------ planner window (R63)
import threading                                   # noqa: E402
import time                                        # noqa: E402

PLAN_N = 200                # rows of the window's upcoming table (as before: upcoming(200, include_disabled=True))
HISTORY_MAX = 5000          # cfg/planner_cfg.LIMITS['history_max']
EID_MAX = 128
TRIGGER_GAP_S = 30.0        # one 'run now' per entry within this time (it may send)
_trigger_lock = threading.Lock()
_triggered = {}             # eid -> monotonic time of the last accepted trigger


def _plain(value):
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(v) for v in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


@query('sched.plan', role='operator', local_only=True, args={})
def _plan(core):
    """ the planner window's table: {available, running, generation, gui_refresh_s, history_max, entries} """
    planner = _planner(core)
    if planner is None:
        return {'available': False, 'running': False, 'generation': None, 'gui_refresh_s': 1, 'history_max': 0,
                'entries': []}
    cfg = planner.cfg()
    running = bool(planner.is_ticking()) if hasattr(planner, 'is_ticking') else True
    return {'available': True, 'running': running, 'generation': planner.generation(),
            'gui_refresh_s': cfg.get('gui_refresh_s', 1), 'history_max': cfg.get('history_max', 0),
            'entries': _plain(planner.upcoming(PLAN_N, include_disabled=True, now=time.time()))}


@query('sched.history', role='operator', local_only=True, args={'limit': int}, slow=True)    # up to 5000 rows
def _history(core, limit):
    """ the newest history records of the planner (limit 1..5000), [] without a planner """
    if not 1 <= limit <= HISTORY_MAX:
        raise ValueError(f'limit: 1..{HISTORY_MAX}')
    planner = _planner(core)
    return _plain(planner.history(limit)) if planner is not None else []


def _entry_of(core, eid):
    if not eid or len(eid) > EID_MAX:
        raise JobFailed(f'sched_bad_eid: 1..{EID_MAX} characters')
    planner = _planner(core)
    if planner is None:
        raise JobFailed('sched_no_planner: the scheduler is not running')
    entry = planner.entry(eid)
    if entry is None:
        raise JobFailed('sched_unknown_eid: no such entry')
    return planner, entry


def _refused(what, ok_reason):
    ok, reason = ok_reason
    if not ok:
        raise JobFailed(f'{what}: {reason}')


def _audit(action, **detail):
    try:
        from core.security import get_security
        get_security().audit('sched', action, by=BY, **detail)
    except Exception as ex:     # noqa: a failing audit is logged, it does not stop the command
        from cfg.logger_config import logger
        logger.error(f'Sched: audit {action}: {ex!r}')


KIND_CMD = 'CMD'            # schedule/planner.KIND_CMD: a shell command of the planner - 'run now' only for admin
# SECURITY>CORE-85 KANN 1 (KOORDINATION R71): a forward entry builds an outgoing connection with a CLI that may send
# the stored SYS password (auto login) - 'run now' only for admin too (the run is queued: no auto_login_gate there)
KIND_FWD = 'FWD'            # schedule/planner.KIND_FWD
ADMIN_ONLY_KINDS = (KIND_CMD, KIND_FWD)
SUSPEND_MAX_S = 366 * 86400  # 'until' at most a year ahead (0 = until resumed)


def _is_admin(core, client) -> bool:
    from core.ui_port.clients import registry
    from core.ui_port.commands import role_rank
    rec = registry(core).get(client) if client else None
    return rec is not None and role_rank(rec.role) >= role_rank('admin')


@command('sched.trigger', role='operator', args={'eid': str}, local_only=True, with_client=True)
def _trigger(core, eid, client=''):
    """ run an existing planner entry now (through its gate; it may send) - once per TRIGGER_GAP_S and entry; an
    entry of the kind CMD (shell command) or FWD (outgoing connection, auto login) only for an admin client """
    planner, entry = _entry_of(core, eid)
    if str(entry.get('kind', '')) in ADMIN_ONLY_KINDS and not _is_admin(core, client):
        raise JobFailed('sched_trigger_admin: a command or forward entry runs at once only for an admin')
    now = time.monotonic()
    with _trigger_lock:
        last = _triggered.get(eid)
        if last is not None and now - last < TRIGGER_GAP_S:
            raise JobFailed(f'sched_trigger_wait: again in {int(TRIGGER_GAP_S - (now - last)) + 1} s')
        _triggered[eid] = now
        for old in [k for k, t in _triggered.items() if now - t >= TRIGGER_GAP_S]:
            _triggered.pop(old, None)
    _audit('trigger', eid=eid, kind=str(entry.get('kind', '')))
    _refused('sched_trigger_refused', planner.trigger_now(eid, BY))


@command('sched.suspend', role='operator', args={'eid': str, 'until': (float, 0.0)}, local_only=True)
def _suspend(core, eid, until):
    """ leave out the runs of an entry until 'until' (epoch seconds; 0 = until resumed) """
    until = float(until)
    now = time.time()
    if until and not now <= until <= now + SUSPEND_MAX_S:
        raise JobFailed('sched_bad_until: 0 or a time from now to one year ahead')
    planner, _entry = _entry_of(core, eid)
    _refused('sched_suspend_refused', planner.suspend(eid, until or None, BY))


@command('sched.resume', role='operator', args={'eid': str}, local_only=True)
def _resume(core, eid):
    """ let the runs of a suspended entry go on """
    planner, _entry = _entry_of(core, eid)
    _refused('sched_resume_refused', planner.resume(eid, BY))


SWITCHES_AUDIT = ('cmd_enabled', 'history_file', 'log_skips', 'status_next')     # old and new in the audit


def check_options(options) -> list:
    """ what is wrong with the planner options of the window ([] = all right): only known keys, exact types,
    numbers within the limits of cfg/planner_cfg.py """
    from cfg.planner_cfg import LIMITS
    from schedule.plan_view import OPTION_SWITCHES
    if not isinstance(options, dict):
        return ['options: a dict']
    bools = set(OPTION_SWITCHES) | {'catchup'}
    nums = ('history_file_max_kb', 'catchup_max_min', 'history_max', 'burst_spread_s', 'gui_refresh_s')
    bad = [f'{k}: unknown' for k in options if k not in bools and k not in nums]
    bad += [f'{k}: true/false' for k in bools if k in options and not isinstance(options[k], bool)]
    for k in nums:
        if k not in options:
            continue
        v, (low, high) = options[k], LIMITS[k]
        if not isinstance(v, int) or isinstance(v, bool) or not low <= v <= high:
            bad.append(f'{k}: {low}..{high}')
    return bad


@command('sched.set_options', role='admin', args={'options': dict}, local_only=True)
def _set_options(core, options):
    """ the planner options of the window: checked first (one bad value: nothing changes), then planner_cfg set,
    saved and applied at once (planner, history file) """
    bad = check_options(options)
    if bad:
        raise JobFailed('sched_bad_options: ' + ', '.join(bad))
    from cfg.popt_config import POPT_CFG
    from schedule.plan_view import cfg_with_options
    old = POPT_CFG.get_planner_cfg() or {}
    new = cfg_with_options(old, options)
    POPT_CFG.set_planner_cfg(new)
    POPT_CFG.request_save()
    get = getattr(core, 'get_scheduled_tasker', None)
    tasker = get() if callable(get) else None
    if hasattr(tasker, 'apply_planner_cfg'):
        tasker.apply_planner_cfg()
    # the switches old -> new (SECURITY>PLAN-WIZARD-2: cmd_enabled frees the planner's shell commands); no secrets
    from cfg.planner_cfg import normalize_planner_cfg
    was = normalize_planner_cfg(old)                # a missing key: its default, as the planner sees it
    switches = {f'{k}_old': bool(was.get(k)) for k in SWITCHES_AUDIT}
    switches.update({f'{k}_new': bool(new.get(k)) for k in SWITCHES_AUDIT})
    _audit('set_options', keys=','.join(sorted(options)), **switches)
