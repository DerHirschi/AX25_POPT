"""
PRIO 158 view "Reachability" of one forward partner (bbs_forward.md 3.25, SECURITY>BBS-98): the Tk-free model of
the dialog (DEV-GUI builds the mask, KOORDINATION>BBS-262 c). It reads the answer of bbs.reach_profile(call, way)
and gives the grid weekday x hour, the texts and the arguments of the two actions:

    bbs.reach_apply(call, suggestion)    the CURRENT suggestion taken over (the core computes it anew and checks the
                                         key; the client never sends a window) -> [ok, reason]
    bbs.reach_decline(call, suggestion)  the suggestion quiet for 91 days -> bool

The answer comes over the line (remote GUI): clean() takes only the documented form and drops anything else, so a
broken answer shows "no data" and never offers an action. Times and counts only, no address. Text keys in
cfg/string_tab_bbs.py (bbs_reach_*).
"""
import bbs.bbs_fwd_reach as fr            # pure (IMPORT_PURE, GUI-300)
import bbs.bbs_fwd_window as fw           # pure (IMPORT_PURE)

WAYS = ('', fr.WAY_AXIP, fr.WAY_RADIO, fr.WAY_NODE)         # = bbs_ui_port_settings.REACH_WAYS (a test)
WAY_KEYS = {'': 'bbs_reach_way_all', fr.WAY_AXIP: 'bbs_reach_way_axip', fr.WAY_RADIO: 'bbs_reach_way_radio',
            fr.WAY_NODE: 'bbs_reach_way_node'}
OUTSIDE = 'outside'                 # no try in this hour, and the call window was shut then
STATES = (fr.CELL_GOOD, fr.CELL_MIXED, fr.CELL_BAD, fr.CELL_UNKNOWN, OUTSIDE)
STATE_KEYS = {state: f'bbs_reach_cell_{state}' for state in STATES}      # the legend
DAY_KEYS = tuple(f'bbs_reach_day_{d}' for d in range(7))                 # Monday first, short
SUGGEST_STATES = (fr.SUGGEST, fr.DECLINED, fr.NO_DATA, fr.MOSTLY_REACHED, fr.NO_WINDOW)
SUGGEST_KEYS = {state: f'bbs_reach_sug_{state}' for state in SUGGEST_STATES}
KEY_MAX = 64                        # = bbs_ui_port_settings.REACH_KEY_MAX (a test)
CALL_MAX = 10
COUNT_MAX = 8 * 7 + 2               # hours of one cell in 8 weeks (+ margin): one try counted per hour and day
HOURS_MAX = 7 * 24 * COUNT_MAX


def _int(value, low=0, high=HOURS_MAX):
    ok = isinstance(value, int) and not isinstance(value, bool) and low <= value <= high
    return value if ok else None


def _quota(value):
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1
    return float(value) if ok else None


def _grid(raw):
    """ the two 7 x 24 count grids n (tried) and k (reached, never more than n); None if not of that form """
    if not isinstance(raw, dict):
        return None
    n, k = raw.get('n'), raw.get('k')
    if not (isinstance(n, list) and isinstance(k, list) and len(n) == 7 and len(k) == 7):
        return None
    out_n, out_k = [], []
    for row_n, row_k in zip(n, k):
        if not (isinstance(row_n, list) and isinstance(row_k, list) and len(row_n) == 24 and len(row_k) == 24):
            return None
        cells = [(_int(a, high=COUNT_MAX), _int(b, high=COUNT_MAX)) for a, b in zip(row_n, row_k)]
        if any(a is None or b is None or b > a for a, b in cells):
            return None
        out_n.append([a for a, _b in cells])
        out_k.append([b for _a, b in cells])
    return {'n': out_n, 'k': out_k}


def _window(raw):
    """ a call window of block A, normalized; None for a missing or bad one """
    if not isinstance(raw, dict):
        return None
    win, err = fw.norm(raw)
    return None if err else win


def _suggestion(raw) -> dict:
    """ the suggestion part; any doubt gives 'few data' without window or key (no action offered) """
    out = {'state': fr.NO_DATA, 'window': None, 'key': '', 'inside': None, 'outside': None, 'hours': 0, 'weeks': 0,
           'quota': None}
    if not isinstance(raw, dict):
        return out
    out.update(hours=_int(raw.get('hours')) or 0, weeks=_int(raw.get('weeks'), high=520) or 0,
               quota=_quota(raw.get('quota')))
    state = raw.get('state')
    if state in (fr.SUGGEST, fr.DECLINED):
        win, key = _window(raw.get('window')), raw.get('key')
        good_key = isinstance(key, str) and 0 < len(key) <= KEY_MAX and key.isascii() and key.isprintable()
        if win is None or fw.is_always(win) or not good_key:
            return out
        out.update(state=state, window=win, key=key, inside=_quota(raw.get('inside')),
                   outside=_quota(raw.get('outside')))
    elif state in (fr.MOSTLY_REACHED, fr.NO_WINDOW):
        out['state'] = state
    return out


def clean(raw) -> dict:
    """ the answer of bbs.reach_profile in its documented form, or {} (unknown partner or a broken answer) """
    if not isinstance(raw, dict) or not raw:
        return {}
    call = raw.get('call')
    grid = _grid(raw.get('grid'))
    hours, reached = _int(raw.get('hours')), _int(raw.get('reached'))
    if not (isinstance(call, str) and 0 < len(call) <= CALL_MAX and call.isascii() and call.isalnum()) \
            or grid is None or hours is None or reached is None or reached > hours:
        return {}
    way = raw.get('way', '')
    since = raw.get('since')
    return {'call': call.upper(), 'way': way if way in WAYS else '', 'grid': grid, 'hours': hours,
            'reached': reached,
            'since': float(since) if isinstance(since, (int, float)) and not isinstance(since, bool) else None,
            'suggestion': _suggestion(raw.get('suggestion')),
            'conn_window': _window(raw.get('conn_window')) or fw.new_window(),
            'adopted': _window(raw.get('adopted')), 'probe': raw.get('probe') is True}


def cells(prof) -> list:
    """ 7 rows (Monday first) of 24 states of STATES; an empty profile: all unknown """
    if not prof:
        return [[fr.CELL_UNKNOWN] * 24 for _d in range(7)]
    n, k = prof['grid']['n'], prof['grid']['k']
    win = prof['conn_window']
    out = []
    for day in range(7):
        row = []
        for hour in range(24):
            state = fr.cell_state(n[day][hour], k[day][hour])
            if n[day][hour] == 0 and not fr._open_at(win, day, hour):
                state = OUTSIDE
            row.append(state)
        out.append(row)
    return out


def _pct(value) -> str:
    return '-' if value is None else f'{round(value * 100):d} %'


def window_text(win, tr) -> str:
    """ '22:00-06:00 Mo,Tu' / 'Sa,Su' with the day names of the language; 'always' """
    win = _window(win) if win else None
    if win is None or fw.is_always(win):
        return tr('bbs_reach_always')
    days = ','.join(tr(DAY_KEYS[d]) for d in win['window_days'])
    span = f"{win['window_from']}-{win['window_to']}" if win['window_from'] else ''
    return ' '.join(x for x in (span, days or tr('bbs_reach_all_days')) if x)


def header(prof, tr) -> str:
    """ 'MD2BBS: 120 h tried in 8 weeks, 75 % reached' """
    if not prof:
        return tr('bbs_reach_none')
    quota = prof['reached'] / prof['hours'] if prof['hours'] else None
    return tr('bbs_reach_head').format(prof['call'], prof['hours'], _pct(quota))


def now_text(prof, tr) -> str:
    """ the call window now, with 'taken over, weekly probe on' while the probe runs """
    if not prof:
        return ''
    text = tr('bbs_reach_now').format(window_text(prof['conn_window'], tr))
    return text + (' ' + tr('bbs_reach_probe_on') if prof['probe'] else '')


def suggestion_text(prof, tr) -> str:
    sug = (prof or {}).get('suggestion') or _suggestion(None)
    state = sug['state']
    if state == fr.SUGGEST:
        return tr(SUGGEST_KEYS[state]).format(window_text(sug['window'], tr), _pct(sug['inside']),
                                              _pct(sug['outside']))
    if state == fr.DECLINED:
        return tr(SUGGEST_KEYS[state]).format(window_text(sug['window'], tr), fr.DECLINE_DAYS)
    if state == fr.MOSTLY_REACHED:
        return tr(SUGGEST_KEYS[state]).format(_pct(sug['quota']))
    if state == fr.NO_WINDOW:
        return tr(SUGGEST_KEYS[state])
    return tr(SUGGEST_KEYS[fr.NO_DATA]).format(fr.MIN_WEEKS, fr.MIN_HOURS, sug['weeks'], sug['hours'])


def can_act(prof) -> bool:
    """ Take over / Decline only for a current suggestion over all ways (the core checks the key over all ways) """
    return bool(prof) and prof['way'] == '' and prof['suggestion']['state'] == fr.SUGGEST


def action_args(prof):
    """ {'call', 'suggestion'} for bbs.reach_apply / bbs.reach_decline, or None """
    if not can_act(prof):
        return None
    return {'call': prof['call'], 'suggestion': prof['suggestion']['key']}


def apply_result_text(answer, tr) -> str:
    """ the line after bbs.reach_apply: [ok, reason] """
    if isinstance(answer, (list, tuple)) and len(answer) == 2 and answer[0] is True:
        return tr('bbs_reach_applied')
    reason = answer[1] if isinstance(answer, (list, tuple)) and len(answer) == 2 else ''
    return tr('bbs_reach_apply_failed').format(str(reason)[:80])
