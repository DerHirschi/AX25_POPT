""" Block A (KOORDINATION>BBS-44, planung/BBS/PLAN_BBS_AUSBAU.md A, variant 1): time windows per forward partner.

Per partner (pms_cfg['fwd_bbs_cfg'][CALL]), each in the window format of the scheduler (schedule/popt_sched.py
is_active, automation.rules.in_window):

    conn_window  calls to the partner: outside no outgoing connect for any reason (queue, beacon, schedule)
    pn_window    personal mail: outside it is neither offered nor taken into the next queue
    bl_window    bulletins: the same

    {'window_from': 'HH:MM', 'window_to': 'HH:MM', 'window_days': [0..6]}   (0 = Monday)

'window_from'/'window_to' empty = always (user decision A-F1: default always). from > to runs over midnight; the
part after midnight belongs to the day the window started. from == to = the whole day (of the listed days).
Outside a window mails stay in the queue (no flag), the forward state shows 'waiting for window'. A partner that
calls us is always served; only the types outside their window are not offered (plan A, 'Verhalten').
Local time like the scheduler. No Tk, no DB.
"""
import datetime
import time

from automation.rules import in_window, parse_hhmm

KEYS = ('conn_window', 'pn_window', 'bl_window')
TYPE_KEY = {'P': 'pn_window', 'B': 'bl_window'}
OLD_WARN_H = 24                 # plan A risk: a mail waiting longer than this for its window is warned about
_SEARCH_DAYS = 8


def new_window() -> dict:
    return {'window_from': '', 'window_to': '', 'window_days': []}


def norm(raw) -> tuple:
    """ -> (window, error key or ''). Accepts the dict (also days as str); a bad window gives the error and
        new_window() (= always), so the caller keeps the old value. """
    if not raw:
        return new_window(), ''
    if not isinstance(raw, dict):
        return new_window(), 'bbs_err_window'
    start = str(raw.get('window_from', '') or '').strip()
    end = str(raw.get('window_to', '') or '').strip()
    if not start and not end:
        days = _days(raw.get('window_days'))
        if days is None:
            return new_window(), 'bbs_err_window_days'
        return dict(new_window(), window_days=days) if days else new_window(), ''
    a, b = parse_hhmm(start), parse_hhmm(end)
    if a is None or b is None:
        return new_window(), 'bbs_err_window'
    days = _days(raw.get('window_days'))
    if days is None:
        return new_window(), 'bbs_err_window_days'
    return {'window_from': f'{a // 60:02d}:{a % 60:02d}', 'window_to': f'{b // 60:02d}:{b % 60:02d}',
            'window_days': days}, ''


def _days(raw):
    """ sorted unique 0..6, [] = every day, None if an entry is bad """
    out = set()
    for day in raw or ():
        try:
            num = int(day)
        except (TypeError, ValueError):
            return None
        if not 0 <= num <= 6:
            return None
        out.add(num)
    return sorted(out) if len(out) < 7 else []


def is_always(win) -> bool:
    win = win or {}
    return not (win.get('window_from') and win.get('window_to')) and not win.get('window_days')


def is_open(win, now=None) -> bool:
    """ True if `now` (epoch seconds, default time.time()) lies in the window; a bad window counts as always so a
        broken config never stops the forward for good (the check in the settings refuses it). """
    win, err = norm(win)
    if err or is_always(win):
        return True
    now_dt = datetime.datetime.fromtimestamp(time.time() if now is None else now)
    if not win['window_from']:              # days only: the whole listed days
        return now_dt.weekday() in win['window_days']
    return in_window(now_dt, win['window_from'], win['window_to'], win['window_days'] or None)


def next_open(win, now=None):
    """ None if open now, else the epoch second the window opens next (within 8 days), float('inf') if never """
    now = time.time() if now is None else now
    if is_open(win, now):
        return None
    win, _err = norm(win)
    now_dt = datetime.datetime.fromtimestamp(now)
    start = parse_hhmm(win['window_from']) if win['window_from'] else 0
    day0 = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    for n in range(_SEARCH_DAYS):
        day = day0 + datetime.timedelta(days=n)
        cand = (day + datetime.timedelta(minutes=start)).timestamp()
        if cand > now and is_open(win, cand):
            return cand
    return float('inf')


def partner_windows(fwd_cfg: dict) -> dict:
    """ {key: window} of one partner config, missing keys = always """
    return {key: norm((fwd_cfg or {}).get(key))[0] for key in KEYS}


def type_open(fwd_cfg: dict, typ: str, now=None) -> bool:
    """ mail type 'P' / 'B' may be offered to this partner now """
    key = TYPE_KEY.get(str(typ or '').upper())
    return True if key is None else is_open((fwd_cfg or {}).get(key), now)


def conn_open(fwd_cfg: dict, now=None) -> bool:
    return is_open((fwd_cfg or {}).get('conn_window'), now)


def state(fwd_cfg: dict, now=None) -> dict:
    """ for the forward state / GUI: {key: None (open) or epoch of the next opening} """
    return {key: next_open((fwd_cfg or {}).get(key), now) for key in KEYS}


def with_conn_window(sched_cfg: dict, fwd_cfg: dict) -> dict:
    """ The partner's forward schedule (scheduler_cfg) with its call window, so a scheduled run outside it is
        skipped (PoPTSchedule.is_active). A copy; the stored config is not changed. The call window wins over a
        window the schedule had (it is the hard limit 'no call outside'). """
    out = dict(sched_cfg or {})
    win = norm((fwd_cfg or {}).get('conn_window'))[0]
    if is_always(win):
        return out
    if not win['window_from']:              # days only: the whole day
        win = dict(win, window_from='00:00', window_to='00:00')
    out.update(win)
    return out


def text(win) -> str:
    """ short display '22:00-06:00 MO,DI' with the day names of fnc.str_fnc (German like the scheduler);
        '' = always """
    win, _err = norm(win)
    if is_always(win):
        return ''
    names = ('MO', 'DI', 'MI', 'DO', 'FR', 'SA', 'SO')
    days = ','.join(names[d] for d in win['window_days'])
    span = f"{win['window_from']}-{win['window_to']}" if win['window_from'] else ''
    return ' '.join(x for x in (span, days) if x)
