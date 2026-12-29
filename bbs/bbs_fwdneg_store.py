"""
PRIO 127 a F4 (R75, spec bbs_netx.md 3.1, bbs_fwdneg.md 6.3): the FWDNEG drafts and the last results over a
restart. Before, the drafts lived in memory only: a restart between the negotiation and the sysop's click lost them.

One JSON file in the BBS data folder (bbs_fwdneg.json), mode 0600, written atomically. Bounded: at most DRAFTS_MAX
drafts (one per call, a draft expires after DRAFT_DAYS days) and the last RESULTS_MAX results, the file at most
FILE_MAX bytes. Only the fields of a draft and a result are kept (a whitelist): never an S&F password, a one-time
code or a challenge - they are never in a draft, and the whitelist keeps it so. A damaged file is set aside
(<name>.broken-<ts>) and the box starts empty, with one log line.
Thread safe; the write runs in a small daemon thread (never the Tk thread, never the core tasker waiting for fsync),
flush() writes at once (the BBS stop). Tk-free, stdlib and the BBS log only.
"""
import json
import os
import threading
import time

from bbs.bbs_fwdneg import checked_call
from cfg.logger_config import BBS_LOG

FILE_NAME = 'bbs_fwdneg.json'
FILE_MAX = 256 * 1024
FILE_MODE = 0o600
VERSION = 1
DRAFTS_MAX = 20
DRAFT_DAYS = 14
RESULTS_MAX = 50
WRITER = 'BBS fwdneg store'

DRAFT_KEYS = {'call': str, 'side': str, 'haddr': str, 'path': list, 'bin': list, 'pn': bool, 'bl': bool,
              'dist_out': list, 'topic_out': list, 'window': str, 'source': str, 'time': float,
              'loc': str}             # T4 (bbs_netx.md 3.11.4): the partner's NEG LOC, checked
RESULT_KEYS = {'call': str, 'side': str, 'result': str, 'time': float}
TEXT_MAX = 64                   # an H address is at most 64 characters; every text value is cut to this
LIST_MAX = 20                   # items of a list value (a path, distributors, topics)


def _value(value, kind):
    if kind is bool:
        return value is True
    if kind is float:
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0
    if kind is list:
        items = value if isinstance(value, (list, tuple)) else []
        return [_text(v) for v in items[:LIST_MAX] if isinstance(v, str)]
    return _text(value)


def _text(value) -> str:
    text = value if isinstance(value, str) else ''
    return ''.join(ch for ch in text if ch.isprintable())[:TEXT_MAX]


def clean(entry, keys: dict) -> dict:
    """ only the whitelisted fields, each in its type; {} for anything but a dict with a call """
    if not isinstance(entry, dict):
        return {}
    out = {key: _value(entry.get(key), kind) for key, kind in keys.items()}
    out['call'] = checked_call(out['call'])            # SECURITY>BBS-90 2: only a valid call, without SSID
    return out if out['call'] else {}


class FwdNegStore:
    def __init__(self, folder: str, clock=time.time, persist: bool = True):
        self._folder = folder
        self._clock = clock
        self._persist = persist
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._drafts = []
        self._results = []
        self._gen = 0               # changes; a writer writes only a newer state than the file has
        self._written = 0
        if persist:
            self._load()

    @property
    def path(self) -> str:
        return os.path.join(self._folder, FILE_NAME)

    # ------------------------------------------------------------------ read
    def _load(self):
        path = self.path
        try:
            if os.path.getsize(path) > FILE_MAX:
                raise ValueError(f'larger than {FILE_MAX} bytes')
            with open(path, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or data.get('v') != VERSION:
                raise ValueError('not in the known form')
            drafts = [clean(d, DRAFT_KEYS) for d in data.get('drafts') or [] if isinstance(d, dict)]
            results = [clean(r, RESULT_KEYS) for r in data.get('results') or [] if isinstance(r, dict)]
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, AttributeError) as ex:
            self._set_aside(path, ex)
            return
        self._drafts = self._fresh([d for d in drafts if d])[-DRAFTS_MAX:]
        self._results = [r for r in results if r][-RESULTS_MAX:]
        if self._drafts:
            BBS_LOG.info(f'FWDNEG: {len(self._drafts)} draft(s) taken from the last run')

    def _set_aside(self, path: str, ex: Exception):
        broken = f'{path}.broken-{int(self._clock())}'
        try:
            os.replace(path, broken)
            where = f'set aside as {os.path.basename(broken)}'
        except OSError as ex2:
            where = f'not set aside ({type(ex2).__name__})'
        BBS_LOG.warning(f'FWDNEG: {path} not readable ({type(ex).__name__}: {str(ex)[:80]}), {where}, '
                        f'starting without drafts')

    def _fresh(self, drafts: list) -> list:
        oldest = self._clock() - DRAFT_DAYS * 86400
        return [d for d in drafts if d.get('time', 0) >= oldest]

    def drafts(self) -> list:
        with self._lock:
            before = len(self._drafts)
            self._drafts = self._fresh(self._drafts)
            if len(self._drafts) != before:
                self._changed()
            return [dict(d) for d in self._drafts]

    def results(self) -> list:
        with self._lock:
            return [dict(r) for r in self._results]

    # ------------------------------------------------------------------ change
    def add_draft(self, draft: dict) -> dict:
        entry = clean(dict(draft or {}, time=self._clock()), DRAFT_KEYS)
        if not entry:
            return {}
        with self._lock:
            drafts = [d for d in self._fresh(self._drafts) if d['call'] != entry['call']]
            self._drafts = (drafts + [entry])[-DRAFTS_MAX:]
            self._changed()
        self._save_soon()
        return dict(entry)

    def drop_draft(self, call: str) -> bool:
        call = str(call or '').upper()
        with self._lock:
            before = len(self._drafts)
            self._drafts = [d for d in self._drafts if d['call'] != call]
            dropped = len(self._drafts) != before
            if dropped:
                self._changed()
        if dropped:
            self._save_soon()
        return dropped

    def add_result(self, call: str, side: str, result: str) -> dict:
        entry = clean({'call': call, 'side': side, 'result': result, 'time': self._clock()}, RESULT_KEYS)
        if not entry:
            return {}
        with self._lock:
            self._results = (self._results + [entry])[-RESULTS_MAX:]
            self._changed()
        self._save_soon()
        return dict(entry)

    def _changed(self):
        self._gen += 1

    # ------------------------------------------------------------------ write
    def _save_soon(self):
        if not self._persist:
            return
        threading.Thread(target=self.flush, name=WRITER, daemon=True).start()

    def flush(self) -> bool:
        """ write the state if it is newer than the file; True when the file has it """
        if not self._persist:
            return True
        with self._write_lock:
            with self._lock:
                gen = self._gen
                if gen <= self._written:
                    return True
                data = json.dumps({'v': VERSION, 'drafts': self._drafts, 'results': self._results},
                                  sort_keys=True).encode('utf-8')
            if len(data) > FILE_MAX:
                BBS_LOG.warning(f'FWDNEG: {len(data)} bytes, over {FILE_MAX}: not written')
                return False
            from cfg.cfg_fnc import write_file_atomic
            try:
                os.makedirs(self._folder or '.', exist_ok=True)
                write_file_atomic(self.path, lambda fh: fh.write(data), mode=FILE_MODE)
            except OSError as ex:
                BBS_LOG.warning(f'FWDNEG: {self.path} not written: {ex!r}')
                return False
            self._written = gen
            return True
