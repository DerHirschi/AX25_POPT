"""
Planner history over a restart (PRIO 69, step S1b; sketch §4: planner_cfg history_file, off by default).
Tk-free, Python 3.8.

JSON Lines under data/scheduler/history.jsonl, one planner record per line. When the next write would make
the file bigger than history_file_max_kb, it is renamed to history.jsonl.1 (the old .1 goes) - the two files
never grow without end. Nothing is written in the core tick: records wait in a buffer, flush() writes them
with the autosave (save_popt_data) and at exit. At start the last history_max records of both files are
loaded. A broken line is skipped. Local only: history_file and history_file_max_kb are never set remotely.
"""
import json
import logging
import os
import threading
from typing import List, Optional

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

HISTORY_DIR = os.path.join(CFG_data_path, 'scheduler')
HISTORY_NAME = 'history.jsonl'
FIELDS = ('ts', 'eid', 'kind', 'title', 'target', 'port_ids', 'trigger', 'result', 'reason', 'duration_ms',
          'late_s')
BUFFER_MAX = 5000                   # records waiting for a flush; more: the oldest go (no flush for hours)


def clean_record(rec) -> Optional[dict]:
    """ a record as the planner keeps it, from a file line or a listener call; None if unusable """
    if not isinstance(rec, dict):
        return None
    ts = rec.get('ts')
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not ts > 0:
        return None
    if not isinstance(rec.get('eid'), str) or not rec['eid']:
        return None
    out = dict(ts=float(ts))
    for key in ('eid', 'kind', 'title', 'target', 'trigger', 'result', 'reason'):
        out[key] = str(rec.get(key) or '')[:200]
    ports = rec.get('port_ids') or ()
    out['port_ids'] = tuple(p for p in ports if isinstance(p, int) and not isinstance(p, bool)) \
        if isinstance(ports, (list, tuple)) else ()
    for key in ('duration_ms', 'late_s'):
        val = rec.get(key, 0.0)
        out[key] = float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else 0.0
    return out


def _ends_with_newline(path: str) -> bool:
    with open(path, 'rb') as f:
        f.seek(-1, os.SEEK_END)
        return f.read(1) == b'\n'


class HistoryFile:
    def __init__(self, path: Optional[str] = None):
        self._path = path or os.path.join(HISTORY_DIR, HISTORY_NAME)
        self._lock = threading.Lock()
        self._buf = []
        self._on = False
        self._max_bytes = 256 * 1024

    @property
    def path(self) -> str:
        return self._path

    def configure(self, on: bool, max_kb: int):
        with self._lock:
            self._on = bool(on)
            self._max_bytes = max(1, int(max_kb)) * 1024
            if not self._on:
                self._buf.clear()

    def is_on(self) -> bool:
        return self._on

    def add(self, rec: dict):
        """ planner listener (core thread): buffer only """
        if not self._on:
            return
        rec = clean_record(rec)
        if rec is None:
            return
        with self._lock:
            self._buf.append(rec)
            if len(self._buf) > BUFFER_MAX:
                del self._buf[:len(self._buf) - BUFFER_MAX]

    def flush(self) -> int:
        """ write the buffer (autosave, exit); -> number of records written """
        with self._lock:
            if not self._on or not self._buf:
                self._buf.clear()
                return 0
            recs, self._buf = self._buf, []
            max_bytes = self._max_bytes
        lines = ''.join(json.dumps(dict(r, port_ids=list(r['port_ids'])), ensure_ascii=False) + '\n'
                        for r in recs)
        data = lines.encode('utf-8')
        try:
            os.makedirs(os.path.dirname(self._path) or '.', exist_ok=True)
            size = os.path.getsize(self._path) if os.path.exists(self._path) else 0
            if size and size + len(data) > max_bytes:
                os.replace(self._path, self._path + '.1')
            elif size and not _ends_with_newline(self._path):
                data = b'\n' + data            # torn last line (PoPT killed while writing): start a new line
            with open(self._path, 'ab') as f:
                f.write(data)
        except OSError as ex:
            log_throttled(logger, logging.ERROR, 'planner_history_file',
                          f"Planner: history file {self._path}: {ex!r} ({len(recs)} records lost)")
            return 0
        return len(recs)

    def load(self, limit: int) -> List[dict]:
        """ the last `limit` records of history.jsonl.1 and history.jsonl, oldest first """
        out = []
        for path in (self._path + '.1', self._path):
            try:
                with open(path, 'r', encoding='utf-8', errors='replace') as f:
                    lines = f.readlines()
            except FileNotFoundError:
                continue
            except OSError as ex:
                logger.warning(f"Planner: history file {path}: {ex!r}")
                continue
            for line in lines:
                try:
                    rec = clean_record(json.loads(line))
                except ValueError:
                    rec = None
                if rec is not None:
                    out.append(rec)
        return out[-limit:] if limit > 0 else []
