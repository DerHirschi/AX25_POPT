"""
Map tiles from one MBTiles file the sysop puts there himself (PRIO 66 O1, mode 'mbtiles' of web.bbs.map_tiles).

MBTiles 1.3: an SQLite file with the tables (or views) 'tiles' (zoom_level, tile_column, tile_row, tile_data; rows
in TMS order, row = 2**z - 1 - y) and 'metadata' (name, value). The file is data/map_tiles_web.mbtiles - the path
comes from the code, never from a request. Where the file comes from is the sysop's decision; PoPT never
downloads it and never writes to it.

Read only: sqlite3 of the stdlib with the URI mode=ro, PRAGMA query_only and trusted_schema off (a view of the file
cannot call functions with side effects); a progress handler cuts off any query after QUERY_MAX_S (a view of the
file could run forever, e.g. a recursive CTE - it would hold the lock and every tile request, or the GUI hint).
No request to any host. A tile larger than max_bytes counts as missing (the size is checked in SQL, the blob is
never loaded then). Errors -> missing tile; the caller shows the grid.
stdlib only (Python >= 3.8), no Tk.
"""
import html
import logging
import os
import pathlib
import re
import sqlite3
import threading
import time

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

FILE_NAME = 'map_tiles_web.mbtiles'
ATTRIBUTION_MAX = 160           # characters shown
ZOOM_MAX = 30                   # beyond any tile scheme; a bigger value in the file is ignored
REOPEN_S = 60.0                 # file missing or broken: next try to open it after so many seconds
QUERY_MAX_S = 0.5               # CPU brake: a query (a view of the file) running longer is cut off (SECURITY>WEB-21 S1)
PROGRESS_STEPS = 10000          # SQLite VM steps between two checks of the brake
_CTRL = re.compile(r'[\x00-\x1f\x7f]+')
_TAGS = re.compile(r'<[^>]*>')


def default_path() -> str:
    return os.path.join(CFG_data_path, FILE_NAME)


def _zoom(value):
    """ Zoom level from a metadata text or an SQL value, None if it is no integer in 0..ZOOM_MAX. """
    try:
        z = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return z if 0 <= z <= ZOOM_MAX else None


class TileMBTiles:
    def __init__(self, path: str = '', max_bytes: int = 512 * 1024, clock=time.monotonic):
        self.path = os.path.realpath(path or default_path())
        self.max_bytes = int(max_bytes)
        self._clock = clock
        self._lock = threading.Lock()
        self._db = None
        self._failed = None             # time of the last failed open
        self._started = 0.0             # time.monotonic() at the start of the running query (CPU brake)

    def _brake(self) -> int:
        """ Progress handler: non-zero cuts the query off (sqlite3.OperationalError 'interrupted'). """
        return 1 if time.monotonic() - self._started > QUERY_MAX_S else 0

    # ------------------------------------------------------------------ connection
    def _open(self):
        """ Connection or None. Called with the lock held. """
        if self._db is not None:
            return self._db
        now = self._clock()
        if self._failed is not None and now - self._failed < REOPEN_S:
            return None
        try:
            if not os.path.isfile(self.path):
                raise FileNotFoundError(self.path)
            uri = pathlib.Path(self.path).as_uri() + '?mode=ro'
            db = sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=1.0)
            try:
                db.set_progress_handler(self._brake, PROGRESS_STEPS)
                self._started = time.monotonic()
                db.execute('PRAGMA query_only = ON')
                db.execute('PRAGMA trusted_schema = OFF')
                db.execute('SELECT 1 FROM tiles LIMIT 1').fetchall()     # not an MBTiles file -> error here
            except Exception:
                db.close()
                raise
        except (OSError, sqlite3.Error, ValueError) as ex:
            self._failed = now
            if not isinstance(ex, FileNotFoundError):       # missing: the web map says so once at the start
                log_throttled(logger, logging.WARNING, ('tile_mbtiles', 'open', ex.__class__.__name__),
                              f'Map: MBTiles file not usable ({ex.__class__.__name__}) - grid only')
            return None
        self._db, self._failed = db, None
        return db

    def _query(self, sql: str, args=()):
        """ All rows or None on any error (the connection is dropped then and opened again later). """
        with self._lock:
            db = self._open()
            if db is None:
                return None
            try:
                self._started = time.monotonic()
                return db.execute(sql, args).fetchall()
            except sqlite3.Error:
                try:
                    db.close()
                except sqlite3.Error:
                    pass
                self._db, self._failed = None, self._clock()
                return None

    def close(self):
        with self._lock:
            if self._db is not None:
                try:
                    self._db.close()
                except sqlite3.Error:
                    pass
                self._db = None

    # ------------------------------------------------------------------ tiles
    def get(self, z: int, x: int, y: int):
        """ Tile bytes or None. z/x/y are XYZ (as the page asks), non-negative integers within the zoom. """
        if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (z, x, y)):
            return None
        if z > ZOOM_MAX or x >= 1 << z or y >= 1 << z:
            return None
        rows = self._query('SELECT tile_data FROM tiles WHERE zoom_level = ? AND tile_column = ? AND tile_row = ? '
                           'AND length(tile_data) BETWEEN 1 AND ? LIMIT 1',
                           (z, x, (1 << z) - 1 - y, self.max_bytes))
        if not rows:
            return None
        data = rows[0][0]
        return bytes(data) if isinstance(data, (bytes, bytearray, memoryview)) else None

    def _metadata(self) -> dict:
        rows = self._query("SELECT name, value FROM metadata WHERE name IN "
                           "('attribution', 'minzoom', 'maxzoom', 'name')")
        out = {}
        for name, value in rows or ():
            if isinstance(name, str) and isinstance(value, (str, int)):
                out[name] = value
        return out

    def attribution(self) -> str:
        """ 'attribution' of the metadata as plain text (HTML tags, entities and control characters removed, cut),
        '' if none. The page shows it with textContent only. """
        value = self._metadata().get('attribution')
        if not isinstance(value, str):
            return ''
        text = _CTRL.sub(' ', _TAGS.sub('', html.unescape(_TAGS.sub('', value[:4 * ATTRIBUTION_MAX]))))
        return ' '.join(text.split())[:ATTRIBUTION_MAX]

    def zoom_range(self):
        """ (min, max) zoom of the file: from the metadata, else from the tiles; None if unknown or not readable. """
        meta = self._metadata()
        low, high = _zoom(meta.get('minzoom')), _zoom(meta.get('maxzoom'))
        if low is None or high is None:
            rows = self._query('SELECT MIN(zoom_level), MAX(zoom_level) FROM tiles')
            if not rows:
                return None
            low, high = _zoom(rows[0][0]), _zoom(rows[0][1])
        if low is None or high is None or low > high:
            return None
        return low, high

    def exists(self) -> bool:
        return os.path.isfile(self.path)

    def readable(self) -> bool:
        return self._query('SELECT 1 FROM tiles LIMIT 1') is not None
