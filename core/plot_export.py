"""
PRIO 184 (rest e, sketch DEV-GUI/SKIZZE_P184_REST.md part e, agreed with DEV-Core CORE>GUI-62): the timed plot
export - a scheduler task of the type PLOT (cfg/plot_export_cfg.py) drawn without Tk, also headless.

    collect(core, task, now)   in the core thread (the scheduler round): the data as a plain copy - the statistics
                               hub, the MH list and the BBS are not thread safe, the worker never reads them
    PlotWorker.submit(job)     one daemon thread for every task, one job at a time; a second while one runs is
                               refused ('plot_busy'); joined with a timeout at the core's stop
    draw(data, task, path)     in the worker: matplotlib loaded on the first job (Figure + backend_agg, no pyplot,
                               no matplotlib.use - the GUI's TkAgg is untouched), nothing kept after the file
    write: data/plots/<name>/<name>_<yyyymmdd-HHMM>.<fmt> through a temp file and os.replace, inside data/plots
    (path_fnc.inside); then only the newest `keep` files of the task's own pattern stay, never another file.

Results go back to the scheduler (take_results() in its round): ok, or an error reason for the planner's history
('no_matplotlib', 'no_data', 'write', 'draw'). Python >= 3.8, no Tk.
"""
import logging
import os
import queue
import re
import threading
import time

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.plot_export_cfg import PERIODS

PLOTS_DIR = 'plots'
SIZE_IN = (12.0, 6.0)               # 1200 x 600 px at DPI
DPI = 100
STOP_JOIN_S = 10.0                  # the core's stop waits this long for a running draw
FWD_PATHS_MAX = 400                 # paths of one graph (a big box: thousands of R: lines)
MH_ENTRIES_MAX = 2000
REASON_NO_MPL = 'no_matplotlib'
REASON_BUSY = 'plot_busy'
REASON_NO_DATA = 'no_data'
REASON_WRITE = 'write'
REASON_DRAW = 'draw'
_STAMP = '%Y%m%d-%H%M'


class PlotUnavailable(Exception):
    """ matplotlib (or networkx for a graph) is not installed: a core-only install (A11) """


# ------------------------------------------------------------------------------------------------ files
def plots_root() -> str:
    return os.path.join(CFG_data_path, PLOTS_DIR)


def file_re(name: str):
    return re.compile(re.escape(name) + r'_\d{8}-\d{4}(?:-\d+)?\.(?:png|svg)\Z')


def target_path(task: dict, now: float, root: str = None) -> str:
    """ the task's next file; a second run in the same minute gets -2, -3 ... """
    from fnc.path_fnc import inside
    root = root or plots_root()
    folder = os.path.join(root, task['name'])
    if not inside(root, folder):
        raise ValueError(f"plot export: name {task['name']!r} leaves {root}")
    base = f"{task['name']}_{time.strftime(_STAMP, time.localtime(now))}"
    path, n = os.path.join(folder, f"{base}.{task['fmt']}"), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f"{base}-{n}.{task['fmt']}")
    return path


def _mtime(path: str) -> float:
    """ 0.0 for a file gone between listdir and here (a second instance, the user tidying up; CORE>GUI-63) """
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def prune(folder: str, name: str, keep: int) -> list:
    """ the newest `keep` files of the own pattern stay; -> the removed file names """
    pattern = file_re(name)
    try:
        own = [f for f in os.listdir(folder) if pattern.match(f)]
    except OSError:
        return []
    own.sort(key=lambda f: (_mtime(os.path.join(folder, f)), f), reverse=True)
    gone = []
    for fname in own[max(int(keep), 1):]:
        try:
            os.remove(os.path.join(folder, fname))
            gone.append(fname)
        except OSError as ex:
            logger.warning(f'Plot export: {fname} not removed ({type(ex).__name__})')
    return gone


# ------------------------------------------------------------------------------------------------ data
def collect(core, task: dict, now: float = None) -> dict:
    """ the data of one run as plain lists/dicts (core thread). {'kind', 'title', 'start', 'end', ...};
        'empty': True when there is nothing to draw """
    now = time.time() if now is None else float(now)
    start = now - PERIODS.get(task.get('period'), PERIODS['day'])
    kind = task.get('kind')
    data = {'kind': kind, 'name': task.get('name', ''), 'start': start, 'end': now, 'period': task.get('period')}
    if kind == 'port_stat':
        data.update(_port_stat(core, task, start, now))
    elif kind == 'mh_paths':
        data.update(_mh_paths(core, task, start))
    elif kind == 'fwd_paths':
        data.update(_fwd_paths(core, start))
    else:
        data['empty'] = True
    return data


def _hub(core):
    get = getattr(core, 'get_statistics', None)
    return get() if callable(get) else None


def _port_stat(core, task, start, end) -> dict:
    from core.statistics.types import Query
    hub = _hub(core)
    if hub is None:
        return {'empty': True}
    port = int(task.get('port_id', -1))
    query = Query(['bytes'], start, end, entity_ids=None if port < 0 else [str(port)])
    result = hub.series('ports', query)
    if result is None:
        return {'empty': True}
    series = [{'port': s.entity_id, 'values': [v if v is not None else 0.0 for v in s.values]}
              for s in result.series if any(v for v in s.values)]
    return {'buckets': list(result.buckets), 'resolution': result.resolution, 'series': series,
            'empty': not series}


def _mh_paths(core, task, start) -> dict:
    get = getattr(core, 'get_mh', None)        # the one form (PoPTCore.get_MH is a property, test_core_get_mh_usage)
    mh = get() if callable(get) else None
    if mh is None or not hasattr(mh, 'get_mh_db_by_port'):
        return {'empty': True}
    port = int(task.get('port_id', -1))
    if port < 0:
        ports = sorted(p for p in getattr(mh, '_MH_db', {}) if isinstance(p, int))
        port = ports[0] if ports else 0
    edges, nodes, own = set(), set(), set()
    for entry in list(dict(mh.get_mh_db_by_port(port) or {}).values())[:MH_ENTRIES_MAX]:
        seen = getattr(entry, 'last_seen', None)
        stamp = seen.timestamp() if hasattr(seen, 'timestamp') else seen
        if isinstance(stamp, (int, float)) and stamp < start:
            continue
        path = [str(c) for c in [getattr(entry, 'own_call', '')] + list(getattr(entry, 'route', []) or []) if c]
        if not path:
            continue
        own.add(path[0])
        nodes.update(path)
        edges.update(zip(path, path[1:]))
    return {'port': port, 'nodes': sorted(nodes), 'edges': sorted(edges), 'own': sorted(own), 'empty': not nodes}


def _fwd_paths(core, start) -> dict:
    hub = _hub(core)
    prov = hub.get_provider('bbs_routes') if hub is not None and hasattr(hub, 'get_provider') else None
    source = getattr(prov, '_source', None)
    src = source() if callable(source) else None
    if not isinstance(src, dict):
        return {'empty': True}
    # as the route audit (DEV-BBS BBS>GUI-71): its cleaning and its loop rule (the own box in it or the BBS flag)
    from core.statistics.bbs_routes_provider import clean, norm_paths, own_in
    own = clean(src.get('own'))
    edges, nodes = set(), set()
    for item in norm_paths({'paths': list(src.get('paths') or [])[:FWD_PATHS_MAX]}):
        if own_in(item, own) or (item['seen'] is not None and item['seen'] < start):
            continue
        path = [own] + item['path'] if own else item['path']
        nodes.update(path)
        edges.update(zip(path, path[1:]))
    return {'own': [own] if own else [], 'nodes': sorted(nodes), 'edges': sorted(edges), 'empty': not nodes}


# ------------------------------------------------------------------------------------------------ drawing
def _mpl():
    """ Figure and FigureCanvasAgg, imported on the first job only """
    try:
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
    except ImportError as ex:
        raise PlotUnavailable(str(ex)) from ex
    return Figure, FigureCanvasAgg


def _title(data) -> str:
    fmt = '%d.%m.%y %H:%M'
    span = f"{time.strftime(fmt, time.localtime(data['start']))} - {time.strftime(fmt, time.localtime(data['end']))}"
    head = {'port_stat': 'Port statistics (bytes)', 'mh_paths': f"MH routes port {data.get('port', '')}",
            'fwd_paths': 'BBS forward paths'}.get(data.get('kind'), data.get('kind', ''))
    return f"PoPT {head} - {span}"


def figure(data: dict):
    """ the Figure of the data (no canvas, no pyplot) """
    Figure, _canvas = _mpl()
    fig = Figure(figsize=SIZE_IN, dpi=DPI)
    ax = fig.add_subplot(111)
    if data.get('kind') == 'port_stat':
        from datetime import datetime
        times = [datetime.fromtimestamp(b) for b in data.get('buckets') or []]
        for ser in data.get('series') or []:
            ax.plot(times, ser['values'][:len(times)], label=f"Port {ser['port']}")
        ax.set_ylabel('bytes')
        ax.grid(True, alpha=0.3)
        if data.get('series'):
            ax.legend(loc='upper left', fontsize='small')
        fig.autofmt_xdate()
    else:
        _graph(ax, data)
    ax.set_title(_title(data), fontsize='medium')
    return fig


def _graph(ax, data):
    try:
        import networkx as nx
    except ImportError as ex:
        raise PlotUnavailable(str(ex)) from ex
    graph = nx.DiGraph()
    graph.add_nodes_from(data.get('nodes') or [])
    graph.add_edges_from(tuple(e) for e in data.get('edges') or [])
    pos = nx.spring_layout(graph, seed=184)          # fixed seed: the same net draws the same picture
    own = set(data.get('own') or [])
    colors = ['#e07020' if n in own else '#4080c0' for n in graph.nodes]
    nx.draw_networkx(graph, pos=pos, ax=ax, node_color=colors, node_size=300, font_size=7, arrows=True,
                     edge_color='#888888')
    ax.axis('off')


def draw(data: dict, task: dict, path: str) -> str:
    """ the picture into path (temp file + os.replace); -> path """
    _figure_cls, canvas_cls = _mpl()
    fig = figure(data)
    try:
        canvas_cls(fig)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        try:
            fig.savefig(tmp, format=task['fmt'])
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    finally:
        fig.clear()                 # nothing of matplotlib kept (memory of a Pi 1)
    return path


def run_job(job: dict, root: str = None) -> tuple:
    """ one job (worker thread): -> (eid, ok, reason, path); never raises """
    task, data, eid = job['task'], job['data'], job.get('eid', '')
    if data.get('empty'):
        return eid, False, REASON_NO_DATA, ''
    try:
        path = target_path(task, data['end'], root)
    except (ValueError, OSError) as ex:
        logger.warning(f"Plot export {task['name']}: no file ({ex})")
        return eid, False, REASON_WRITE, ''
    try:
        draw(data, task, path)
    except PlotUnavailable:
        log_throttled(logger, logging.WARNING, 'plot_export_mpl',
                      f"Plot export {task['name']}: matplotlib fehlt / missing - not drawn")
        return eid, False, REASON_NO_MPL, ''
    except OSError as ex:
        logger.warning(f"Plot export {task['name']}: not written ({type(ex).__name__}: {ex})")
        return eid, False, REASON_WRITE, ''
    except Exception as ex:     # noqa: BLE001 - a drawing error must not end the worker
        logger.error(f"Plot export {task['name']}: not drawn ({type(ex).__name__}: {ex})", exc_info=True)
        return eid, False, REASON_DRAW, ''
    try:
        gone = prune(os.path.dirname(path), task['name'], task['keep'])
    except Exception as ex:     # noqa: BLE001 - the picture is written: the run is ok, the old files stay
        logger.warning(f"Plot export {task['name']}: old files not removed ({type(ex).__name__}: {ex})")
        gone = []
    note = f', {len(gone)} old removed' if gone else ''
    logger.info(f"Plot export {task['name']}: {os.path.basename(path)}{note}")
    return eid, True, '', path


class PlotWorker:
    """ one thread for every plot task; submit() from the scheduler round, take_results() there too """

    def __init__(self, runner=run_job):
        self._runner = runner
        self._jobs = queue.Queue(maxsize=1)
        self._results = queue.Queue()
        self._busy = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

    def submit(self, job: dict) -> bool:
        """ False while a job is drawn or waits ('plot_busy') """
        with self._lock:
            if self._stop.is_set() or self._busy.is_set():
                return False
            self._busy.set()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name='PlotExport', daemon=True)
                self._thread.start()
            self._jobs.put_nowait(job)
            return True

    def busy(self) -> bool:
        return self._busy.is_set()

    def _loop(self):
        while not self._stop.is_set():
            try:
                job = self._jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            if job is None:
                break
            try:
                result = self._runner(job)
            except Exception as ex:     # noqa: BLE001 - the runner never raises; if it does, the thread lives on
                logger.error(f'Plot export: {type(ex).__name__}: {ex}', exc_info=True)
                result = (job.get('eid', ''), False, REASON_DRAW, '')
            self._results.put(result)
            self._busy.clear()

    def take_results(self) -> list:
        out = []
        while True:
            try:
                out.append(self._results.get_nowait())
            except queue.Empty:
                return out

    def stop(self, timeout: float = STOP_JOIN_S) -> bool:
        """ the core's stop: the running draw may end (its temp file), then the thread ends; True when it did """
        self._stop.set()
        thread = self._thread
        if thread is None:
            return True
        try:
            self._jobs.put_nowait(None)
        except queue.Full:
            pass                    # a job waits: the stop flag ends the loop after it
        thread.join(timeout)
        return not thread.is_alive()
