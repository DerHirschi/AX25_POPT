"""
S2 facade of the scheduler for the main window (core/ui_port/REGISTRIEREN.md; GUI>KOORDINATION-294 Q12): the
status bar field 'Next: Beacon MD1XXX in 4 min' (gui/guiMain/frames/status_next.py) without a live planner.

    sched.next   snapshot, operator: {available, running, eid, kind, title, next_due}
                 - available False: no planner (start-up, headless)
                 - running False: the planner does not tick (the GUI shows its warning)
                 - otherwise the next active run as schedule.plan_view.status_next() picks it (eid None: none);
                   next_due in epoch seconds, the GUI counts 'in 4 min' itself (the value does not change every
                   second) and translates the kind itself

operator: titles name calls. local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
from core.ui_port.queries import snapshot

NONE = {'available': True, 'running': True, 'eid': None, 'kind': '', 'title': '', 'next_due': None}


def _planner(core):
    get = getattr(core, 'get_scheduled_tasker', None)
    tasker = get() if callable(get) else None
    get_planner = getattr(tasker, 'get_planner', None)
    return get_planner() if callable(get_planner) else None


@snapshot('sched.next', role='operator', local_only=True)
def _next(core):
    """ the next planned run for the status bar: {available, running, eid, kind, title, next_due} """
    from schedule.plan_view import filter_entries
    from schedule.planner import MODE_RUN
    planner = _planner(core)
    if planner is None:
        return dict(NONE, available=False, running=False)
    if hasattr(planner, 'is_ticking') and not planner.is_ticking():
        return dict(NONE, running=False)
    for e in filter_entries(planner.upcoming(20), 'all', False):
        if e.get('mode') != MODE_RUN or e.get('next_due') is None or e.get('suspended_until') is not None:
            continue
        return dict(NONE, eid=str(e['eid']), kind=str(e.get('kind', '')), title=str(e.get('title') or e['eid']),
                    next_due=float(e['next_due']))
    return dict(NONE)
