"""
PRIO 120 (sketch DEV-Plan-Wizard/berichte/SKIZZE_PRIO120_BBS_FENSTER.md, KOORDINATION>BBS-588): the BBS window, Tk-free
part - areas and tabs, the rows of the diagnose tables from the facade answers (bbs.events, bbs.hold_log,
bbs.rx_errors, bbs.passive_stats, bbs.fwd_q_state). Texts over tr(key) (get_strTab); nothing here asks the core.
Severity is never colour alone: the level column has its word, the tag only colours it (palette of gui/routing).
"""
import time
from collections.abc import Mapping

from bbs.bbs_events_const import KINDS, SEVERITIES
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

# Operation tab key -> tab of the forward queue panel (FwdQPanel)
FWDQ_TABS = {'queue': 'queue', 'partner': 'routes', 'statistic': 'statistic'}
# area -> its tabs, in the order of the notebook; cut 1 of the sketch: Operation > Overview, Diagnostics; cut 2:
# Operation > Queue / Partner / Statistics (the tabs of the old forward queue window, gui/bbs_gui/guiBBS_fwd_q.py)
AREAS = (('operation', 'bw_area_operation', (('overview', 'bw_tab_overview'), ('queue', 'bw_tab_queue'),
                                             ('partner', 'bw_tab_partner'), ('statistic', 'bw_tab_statistic'))),
         ('diag', 'bw_area_diag', (('events', 'bw_tab_events'), ('hold', 'bw_tab_hold'), ('rx', 'bw_tab_rx'),
                                   ('counters', 'bw_tab_counters'))),
         ('coord', 'bw_area_coord', (('wp', 'bw_tab_wp'), ('boxes', 'bw_tab_boxes'))))
TABS = tuple((area, key) for area, _t, tabs in AREAS for key, _k in tabs)
SEV_TAG = {'warn': 'wait', 'error': 'down'}
HOLD_REASONS = ('rule', 'passive_pn', 'no_crc', 'by_hand', 'old')     # bbs_hold.reason_parts, texts bbs_hold_r_*
HOLD_ACTIONS = ('hold', 'release', 'discard', 'restore', 'trash', 'untrash', 'unqueue')     # unqueue: BBS-295 b
EVENTS_KEPT = 2000              # rows the events table keeps (the newest)
EVENTS_LIMIT = 500              # one page of bbs.events
TIME_FMT = '%d.%m. %H:%M:%S'


def fmt_ts(ts) -> str:
    try:
        # PRIO 184: the date style of the settings (DE / ISO / US) over the helper
        return date_fmt.strftime(TIME_FMT, time.localtime(float(ts))) if ts else ''
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def fmt_size(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ''
    return f'{n} B' if n < 1024 else f'{n / 1024:.1f} KiB'


def kind_text(kind, tr) -> str:
    return tr(f'bw_ev_k_{kind}') if kind in KINDS else str(kind or '')


def sev_text(sev, tr) -> str:
    return tr(f'bw_sev_{sev}') if sev in SEVERITIES else str(sev or '')


def kind_choices(tr) -> list:
    """ [(value for bbs.events kinds, shown text)]; '' = all """
    return [('', tr('bw_all'))] + [(k, kind_text(k, tr)) for k in KINDS]


def sev_choices(tr) -> list:
    return [('', tr('bw_all'))] + [(s, sev_text(s, tr)) for s in SEVERITIES]


def event_row(event: dict, tr) -> tuple:
    """ one event of bbs.events -> (iid, values (time, kind, partner, text, level), tags) """
    sev = str(event.get('severity', '') or '')
    tag = SEV_TAG.get(sev)
    return (f"e{int(event.get('seq', 0) or 0)}",
            (fmt_ts(event.get('ts')), kind_text(event.get('kind'), tr), str(event.get('partner', '') or ''),
             str(event.get('text', '') or ''), sev_text(sev, tr)),
            (tag,) if tag else ())


def event_detail(event: dict, tr) -> str:
    """ the detail line(s) under the table """
    if not event:
        return ''
    head = '  '.join(t for t in (fmt_ts(event.get('ts')), kind_text(event.get('kind'), tr),
                                 str(event.get('partner', '') or ''), str(event.get('bid', '') or '')) if t)
    lines = [head, str(event.get('text', '') or '')]
    detail = event.get('detail')
    if isinstance(detail, dict):
        lines += [f'{k}: {v}' for k, v in sorted(detail.items())]
    elif detail:
        lines.append(str(detail))
    return '\n'.join(line for line in lines if line)


class EventBuffer:
    """ the events the table shows: polled by since_seq, the newest EVENTS_KEPT; clear() hides all up to now """

    def __init__(self, kept: int = EVENTS_KEPT):
        self.kept = kept
        self.events = []
        self.last_seq = 0

    def reset(self):
        self.events, self.last_seq = [], 0

    def add(self, answer: dict) -> bool:
        """ an answer of bbs.events; True when rows came """
        if not isinstance(answer, dict):
            return False
        new = [e for e in (answer.get('events') or []) if isinstance(e, dict)
               and int(e.get('seq', 0) or 0) > self.last_seq]
        self.last_seq = max([self.last_seq, int(answer.get('last_seq', 0) or 0)]
                            + [int(e.get('seq', 0) or 0) for e in new])
        if new:
            self.events = (self.events + new)[-self.kept:]
        return bool(new)

    def clear(self):
        self.events = []

    def by_iid(self, iid: str):
        return next((e for e in self.events if f"e{int(e.get('seq', 0) or 0)}" == iid), None)


def hold_reason(row: dict, tr) -> str:
    """ the reason of a hold log row in the GUI language (bbs_hold_r_*), else the core's English words """
    key, arg = str(row.get('reason_key', '') or ''), str(row.get('reason_arg', '') or '')
    if key in HOLD_REASONS:
        text = tr(f'bbs_hold_r_{key}')
        if key == 'rule':
            return text.replace('{}', arg, 1) if arg else text.replace('{}', '').strip()
        return text
    return str(row.get('reason_text', '') or row.get('reason', '') or '')


def hold_row(row: dict, i: int, tr) -> tuple:
    action = str(row.get('action', '') or '')
    return (f'h{i}', (fmt_ts(row.get('ts')), str(row.get('bid', '') or ''),
                      tr(f'bw_act_{action}') if action in HOLD_ACTIONS else action,
                      hold_reason(row, tr), str(row.get('by_call', '') or ''), str(row.get('via', '') or '')), ())


def page_text(answer: dict, tr) -> str:
    rows = list((answer or {}).get('rows') or [])
    offset = int((answer or {}).get('offset', 0) or 0)
    return tr('bw_page').format(offset + 1, offset + len(rows)) if rows else ''


def rx_row(row: dict) -> tuple:
    name = str(row.get('name', '') or '')
    return (name, (fmt_ts(row.get('mtime') or row.get('time')), str(row.get('partner', '') or ''),
                   str(row.get('bid', '') or ''), str(row.get('reason', '') or ''), fmt_size(row.get('size'))), ())


def rx_text(got: dict, tr) -> str:
    if not isinstance(got, dict):
        return ''
    text = str(got.get('text', '') or '')
    return text + ('\n' + tr('bw_rx_cut') if got.get('cut') else '')


def counter_rows(stats: dict) -> list:
    """ bbs.passive_stats -> rows (name, value), taken first """
    stats = {k: v for k, v in dict(stats or {}).items() if isinstance(v, int) and not isinstance(v, bool)}
    keys = sorted(k for k in stats if k.startswith('rx_')) + sorted(k for k in stats if k.startswith('drop_'))
    return [(f'c_{k}', (k, str(stats[k])), ()) for k in keys]


def counter_sum(stats: dict, tr) -> str:
    stats = {k: v for k, v in dict(stats or {}).items() if isinstance(v, int) and not isinstance(v, bool)}
    taken = sum(v for k, v in stats.items() if k.startswith('rx_'))
    dropped = sum(v for k, v in stats.items() if k.startswith('drop_'))
    return tr('bw_cnt_sum').format(taken, dropped)


def port_rows(state: dict, tr, now: float = None) -> list:
    """ bbs.fwd_q_state ports -> rows (port, blocked until, bytes, tasks); a block in the past is 'free' """
    now = time.time() if now is None else now
    rows = []
    # GCV-37: a local snapshot comes frozen (mappingproxy, no dict), over the network as a dict - both are Mappings
    ports = state.get('ports') if isinstance(state, Mapping) else None
    for port_id, var in sorted(dict(ports if isinstance(ports, Mapping) else {}).items(), key=lambda kv: str(kv[0])):
        var = var if isinstance(var, Mapping) else {}
        until = var.get('block_timer') or 0
        blocked = isinstance(until, (int, float)) and until > now
        rows.append((f'p{port_id}', (str(port_id), fmt_ts(until) if blocked else tr('bw_cnt_free'),
                                     str(var.get('block_byte_c', 0)), str(var.get('block_tasks', 0))),
                     ('wait',) if blocked else ()))
    return rows


def step_lines(steps, run=None) -> list:
    """ PRIO 120 cut 3: the FWDNEG step lines (bbs.fwdneg_log) as text lines, oldest first; run: a row of
        fwdneg_model.status_rows - only its call and side """
    out = []
    for step in steps or ():
        if not isinstance(step, dict):
            continue
        call = ' '.join(str(step.get('call') or '').split())[:12].upper()
        side = str(step.get('side') or '').strip()[:1].upper()
        side = side if side in ('A', 'B') else '?'          # as fwdneg_model.status_rows names it
        if run is not None and (call != run.get('call') or side != run.get('side')):
            continue
        out.append(f"{fmt_ts(step.get('ts'))}  {call:<9} {side:<2} {str(step.get('text') or '')[:200]}")
    return out


def wp_rows(state, tr) -> list:
    """ PRIO 120 (f): the own WP updates per partner from bbs.netx_state 'wp' -> SortableTree rows; a partner whose
        WP out is off is shown grey (tag 'off') """
    rows = []
    for ent in (state or {}).get('partners') or () if isinstance(state, dict) else ():
        if not isinstance(ent, dict) or not ent.get('call'):
            continue
        wp = ent.get('wp') if isinstance(ent.get('wp'), dict) else {}
        out = str(wp.get('out') or 'off')
        interval = str(wp.get('interval') or '')
        rows.append((str(ent['call']), (str(ent['call']), 'PoPT' if ent.get('popt') else 'FBB',
                                        tr(f'bbs_netx_wp_{out}') if out in ('off', 'on', 'auto') else out,
                                        tr(f'bbs_netx_{interval}') if interval in ('daily', 'weekly') else interval,
                                        fmt_ts(wp.get('last')), fmt_ts(wp.get('rx')),
                                        '✓' if wp.get('ask_auto') is True else '–'),
                     ('off',) if out == 'off' else ()))
    return rows
