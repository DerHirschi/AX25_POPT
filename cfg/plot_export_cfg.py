"""
plot_export_cfg: the timed plot export (PRIO 184 rest e, sketch DEV-GUI/SKIZZE_P184_REST.md part e, agreed with
DEV-Core CORE>GUI-62). A list of scheduler tasks of the type PLOT; the core draws each one without Tk
(core/plot_export.py) into data/plots/<name>/<name>_<yyyymmdd-HHMM>.<fmt> and keeps the newest `keep` files of
its own pattern there (SD cards). Empty from the factory: nothing is drawn, matplotlib is never loaded.

    {'tasks': [{'task_typ': 'PLOT', 'name': 'ports', 'kind': 'port_stat', 'period': 'day', 'port_id': -1,
                'fmt': 'png', 'keep': 14, 'on': True, 'scheduler_cfg': {...}}]}

kind     port_stat (bytes per port, statistics provider 'ports') | mh_paths (MH routes of a port) |
         fwd_paths (BBS forward paths, statistics provider 'bbs_routes')
period   day | week | month: the time range back from the run
port_id  -1 = all ports (port_stat) / the first port with MH data (mh_paths); ignored by fwd_paths
Pure: no imports of the core (tests/test_import_allowed_pure.py).
"""
import re

from cfg.constant import TASK_TYP_PLOT
from schedule.sched_defaults import getNew_schedule_config

KINDS = ('port_stat', 'mh_paths', 'fwd_paths')
PERIODS = {'day': 86400.0, 'week': 7 * 86400.0, 'month': 30 * 86400.0}
FMTS = ('png', 'svg')
KEEP_RANGE = (1, 100)
KEEP_DEFAULT = 14
PORT_RANGE = (-1, 99)
TASKS_MAX = 20
# CORE>GUI-63: with an hour or day condition and repeat_min 0 PoPTSchedule runs every minute in the window (as a
# beacon) - up to 60 pictures an hour on an SD card (PRIO 164). A plot task runs at most once an hour
REPEAT_MIN_LOW = 60
NAME_MAX = 24
NAME_RE = re.compile(r'[A-Za-z0-9_-]{1,24}\Z')     # a folder and a file name on every system, never a path
_SCHED_DICTS = ('minutes', 'hours', 'week_days', 'month', 'month_day')


def daily_schedule() -> dict:
    """ the plan of a new task: once a day """
    return getNew_schedule_config(intervall=1440)


def getNew_plot_task(name: str = 'plot') -> dict:
    return dict(task_typ=TASK_TYP_PLOT, name=name, kind=KINDS[0], period='day', port_id=-1, fmt=FMTS[0],
                keep=KEEP_DEFAULT, on=True, scheduler_cfg=daily_schedule())


def getNew_plot_export_cfg() -> dict:
    return {'tasks': []}


def valid_name(name) -> bool:
    return isinstance(name, str) and bool(NAME_RE.match(name))


def _int_in(value, low, high, default) -> int:
    if isinstance(value, bool):
        return default
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(value, low), high)


def _schedule(raw) -> dict:
    """ the scheduler_cfg as PoPTSchedule reads it; anything broken: once a day """
    base = daily_schedule()
    if not isinstance(raw, dict):
        return base
    out = dict(base)
    out['repeat_min'] = _int_in(raw.get('repeat_min', base['repeat_min']), REPEAT_MIN_LOW, 525600, base['repeat_min'])
    out['move'] = _int_in(raw.get('move', 0), 0, 59, 0)
    out['set_interval'] = bool(raw.get('set_interval', True))
    for key in _SCHED_DICTS:
        value = raw.get(key, {})
        out[key] = dict(value) if isinstance(value, dict) else {}
    return out


def normalize_plot_task(raw) -> dict:
    """ one task, or None when it cannot be one (no valid name) """
    if not isinstance(raw, dict) or not valid_name(raw.get('name')):
        return None
    out = getNew_plot_task(raw['name'])
    if raw.get('kind') in KINDS:
        out['kind'] = raw['kind']
    if raw.get('period') in PERIODS:
        out['period'] = raw['period']
    if raw.get('fmt') in FMTS:
        out['fmt'] = raw['fmt']
    out['port_id'] = _int_in(raw.get('port_id', -1), PORT_RANGE[0], PORT_RANGE[1], -1)
    out['keep'] = _int_in(raw.get('keep', KEEP_DEFAULT), KEEP_RANGE[0], KEEP_RANGE[1], KEEP_DEFAULT)
    out['on'] = raw.get('on', True) is not False
    out['scheduler_cfg'] = _schedule(raw.get('scheduler_cfg'))
    return out


def normalize_plot_export_cfg(raw) -> dict:
    """ {'tasks': [...]}: valid tasks only, each name once (the first wins, case ignored), at most TASKS_MAX """
    tasks = raw.get('tasks') if isinstance(raw, dict) else None
    out, seen = [], set()
    for item in tasks if isinstance(tasks, list) else []:
        task = normalize_plot_task(item)
        if task is None or task['name'].lower() in seen:
            continue
        seen.add(task['name'].lower())
        out.append(task)
        if len(out) >= TASKS_MAX:
            break
    return {'tasks': out}
