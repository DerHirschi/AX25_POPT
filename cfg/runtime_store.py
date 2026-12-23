"""
Runtime data files (Autosave V2, DEV-Config S1; plan DEV-Config/berichte/BAUPLAN_V2_LAUFZEITDATEN.md).

Large runtime data (APRS node tables, tracer, message pool, ...) leaves popt_cfg.popt and gets
its own file. Its owner works on it under the file's own lock; the autosave only hands a save
request to the background writer (cfg/cfg_writer.py). With BackgroundFileWriter.submit_producer()
(Cleanup S0) the data is pickled in the writer thread under the owner's lock, so neither the core
tasker nor the Tk thread waits for it. Without it the bytes are produced in the caller's thread.
Only changed data is written.

    store = POPT_CFG.runtime_file('aprs')
    with store.locked() as data:        # dict
        data['aprs_node_tab'][call] = node
        store.mark_changed()

Migration (move_keys): keys of an old popt_cfg.popt are copied into the runtime file. The new
file is written first, the keys leave the main config afterwards (next save of the main config).
A crash in between keeps them in the old file and the next start repeats the move (idempotent).
If both exist (V2 -> older PoPT version -> V2), they are merged without losing newer data:
tables of MERGE_RULES entry by entry by reception time, otherwise dicts key by key, lists and
deques united without duplicates, counters max(). The backup of the move includes the runtime
files (cfg/cfg_backup.py).

Core module: no tkinter, Python >= 3.8.
"""
import contextlib
import datetime
import pickle
import shutil
import threading
from collections import deque, namedtuple

from cfg.cfg_fnc import CFG_SECRET_MODE, write_file_atomic
from cfg.constant import CFG_data_path
from cfg.default_config import getNew_aprs_runtime
from cfg.logger_config import logger

# name -> RuntimeSpec. Filled by the steps that move data (S2: 'aprs'). Empty in S1: nothing moves.
#   filename: in data/;  factory(): default content (dict);
#   keys: paths in the main config, ('key',) or ('section', 'key'); stored under the last element
RuntimeSpec = namedtuple('RuntimeSpec', 'filename factory keys')
RUNTIME_FILES = {
    # S2, DEV-APRS: APRS node/IGate tables, tracer and message pool (ax25aprs/aprs_runtime.py)
    'aprs': RuntimeSpec('aprs_runtime.popt', getNew_aprs_runtime, (
        ('aprs_node_tab',),
        ('aprs_IGate_tab',),
        ('aprs_ais', 'be_tracer_traced_packets'),
        ('aprs_ais', 'be_tracer_alarm_hist'),
        ('aprs_ais', 'aprs_msg_pool'),
        ('aprs_ais', 'aprs_msg_ack_c'),
    )),
}


class RuntimeFile:
    def __init__(self, name: str, filename: str, factory=dict):
        self.name = name
        self.filename = filename
        self._factory = factory
        self._lock = threading.RLock()
        self._data = factory()
        # change counters: changed while _change_gen != _saved_gen (N1: retry after a failed write)
        self._change_gen = 0
        self._produced_gen = 0
        self._saved_gen = 0
        # G1 (review R17): one write of the file at a time; an older state never replaces a newer
        # one (writer thread after a shutdown timeout vs. synchronous save)
        self._file_lock = threading.Lock()
        self._file_gen = 0              # change number of the state in the file
        self._tls = threading.local()   # change number of the bytes this thread produced
        self.loaded = False             # True if the file existed and was read

    @property
    def path(self) -> str:
        return CFG_data_path + self.filename

    # ------------------------------------------------------------------
    # owner API
    @contextlib.contextmanager
    def locked(self):
        """ The data under the file's lock. Call mark_changed() after a change. """
        with self._lock:
            yield self._data

    def mark_changed(self):
        with self._lock:
            self._change_gen += 1

    @property
    def changed(self) -> bool:
        with self._lock:
            return self._change_gen != self._saved_gen

    def replace(self, data):
        with self._lock:
            self._data = data
            self._change_gen += 1

    # ------------------------------------------------------------------
    # file
    def load(self) -> bool:
        """ Read the file. Missing: default content. Unreadable: default content, the file stays
        untouched until the next save (ERROR). Returns True if the file was read. """
        try:
            with open(self.path, 'rb') as file:
                data = pickle.load(file)
        except FileNotFoundError:
            data = None
        except Exception as ex:
            logger.error(f'Runtime data {self.name}: {self.filename} not readable: {ex!r} - '
                         f'starting empty, copy: {self._keep_bad_copy()}')
            data = None
        with self._lock:
            self.loaded = isinstance(data, dict)
            if data is not None and not self.loaded:
                logger.error(f'Runtime data {self.name}: {self.filename} has no dict '
                             f'({type(data).__name__}) - starting empty, copy: {self._keep_bad_copy()}')
            base = self._factory()
            if self.loaded and isinstance(base, dict):
                base.update(data)       # keys of newer defaults are added
            elif self.loaded:
                base = data
            self._data = base
            self._change_gen = self._saved_gen = self._produced_gen = 0
        return self.loaded

    def _keep_bad_copy(self) -> str:
        """ Copy of an unreadable file before the next save replaces it: <file>.bad-<time> """
        target = '{}.bad-{}'.format(self.path, datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
        try:
            shutil.copy2(self.path, target)
        except OSError as ex:
            return f'not possible ({ex!r})'
        return target

    def _produce(self):
        """ Bytes of the current data if changed, else None. Runs in the writer thread
        (submit_producer) or in the caller's thread. The data counts as changed until
        written() confirms the write, so a failed write is repeated by the next save. """
        with self._lock:
            if self._change_gen == self._saved_gen:
                return None
            raw = pickle.dumps(self._data, 2)
            self._produced_gen = self._change_gen
            self._tls.gen = self._change_gen
            return raw

    def take_thread_gen(self):
        """ Change number of the bytes the calling thread produced last (None: unknown, e.g.
        bytes from another thread). The writer thread calls it right before writing. """
        gen = getattr(self._tls, 'gen', None)
        self._tls.gen = None
        return gen

    def write_file(self, write, gen=None) -> bool:
        """ Writes with write() (callable that writes the file) unless the file already holds a
        newer state than gen (None: unknown, always written). Confirms the write (written()).
        Returns False if skipped as older. """
        with self._file_lock:
            if gen is not None and gen < self._file_gen:
                logger.debug(f'Runtime data {self.name}: older state #{gen} not written, '
                             f'#{self._file_gen} is in the file')
                return False
            write()
            if gen is not None:
                self._file_gen = gen
        self.written(gen)
        return True

    def written(self, gen=None):
        """ The bytes of change number gen (default: of the last _produce()) are in the file. """
        with self._lock:
            self._saved_gen = max(self._saved_gen, self._produced_gen if gen is None else gen)

    def request_save(self, writer) -> bool:
        """ Hand a save to the background writer if the data changed. Never blocks long. """
        if not self.changed:
            return False
        submit_producer = getattr(writer, 'submit_producer', None)
        if submit_producer is not None:
            submit_producer(self.path, self._produce)
            return True
        raw = self._produce()           # writer without S0: bytes from this thread
        if raw is None:
            return False
        writer.submit(self.path, raw)
        return True

    def save_now(self) -> bool:
        """ Synchronous save if changed (migration, shutdown). Raises if writing fails;
        then the data counts as changed again. """
        raw = self._produce()
        if raw is None:
            return False
        gen = self.take_thread_gen()
        self.write_file(lambda: write_file_atomic(self.path, lambda file: file.write(raw), mode=CFG_SECRET_MODE), gen)
        return True


# ----------------------------------------------------------------------
# migration helpers
def _get_path(config: dict, path):
    """ (found, value) of a key path in the config """
    node = config
    for key in path[:-1]:
        node = node.get(key) if isinstance(node, dict) else None
    if isinstance(node, dict) and path[-1] in node:
        return True, node[path[-1]]
    return False, None


def _pop_path(config: dict, path):
    node = config
    for key in path[:-1]:
        node = node.get(key) if isinstance(node, dict) else None
    if isinstance(node, dict):
        node.pop(path[-1], None)


def _time_of(entry, paths):
    for path in paths:
        node = entry
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        if node is not None:
            return node
    return None


def _newer(t_old, t_cur) -> bool:
    """ True only if both are datetimes and t_old is later (APRS>CONFIG-4) """
    return (isinstance(t_old, datetime.datetime) and isinstance(t_cur, datetime.datetime)
            and t_old > t_cur)


def newest_by(*paths, time_fn=None):
    """ Merge rule for tables {key: entry}: per key the whole entry with the newer time wins
    (time at the first of the paths found, or time_fn(entry)); entries are never mixed.
    Without two comparable datetimes the runtime file wins. Keys of one side only are kept. """
    get_time = time_fn or (lambda entry: _time_of(entry, paths))

    def merge(current, old):
        if not isinstance(current, dict) or not isinstance(old, dict):
            return current
        merged = dict(old)
        for key, entry in current.items():
            if key in old and _newer(get_time(old[key]), get_time(entry)):
                continue
            merged[key] = entry
        return merged
    return merge


def union_runtime_wins(current, old):
    """ Merge rule: dict union, the runtime file wins on equal keys (no recursion) """
    if not isinstance(current, dict) or not isinstance(old, dict):
        return current
    merged = dict(old)
    merged.update(current)
    return merged


def _last_rx_time(packets):
    try:
        return packets[-1].get('rx_time')
    except (IndexError, AttributeError, TypeError):
        return None


# stored key -> merge(current, old); rules of DEV-APRS (APRS>CONFIG-4). Other keys: _merge_value.
MERGE_RULES = {
    'aprs_node_tab': newest_by(('rx_time',)),
    'aprs_IGate_tab': newest_by(('last', 'rx_time')),
    'be_tracer_traced_packets': newest_by(time_fn=_last_rx_time),   # deque per path
    'be_tracer_alarm_hist': union_runtime_wins,
}


def _merge_value(current, old, name=None):
    """ Merge without losing newer data: MERGE_RULES[name], else dicts key by key (recursive),
    lists and deques united (items only in the old value appended), numbers max(), otherwise
    the value of the runtime file. """
    rule = MERGE_RULES.get(name)
    if rule is not None:
        return rule(current, old)
    if isinstance(current, dict) and isinstance(old, dict):
        merged = dict(old)
        for key, value in current.items():
            merged[key] = _merge_value(value, old[key]) if key in old else value
        return merged
    if isinstance(current, (list, deque)) and isinstance(old, (list, deque)):
        extra = [item for item in old if item not in current]
        if isinstance(current, deque):
            return deque(list(current) + extra, maxlen=current.maxlen)
        return list(current) + extra
    if (isinstance(current, (int, float)) and isinstance(old, (int, float))
            and not isinstance(current, bool) and not isinstance(old, bool)):
        return max(current, old)
    return current


def move_keys(config: dict, store: RuntimeFile, keys, backup=None) -> int:
    """
    Moves the key paths from the main config into store (see module doc). The store is loaded
    already. backup(): called once before the first change (copy of the config files).
    Returns the number of moved keys; 0 if nothing was there. Raises if the store cannot be
    written: then the keys stay in the main config.
    """
    found = []
    for path in keys:
        ok, value = _get_path(config, path)
        if ok and not value:
            _pop_path(config, path)     # empty (e.g. a default added again): nothing to move
        elif ok:
            found.append((path, value))
    if not found:
        return 0
    if backup is not None:
        backup()
    with store.locked() as data:
        for path, value in found:
            name = path[-1]
            if store.loaded and name in data:
                data[name] = _merge_value(data[name], value, name)
            else:
                data[name] = value
        store.mark_changed()
    store.save_now()                    # new file first ...
    for path, value in found:           # ... then out of the main config
        _pop_path(config, path)
        size = len(value) if hasattr(value, '__len__') else 1
        logger.info(f'Main CFG: {"/".join(path)} moved to {store.filename} ({size} entries)')
    return len(found)
