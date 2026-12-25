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

operator: titles name calls. local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import snapshot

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
