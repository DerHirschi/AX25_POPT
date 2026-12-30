"""
Planner view, Tk-free part (PRIO 69, steps S4/S4c/S4d/S4e; sketch §5.1). Turns planner.upcoming() / history() into
table rows and texts; the window (gui/planner/window.py), the schedule dialog and CLI SCHED only show them.
Lives in schedule/ (moved from gui/planner/model.py, CLI>SCHEDULER-4): importing anything under gui/ runs
gui/__init__.py, which loads matplotlib with TkAgg - impossible for the CLI and headless. No gui import here.

tab: callable key -> text (get_strTab with the GUI language); texts in cfg/string_tab_planner.py.
"""
import time
from datetime import datetime, timedelta
from typing import Callable, List, Optional

from schedule.planner_const import ERROR, MODE_RUN, OK, SKIPPED

KINDS = ('BEACON', 'APRS-BEACON', 'FWD', 'MAIL', 'RULE', 'JOB', 'MAIL-BEACON', 'CMD', 'PLOT')
RESULTS = (OK, SKIPPED, ERROR)
# reason codes with a text (pl_rs_<code>); others are shown as they are
REASONS = ('window', 'suspended', 'paused', 'bad_file', 'disabled', 'beacon_switch_off', 'nocall', 'no_dest',
           'no_ports', 'max_conn', 'fwd_running', 'conn_not_started', 'no_bbs', 'empty_mail', 'store', 'dx_mode',
           'send_brake', 'not_sent', 'gate', 'backoff', 'queue_empty',
           'exception', 'observe_only', 'unknown_entry', 'not_running', 'cmd_disabled', 'remote_forbidden',
           'queued', 'no_executor', 'port_down',
           'no_matplotlib', 'plot_busy', 'no_data', 'write', 'draw')      # PRIO 184 rest e (core/plot_export)
SUSPEND_CHOICES = ('1h', 'tomorrow', 'inf')
UP_COLUMNS = ('time', 'in', 'kind', 'title', 'target', 'rule', 'state')
HIST_COLUMNS = ('time', 'kind', 'title', 'result', 'reason')
HISTORY_FILTERS = ('all', OK, SKIPPED, ERROR)
KIND_FILTERS = ('all',) + KINDS
# S4d: system jobs (DB night job, autosave, APRS retention) are hidden unless 'show system' is ticked (§9.5)
SYSTEM_PREFIX = 'job:'
# S4d: kind -> (settings window of the ToplevelManager, tab key) that edits the source; rules, jobs and
# commands have no dialog (rules: automation config, jobs: built in)
SOURCE_SETTINGS = {
    'BEACON': ('all_sett', 'beacon_settings'),
    'APRS-BEACON': ('aprs_sett', 'beacon_settings'),
    'FWD': ('pms_all_sett', 'fwd_settings'),
    'MAIL': ('pms_all_sett', 'AutoMail_settings'),
    'MAIL-BEACON': ('pms_all_sett', 'mail_beacon_settings'),
}
# class of each settings window: the configuration editors are exclusive (one open at a time), so after
# open_settings_window() another one may be in front; the tab is only chosen in the right window
SETTINGS_CLASS = {'all_sett': 'SettingsMain', 'aprs_sett': 'APRSSettingsMain', 'pms_all_sett': 'BBSSettingsMain'}
DASH = '—'


def fmt_in(seconds: Optional[float], tab: Callable[[str], str]) -> str:
    """ 'jetzt', 'in 45 s', 'in 14 min', 'in 1 h 59', 'in 3 d'; past: 'seit 5 min' """
    if seconds is None:
        return DASH
    if seconds < 0:
        return tab('pl_since').format(t=_span(-seconds, tab))
    if seconds < 1:
        return tab('pl_in_now')
    return tab('pl_in').format(t=_span(seconds, tab))


def _span(seconds: float, tab) -> str:
    s = int(seconds)
    if s < 60:
        return tab('pl_u_s').format(n=s)
    if s < 3600:
        return tab('pl_u_min').format(n=s // 60)
    if s < 86400:
        return tab('pl_u_h').format(h=s // 3600, m=(s % 3600) // 60)
    return tab('pl_u_d').format(n=s // 86400)


def fmt_time(ts: Optional[float], now: float, seconds: bool = False) -> str:
    """ 'HH:MM' today, 'DD.MM. HH:MM' on another day """
    if ts is None:
        return DASH
    dt, today = datetime.fromtimestamp(ts), datetime.fromtimestamp(now).date()
    clock = dt.strftime('%H:%M:%S' if seconds else '%H:%M')
    return clock if dt.date() == today else f"{dt.strftime('%d.%m.')} {clock}"


def kind_text(kind: str, tab) -> str:
    return tab(f'pl_kind_{kind}') if kind in KINDS else str(kind)


def result_text(result: str, tab) -> str:
    return tab(f'pl_res_{result}') if result in RESULTS else str(result)


def reason_text(reason: str, tab) -> str:
    """ 'conn_not_started' -> text; 'exception: ValueError(...)' / 'backup: busy' -> text of the code + rest """
    reason = str(reason or '')
    if not reason:
        return ''
    code, sep, rest = reason.partition(':')
    if code in REASONS:
        text = tab(f'pl_rs_{code}')
        return f'{text}: {rest.strip()}' if sep and rest.strip() else text
    return reason


def trigger_text(trigger: str, tab) -> str:
    """ '' for the plan, 'von Hand' for a manual start, 'Regel x' for an automation rule """
    trigger = str(trigger or '')
    if trigger in ('', 'schedule'):
        return ''
    if trigger.startswith('manual'):
        return tab('pl_tr_manual')
    if trigger.startswith('rule:'):
        return tab('pl_tr_rule').format(rule=trigger[5:])
    if trigger == 'catchup':
        return tab('pl_tr_catchup')                     # L5: caught up after a restart
    return trigger


def ports_text(port_ids) -> str:
    """ P0,P2; the APRS-IS 'port' of an APRS beacon (I-NET) as APRS-IS - it was shown as 'PI-NET' (R69) """
    return ','.join('APRS-IS' if str(p) == 'I-NET' else f'P{p}' for p in port_ids or ())


def state_text(entry: dict, now: float, tab) -> str:
    until = entry.get('suspended_until')
    if until is not None:
        if until == float('inf'):
            return tab('pl_st_suspended')
        return tab('pl_st_suspended_until').format(t=fmt_time(until, now))
    if not entry.get('enabled', True):
        return tab('pl_st_off')
    if entry.get('next_kind') == 'impossible':
        return '⚠ ' + tab('pl_st_impossible')
    if entry.get('mode') != MODE_RUN:
        return tab('pl_st_observe')
    return tab('pl_st_active')


OPTION_SWITCHES = ('status_next', 'log_skips', 'history_file', 'cmd_enabled')     # B11 / A25 / U11
OPTION_KB = (16, 4096)
OPTION_CATCHUP_MIN = (1, 1440)
OPTION_HISTORY_MAX = (50, 5000)
OPTION_SPREAD_S = (0, 300)
OPTION_REFRESH_S = (1, 10)          # gap audit r53: gui_refresh_s (cfg/planner_cfg.LIMITS)


def options_from_cfg(cfg: dict) -> dict:
    """ the planner options the GUI shows (local only: cmd_enabled and history_file are never set remotely) """
    from cfg.planner_cfg import normalize_planner_cfg
    cfg = normalize_planner_cfg(cfg)
    out = {key: bool(cfg[key]) for key in OPTION_SWITCHES}
    out['history_file_max_kb'] = int(cfg['history_file_max_kb'])
    out['catchup'] = cfg['catchup'] == 'once'                       # L5
    out['catchup_max_min'] = int(cfg['catchup_max_min'])
    out['history_max'] = int(cfg['history_max'])                   # R43 gap audit
    out['burst_spread_s'] = int(cfg['burst_spread_s'])             # R43 F6
    out['gui_refresh_s'] = int(cfg['gui_refresh_s'])               # gap audit r53
    return out


def cfg_with_options(cfg: dict, options: dict) -> dict:
    """ planner_cfg with the options of the dialog; other keys as they are. A bad size keeps the old one. """
    from cfg.planner_cfg import normalize_planner_cfg
    out = normalize_planner_cfg(cfg)
    for key in OPTION_SWITCHES:
        if key in options:
            out[key] = bool(options[key])
    try:
        out['history_file_max_kb'] = max(OPTION_KB[0], min(OPTION_KB[1], int(options.get('history_file_max_kb'))))
    except (TypeError, ValueError):
        pass                                                        # a bad size keeps the old one
    if 'catchup' in options:                                        # L5: 'once' needs the history file
        out['catchup'] = 'once' if options['catchup'] and out['history_file'] else 'none'
    try:
        out['catchup_max_min'] = max(OPTION_CATCHUP_MIN[0], min(OPTION_CATCHUP_MIN[1],
                                                                int(options.get('catchup_max_min'))))
    except (TypeError, ValueError):
        pass                                                        # a bad number keeps the old one
    try:
        out['history_max'] = max(OPTION_HISTORY_MAX[0], min(OPTION_HISTORY_MAX[1], int(options.get('history_max'))))
    except (TypeError, ValueError):
        pass                                                        # a bad number keeps the old one
    try:
        out['burst_spread_s'] = max(OPTION_SPREAD_S[0], min(OPTION_SPREAD_S[1], int(options.get('burst_spread_s'))))
    except (TypeError, ValueError):
        pass                                                        # a bad number keeps the old one
    try:
        out['gui_refresh_s'] = max(OPTION_REFRESH_S[0], min(OPTION_REFRESH_S[1], int(options.get('gui_refresh_s'))))
    except (TypeError, ValueError):
        pass                                                        # a bad number keeps the old one
    return normalize_planner_cfg(out)


def rule_text(entry: dict, lang=0) -> str:
    """ the rule in German (lang 0 / 'de') or English (every other language: the rules know only these two;
    CLI>SCHEDULER-5). Observe entries bring one text from their provider: that one for every language. """
    de = str(entry.get('rule_text') or '')
    if lang in (0, 'de'):
        return de
    return str(entry.get('rule_text_en') or de)


def upcoming_rows(entries: List[dict], now: float, tab, lang=0) -> List[dict]:
    """ planner.upcoming(include_disabled=True) -> rows: iid = eid, values in UP_COLUMNS order, tags;
    lang: GUI language index (0 = German) for the rule text """
    rows = []
    for e in entries:
        target = str(e.get('target') or '')
        ports = ports_text(e.get('port_ids'))
        tags = []
        if e.get('mode') != MODE_RUN:
            tags.append('observe')
        if e.get('next_kind') == 'impossible':
            tags.append('warn')
        if not e.get('enabled', True) or e.get('suspended_until') is not None:
            tags.append('quiet')
        rows.append(dict(iid=e['eid'], tags=tuple(tags), values=(
            fmt_time(e.get('next_due'), now), fmt_in(e.get('in_s'), tab), kind_text(e.get('kind', ''), tab),
            str(e.get('title') or e['eid']), ' / '.join(x for x in (target, ports) if x),
            rule_text(e, lang), state_text(e, now, tab))))
    return rows


def history_rows(records: List[dict], now: float, tab, result_filter: str = 'all', kind: str = 'all',
                 show_system: bool = True, since: Optional[float] = None) -> List[dict]:
    """ planner.history() (newest first) -> rows; iid = position (records have no id).
    since: 'clear history' time, older records are not shown (the planner keeps them, §9.4) """
    rows = []
    for i, r in enumerate(records):
        if result_filter != 'all' and r.get('result') != result_filter:
            continue
        if not wanted(r, kind, show_system):
            continue
        if since is not None and (r.get('ts') or 0) <= since:
            continue
        reason = reason_text(r.get('reason', ''), tab)
        how = trigger_text(r.get('trigger', ''), tab)
        if how:
            reason = f'{reason} ({how})' if reason else how
        rows.append(dict(iid=f'h{i}', tags=(str(r.get('result') or ''),), values=(
            fmt_time(r.get('ts'), now, seconds=True), kind_text(r.get('kind', ''), tab),
            str(r.get('title') or r.get('eid') or ''), result_text(r.get('result', ''), tab), reason)))
    return rows


def can_trigger(entry: Optional[dict]) -> bool:
    return bool(entry) and entry.get('mode') == MODE_RUN and bool(entry.get('enabled', True))


def can_suspend(entry: Optional[dict]) -> bool:
    return can_trigger(entry) and entry.get('suspended_until') is None


def can_resume(entry: Optional[dict]) -> bool:
    return bool(entry) and entry.get('mode') == MODE_RUN and entry.get('suspended_until') is not None


def trigger_question(entry: dict, tab) -> str:
    """ text of the confirmation before 'run now' (sends on air) """
    return tab('pl_conf_trigger').format(title=entry.get('title') or entry.get('eid', ''),
                                         target=entry.get('target') or DASH,
                                         ports=ports_text(entry.get('port_ids')) or DASH,
                                         kind=kind_text(entry.get('kind', ''), tab))


def suspend_until(choice: str, now: Optional[float] = None) -> Optional[float]:
    """ '1h' -> now + 1 h, 'tomorrow' -> next midnight (local), 'inf' -> None (until resumed) """
    now = time.time() if now is None else now
    if choice == '1h':
        return now + 3600
    if choice == 'tomorrow':
        d = datetime.fromtimestamp(now).date() + timedelta(days=1)
        return datetime(d.year, d.month, d.day).timestamp()
    return None


def command_note(accepted: bool, reason: str, tab) -> str:
    """ status line after a button: '' when it ran / was queued, else the reason """
    if accepted:
        return tab('pl_cmd_queued') if reason == 'queued' else ''
    return tab('pl_cmd_refused').format(reason=reason_text(reason, tab) or DASH)


# ------------------------------------------------------------ schedule dialog (S4c): preview of the next runs
PREVIEW_N = 5


def preview_runs(conf: dict, now: Optional[float] = None, n: int = PREVIEW_N) -> List[float]:
    """ the next n run times of a calendar plan (the same PoPTSchedule the planner uses, CalendarRule), on a
    stepped clock from now; [] if the plan never runs (no selection, 30.02., ...). Tk-free, a few ms. """
    from schedule.popt_sched import PoPTSchedule

    class _Quiet(PoPTSchedule):
        def _no_date(self, why):            # the preview shows 'never': no log warning on every click
            self._next_run = float('inf')

    t = [time.time() if now is None else now]
    sched = _Quiet(dict(conf or {}), clock=lambda: t[0])
    runs = []
    while len(runs) < n:
        nxt = sched._next_run
        if not nxt or nxt <= 0 or nxt == float('inf') or (runs and nxt <= runs[-1]):
            break
        runs.append(nxt)
        t[0] = nxt
        sched.is_schedule()                 # due now: computes the run after it
    return runs


def preview_lines(runs: List[float], now: float, tab) -> List[str]:
    """ 'YYYY-MM-DD HH:MM:SS  (in 2 h 5)' per run, or the 'never' text """
    if not runs:
        return [tab('pl_sd_never')]
    return [f"{datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')}  ({fmt_in(ts - now, tab)})" for ts in runs]


# ------------------------------------------------------------ S4d: filters, source dialog
def is_system(item: Optional[dict]) -> bool:
    return bool(item) and str(item.get('eid') or '').startswith(SYSTEM_PREFIX)


def wanted(item: dict, kind: str = 'all', show_system: bool = True) -> bool:
    """ entry or history record passes the kind filter and the system switch """
    if not show_system and is_system(item):
        return False
    return kind == 'all' or item.get('kind') == kind


def filter_entries(entries: List[dict], kind: str = 'all', show_system: bool = True) -> List[dict]:
    return [e for e in entries if wanted(e, kind, show_system)]


def kind_filter_text(kind: str, tab) -> str:
    return tab('pl_f_all') if kind == 'all' else kind_text(kind, tab)


def source_settings(entry: Optional[dict]):
    """ (window key, tab key) of the dialog that edits the entry's source, or None """
    return SOURCE_SETTINGS.get(entry.get('kind')) if entry else None


# ------------------------------------------------------------ S4e: status bar field 'Next: ...' (off by default)
def status_next(planner, now: Optional[float] = None, tab=None, show_system: bool = False):
    """ (text, eid) for the status bar: the next active run ('Next: Beacon MD1XXX in 4 min'), the hint
    '⚠ planner not running', or ('', None). planner None (start-up, tests) -> ('', None). Tk-free, cheap:
    one upcoming() copy. """
    if planner is None:
        return '', None
    now = time.time() if now is None else now
    if hasattr(planner, 'is_ticking') and not planner.is_ticking():
        return '⚠ ' + tab('pl_sb_not_running'), None
    for e in filter_entries(planner.upcoming(20, now=now), 'all', show_system):
        if e.get('mode') != MODE_RUN or e.get('next_due') is None or e.get('suspended_until') is not None:
            continue
        what = f"{kind_text(e.get('kind', ''), tab)} {e.get('title') or e['eid']}"
        return tab('pl_sb_next').format(what=what, t=fmt_in(e.get('in_s'), tab)), e['eid']
    return '', None
