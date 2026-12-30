"""
PRIO 184 (rest e): the model of the window 'Plot export' (gui/plot_export/window.py) - the tasks of plot_export_cfg
(cfg/plot_export_cfg.py) as the form shows them, checks with string table keys, the config written back. Tk-free.
"""
import copy

from cfg.plot_export_cfg import (FMTS, KEEP_RANGE, KINDS, NAME_MAX, PERIODS, PORT_RANGE, TASKS_MAX, getNew_plot_task,
                                 normalize_plot_export_cfg, valid_name)

AREA = 'plot_export_cfg'
COLUMNS = ('name', 'kind', 'period', 'fmt', 'keep', 'on')
KIND_KEYS = {k: f'pe_kind_{k}' for k in KINDS}
PERIOD_KEYS = {p: f'pe_period_{p}' for p in PERIODS}
FMT_TEXTS = {f: f.upper() for f in FMTS}
FOLDER = 'data/plots/{}/'


def tasks_of(cfg) -> list:
    return copy.deepcopy(normalize_plot_export_cfg(cfg)['tasks'])


def new_name(tasks) -> str:
    """ plot1, plot2 ... the first free one """
    taken = {t['name'].lower() for t in tasks}
    n = 1
    while f'plot{n}' in taken:
        n += 1
    return f'plot{n}'


def add_task(tasks) -> int:
    """ a new task at the end; -> its index, -1 when the list is full """
    if len(tasks) >= TASKS_MAX:
        return -1
    tasks.append(getNew_plot_task(new_name(tasks)))
    return len(tasks) - 1


def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def validate(tasks) -> list:
    """ [(index, string table key, format args)] - empty when the list can be saved """
    errors, seen = [], set()
    for i, task in enumerate(tasks):
        name = str(task.get('name', '')).strip()
        if not valid_name(name):
            errors.append((i, 'pe_err_name', (NAME_MAX,)))
        elif name.lower() in seen:
            errors.append((i, 'pe_err_twice', (name,)))
        seen.add(name.lower())
        keep = _int(task.get('keep'))
        if keep is None or not KEEP_RANGE[0] <= keep <= KEEP_RANGE[1]:
            errors.append((i, 'pe_err_keep', KEEP_RANGE))
        port = _int(task.get('port_id'))
        if port is None or not PORT_RANGE[0] <= port <= PORT_RANGE[1]:
            errors.append((i, 'pe_err_port', PORT_RANGE))
    return errors


def to_cfg(tasks) -> dict:
    out = []
    for task in tasks:
        item = dict(task, name=str(task.get('name', '')).strip(), keep=_int(task.get('keep')),
                    port_id=_int(task.get('port_id')))
        out.append(item)
    return normalize_plot_export_cfg({'tasks': out})


def row(task, tab) -> tuple:
    """ the list row: name, kind, period, format, keep, on (texts of tab(key)) """
    return (task['name'], tab(KIND_KEYS.get(task['kind'], task['kind'])),
            tab(PERIOD_KEYS.get(task['period'], task['period'])), FMT_TEXTS.get(task['fmt'], task['fmt']),
            str(task['keep']), '✓' if task.get('on') else '–')


def eid_of(task) -> str:
    """ the planner entry of a saved task (schedule/plan_ids.plot_eid): 'Export now' is sched.trigger """
    return f"plot:{task['name']}"
