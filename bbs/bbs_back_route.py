"""
PRIO 154 T2 (bbs_forward.md 3.26, SECURITY>BBS-103): PN back route - per origin box the forward partners whose
sessions delivered PN from it. Pure: no Tk, no DB, no core; clock injectable. One file data/bbs/back_route.json,
0600, written atomically, at most once a minute (and at the stop).

    data = {origin: {partner: [last epoch, n]}}

Bounds: ORIGIN_PARTNERS partners per origin (the oldest goes), ORIGINS_MAX origins (the origin with the oldest
last goes), PARTNER_ORIGINS origins per partner (SOLL 2: when a partner is full its own oldest entry goes, never
one of another partner). An entry counts for KEEP_DAYS after its last. A change of the winning partner of an
origin logs one INFO line (SOLL 1). State of this station only: never exported, imported, sent or written remotely.
"""
import json
import logging
import os
import re
import tempfile
import threading
import time

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import BBS_LOG

FILE_NAME = 'back_route.json'
FILE_MAX = 512 * 1024
KEEP_DAYS = 30
ORIGIN_PARTNERS = 3
ORIGINS_MAX = 2000
PARTNER_ORIGINS = 1000
SAVE_EVERY_S = 60
DAY = 86400.0
CALL_RE = re.compile(r'^[A-Z0-9]{3,6}\Z')


def base(call) -> str:
    return str(call or '').strip().upper().split('.')[0].split('-')[0]


def valid(call) -> bool:
    return bool(CALL_RE.match(call or '')) and any(c.isdigit() for c in call) and any(c.isalpha() for c in call)


def _clean(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError('not a table')
    out = {}
    for origin, parts in raw.items():
        if not (isinstance(origin, str) and valid(origin) and isinstance(parts, dict)):
            raise ValueError('bad origin')
        row = {}
        for partner, val in parts.items():
            if not (isinstance(partner, str) and valid(partner) and isinstance(val, list) and len(val) == 2
                    and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in val)):
                raise ValueError('bad partner')
            row[partner] = [float(val[0]), int(val[1])]
        if row:
            out[origin] = row
    return out


class BackRoute:
    def __init__(self, folder: str, clock=time.time, persist: bool = True):
        self._folder = folder
        self._clock = clock
        self._persist = persist
        self._lock = threading.Lock()
        self._data = {}
        self._dirty = False
        self._saved_at = 0.0
        self._change_log = Throttle(60.0)      # one change line per origin and minute (SECURITY>BBS-104)
        if persist:
            self._load()
        with self._lock:
            self._prune(self._clock())

    # ------------------------------------------------------------------ learn
    def note(self, origin, partner, now: float = None) -> bool:
        """ a stored PN from origin came over partner (the session). False if not learned (bad calls). """
        origin, partner = base(origin), base(partner)
        if not (valid(origin) and valid(partner)) or origin == partner:
            return False
        now = self._clock() if now is None else float(now)
        with self._lock:
            before = self._winner(origin, now)
            row = self._data.setdefault(origin, {})
            last, n = row.get(partner, [0.0, 0])
            row[partner] = [max(now, last), n + 1]
            if len(row) > ORIGIN_PARTNERS:
                del row[min(row, key=lambda p: (row[p][0], p))]
            self._limit_partner(partner, origin)
            self._limit_origins(origin)
            after = self._winner(origin, now)
            self._dirty = True
        if before and after != before:
            # SECURITY>BBS-103 SOLL 1: the log is the history; per origin at most one line a minute, the next one
            # says how many changes were left out (BBS-104), an own throttle so no other key hides it
            log_throttled(BBS_LOG, logging.INFO, origin, f'BBS back route: PN to {origin} now over {after} '
                                                         f'(before {before})', throttle=self._change_log)
        return True

    def _limit_partner(self, partner: str, keep: str):
        mine = [(o, r[partner][0]) for o, r in self._data.items() if partner in r]
        while len(mine) > PARTNER_ORIGINS:
            origin = min((x for x in mine if x[0] != keep), key=lambda x: (x[1], x[0]))[0]
            del self._data[origin][partner]
            if not self._data[origin]:
                del self._data[origin]
            mine = [x for x in mine if x[0] != origin]

    def _limit_origins(self, keep: str):
        while len(self._data) > ORIGINS_MAX:
            origin = min((o for o in self._data if o != keep),
                         key=lambda o: (max(v[0] for v in self._data[o].values()), o))
            del self._data[origin]

    def _prune(self, now: float):
        limit = now - KEEP_DAYS * DAY
        for origin in list(self._data):
            row = {p: v for p, v in self._data[origin].items() if v[0] >= limit}
            if row:
                self._data[origin] = row
            else:
                del self._data[origin]

    def keep_only(self, partners) -> int:
        """ the partners of the config: entries of others (a partner removed) go; the number dropped """
        keep = {base(p) for p in partners or ()}
        n = 0
        with self._lock:
            for origin in list(self._data):
                for partner in [p for p in self._data[origin] if p not in keep]:
                    del self._data[origin][partner]
                    n += 1
                if not self._data[origin]:
                    del self._data[origin]
            self._dirty = self._dirty or bool(n)
        return n

    # ------------------------------------------------------------------ read
    def _winner(self, origin: str, now: float) -> str:
        got = self._partners(origin, now)
        return got[0][0] if got else ''

    def _partners(self, origin: str, now: float) -> list:
        limit = now - KEEP_DAYS * DAY
        row = self._data.get(origin) or {}
        return sorted(((p, v[0], v[1]) for p, v in row.items() if v[0] >= limit), key=lambda x: (-x[1], x[0]))

    def partners(self, origin, now: float = None) -> list:
        """ [(partner, last, n)] newer than KEEP_DAYS, the newest first """
        now = self._clock() if now is None else float(now)
        with self._lock:
            return self._partners(base(origin), now)

    def count(self) -> int:
        with self._lock:
            return len(self._data)

    # ------------------------------------------------------------------ file
    def _path(self) -> str:
        return os.path.join(self._folder, FILE_NAME)

    def _load(self):
        path = self._path()
        try:
            if not os.path.isfile(path):
                return
            if os.path.getsize(path) > FILE_MAX:
                raise ValueError('file too big')
            with open(path, 'r', encoding='ascii') as f:
                self._data = _clean(json.load(f))
        except (OSError, ValueError, TypeError, AttributeError) as ex:
            BBS_LOG.warning(f'BBS back route: {FILE_NAME} not read, set aside as {FILE_NAME}.bad, it starts empty '
                            f'({ex!r})')
            self._data = {}
            try:
                os.replace(path, path + '.bad')
            except OSError:
                pass            # cannot move it: the next save overwrites it, nothing of it was taken over

    def save(self, force: bool = False) -> bool:
        """ at most once a minute (force: at the stop); False if nothing was written """
        now = self._clock()
        with self._lock:
            if not self._persist or not self._dirty or (not force and now - self._saved_at < SAVE_EVERY_S):
                return False
            self._prune(now)
            text = json.dumps(self._data, separators=(',', ':'), sort_keys=True)
            self._dirty, self._saved_at = False, now
        try:
            os.makedirs(self._folder, mode=0o700, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix='.back_route.', dir=self._folder)
            try:
                if hasattr(os, 'fchmod'):
                    os.fchmod(fd, 0o600)
                with os.fdopen(fd, 'w', encoding='ascii') as f:
                    f.write(text)
                os.replace(tmp, self._path())
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass            # the temp file is gone already; the error that matters is raised below
                raise
        except OSError as ex:
            with self._lock:
                self._dirty = True
            log_throttled(BBS_LOG, logging.WARNING, 'back_route_save', f'BBS back route: {FILE_NAME} not written: '
                                                                        f'{ex!r}')
            return False
        return True
