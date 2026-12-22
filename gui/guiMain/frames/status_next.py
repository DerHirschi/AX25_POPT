"""Lower status bar: field 'Next: Beacon MD1XXX in 4 min' (PRIO 69 S4e, DEV-Scheduler; off by default). Tk-free.

The text comes from schedule.plan_view.status_next(planner, now, tab) - one short copy under the planner's own
lock, no core lock. Shown only with planner_cfg['status_next'] (asked of DEV-Config; until then missing = off).
The bar shows at most MAX_CHARS characters (the main frame must not grow at 1280x720); the full text goes into
the tooltip. A click opens the planner window at the entry (planner_win.show_entry(eid)).
"""
MAX_CHARS = 32
ELLIPSIS = '…'


def enabled(planner_cfg) -> bool:
    return bool((planner_cfg or {}).get('status_next', False))


def shorten(text: str, limit: int = MAX_CHARS) -> str:
    text = str(text or '')
    return text if len(text) <= limit else text[:max(1, limit - 1)].rstrip() + ELLIPSIS


def planner_of(popt_handler):
    """ the planner of the core, or None (start-up, headless tests) """
    tasker = getattr(popt_handler, 'get_scheduled_tasker', lambda: None)() if popt_handler is not None else None
    get = getattr(tasker, 'get_planner', None)
    return get() if callable(get) else None


def next_text(popt_handler, planner_cfg, tab, now=None, status_next=None):
    """ (shown, full, eid): ('', '', None) when off or nothing is planned """
    if not enabled(planner_cfg):
        return '', '', None
    if status_next is None:
        from schedule.plan_view import status_next
    full, eid = status_next(planner_of(popt_handler), now, tab)
    full = str(full or '')
    return shorten(full), full, eid
