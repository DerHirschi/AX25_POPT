"""Lower status bar: field 'Next: Beacon MD1XXX in 4 min' (PRIO 69 S4e, DEV-Scheduler; off by default). Tk-free.

S2 (KOORDINATION>GUI-177): the text from DEV-Scheduler's snapshot sched.next (schedule/sched_ui_port.py:
available, running, eid, kind, title, next_due) - the same pick as schedule.plan_view.status_next(), the 'in 4 min'
counted here from next_due. Shown only with planner_cfg['status_next'] (asked of DEV-Config; until then missing =
off). The bar shows at most MAX_CHARS characters (the main frame must not grow at 1280x720); the full text goes
into the tooltip. A click opens the planner window at the entry (planner_win.show_entry(eid)).
"""
import time

MAX_CHARS = 32
ELLIPSIS = '…'


def enabled(planner_cfg) -> bool:
    return bool((planner_cfg or {}).get('status_next', False))


def shorten(text: str, limit: int = MAX_CHARS) -> str:
    text = str(text or '')
    return text if len(text) <= limit else text[:max(1, limit - 1)].rstrip() + ELLIPSIS


def status_text(snap, tab, now=None) -> tuple:
    """ (text, eid) from the snapshot sched.next, as plan_view.status_next(): the next active run, the hint
        'planner not running', or ('', None) - also without a snapshot or planner (start-up, headless) """
    if not snap or not snap.get('available'):
        return '', None
    if not snap.get('running'):
        return '⚠ ' + tab('pl_sb_not_running'), None
    eid, due = snap.get('eid'), snap.get('next_due')
    if eid is None or due is None:
        return '', None
    from schedule.plan_view import fmt_in, kind_text
    now = time.time() if now is None else now
    what = f"{kind_text(str(snap.get('kind') or ''), tab)} {snap.get('title') or eid}"
    return tab('pl_sb_next').format(what=what, t=fmt_in(float(due) - now, tab)), str(eid)


def next_text(snap, planner_cfg, tab, now=None):
    """ (shown, full, eid): ('', '', None) when off or nothing is planned; snap: sched.next (asked only when on) """
    if not enabled(planner_cfg):
        return '', '', None
    full, eid = status_text(snap() if callable(snap) else snap, tab, now)
    full = str(full or '')
    return shorten(full), full, eid
