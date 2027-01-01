"""
Tk-free parts of the tab 'Route check' (core/routing/route_check.py): state texts and colour
tags of a way (destination / neighbour), the 'until' time of a lock, a probation or a pending
verification, and the limits collected from the widgets.

States of the core: ok, suspect, dead, probation (+ manual locks from check.blocked).
`get` is the string-table lookup of the window (key -> text).
"""
from __future__ import annotations
import time

from core.routing.config import CHECK_LIMITS
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

SWITCHES = ('passive', 'on_demand', 'cyclic', 'alternatives', 'effect', 'history')
# recheck_min comes with the DEV-NetRom core aed52a32: only shown where the core knows the key
LIMITS = tuple(k for k in ('min_gap', 'cyclic_gap', 'per_dest', 'bytes_hour', 'timeout', 'fail_count', 'fail_window',
                           'recheck_min', 'ok_count', 'max_block', 'keep_days') if k in CHECK_LIMITS)
# lock and probation (only with effect): switches and limits of their own frame
LOCK_SWITCHES = ('verify', 'backoff')
LOCK_LIMITS = ('probation_factor', 'probation_step', 'backoff_max')
STATE_TAG = {'ok': 'up', 'suspect': 'wait', 'dead': 'down', 'probation': 'probation', 'manual': 'static'}


def state_tag(pair: dict) -> str:
    """Colour tag of a row; an unknown state of a newer core is shown as a warning."""
    return STATE_TAG['manual'] if pair.get('manual') else STATE_TAG.get(pair.get('state'), 'wait')


def fmt_until(ts: float, now: float | None = None) -> str:
    """HH:MM, with the date when it is not today (backoff locks can last days)."""
    if not ts:
        return ''
    now = time.time() if now is None else now
    local, today = time.localtime(ts), time.localtime(now)
    if local[:3] == today[:3]:
        return time.strftime('%H:%M', local)
    return date_fmt.strftime('%d.%m. %H:%M', local)


def probation_end(pair: dict, step_min: int) -> float:
    """End of the whole probation: the factor halves at every step_until, at 1 it is over
    (x4 -> x2 -> ok); so after the running step come the steps of the halved factors > 1."""
    end = float(pair.get('step_until') or 0.0)
    if not end:
        return 0.0
    factor = int(pair.get('factor') or 0) // 2
    while factor > 1:
        end += 60 * int(step_min)
        factor //= 2
    return end


def verify_due(check: dict) -> dict:
    """{(dest, nbr): due} of the suspects with a planned verification."""
    return {(v['dest'], v['nbr']): v.get('due', 0.0) for v in check.get('verify', [])}


def until_of(pair: dict, check: dict, due: dict | None = None) -> float:
    """Time of the column 'until': lock end, end of probation or the planned verification."""
    state = pair.get('state')
    if pair.get('manual'):
        return 0.0
    if state == 'dead':                 # effect off ('dead, ignored'): nothing is locked
        return float(pair.get('until') or 0.0) if pair.get('blocked') else 0.0
    if state == 'probation':
        return probation_end(pair, (check.get('cfg') or {}).get('probation_step', CHECK_LIMITS['probation_step'][0]))
    if state == 'suspect':
        due = verify_due(check) if due is None else due
        return float(due.get((pair['dest'], pair['nbr']), 0.0))
    return 0.0


def state_text(get, pair: dict, check: dict | None = None, now: float | None = None) -> str:
    """'tot, ignoriert' (effect off: display only), 'gesperrt bis 14:20 (2×)', 'Bewährung ×4 bis
    14:40', 'Verdacht, Nachprüfung 14:05'."""
    check = check or {}
    if pair.get('manual'):
        return get('rt_check_manual')
    state = pair.get('state')
    until = fmt_until(until_of(pair, check), now)
    if state == 'dead':
        if not pair.get('blocked'):
            return get('rt_check_dead_ignored')
        text = get('rt_check_dead_until').format(time=until) if until else get('rt_check_dead_blocked')
        level = int(pair.get('level') or 0)
        return f'{text} ({2 ** level}×)' if level > 0 else text
    if state == 'probation':
        factor = int(pair.get('factor') or 0)
        if until:
            return get('rt_check_probation_until').format(factor=factor, time=until)
        return get('rt_check_probation')
    if state == 'suspect' and until:
        return get('rt_check_suspect_verify').format(time=until)
    if state in ('ok', 'suspect'):
        return get(f'rt_check_{state}')
    return str(state or '-')


def collect_limits(values: dict, keys) -> tuple[dict, str]:
    """Raw spinbox texts -> ({key: int}, '') or ({}, first bad key) against CHECK_LIMITS."""
    result = {}
    for key in keys:
        _default, low, high = CHECK_LIMITS[key]
        try:
            number = int(str(values.get(key, '')).strip())
        except ValueError:
            return {}, key
        if not low <= number <= high:
            return {}, key
        result[key] = number
    return result, ''


def recheck_text(check: dict, s) -> str:
    """'effective: n min (automatic)' from snapshot['check']; '' if the core has no recheck_gap."""
    gap = check.get('recheck_gap')
    if gap is None:
        return ''
    try:
        minutes = max(0, round(float(gap) / 60))
    except (TypeError, ValueError):
        return ''
    auto = not (check.get('cfg') or {}).get('recheck_min')
    return s('rt_check_recheck_eff').format(minutes) + (' ' + s('rt_check_recheck_auto') if auto else '')


# ---- NETROM-119: filter of the list of ways, lock log lines ----------------------------------------------------
FILTERS = ('all', 'no_ok', 'locked')
FILTER_DEFAULT = 'no_ok'
FILTER_CFG_KEY = 'gui_rt_check_filter'      # gui_main_parm, kept over restarts


def norm_filter(value) -> str:
    return value if value in FILTERS else FILTER_DEFAULT


def pair_shown(pair: dict, mode: str) -> bool:
    """all: every row; no_ok: not ok (a manual lock always); locked: manual, dead, blocked or probation"""
    if mode == 'all' or pair.get('manual'):
        return True
    state = pair.get('state')
    if mode == 'locked':
        return state in ('dead', 'probation') or bool(pair.get('blocked'))
    return state != 'ok'


def lock_line(get, entry: dict) -> str:
    """one lock log line, reason in the GUI language (rt_lockwhy_<key>), unknown keys: the English text"""
    from core.routing.lock_log import fmt_line, why_text
    key = f"rt_lockwhy_{entry.get('w', '')}"
    text = get(key) if entry.get('w') not in ('', 'other') else ''
    if text and text != key:
        args = entry.get('a')
        try:
            text = text.format(**{'n': '', 'w': '', **(args if isinstance(args, dict) else {})})
        except (KeyError, IndexError, ValueError, TypeError):
            text = ''
    else:
        text = ''
    return fmt_line(entry, text or why_text(entry))
