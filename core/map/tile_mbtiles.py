"""
Map tiles from one MBTiles file the sysop puts there himself (PRIO 66 O1, mode 'mbtiles' of web.bbs.map_tiles).

MBTiles 1.3: an SQLite file with the tables (or views) 'tiles' (zoom_level, tile_column, tile_row, tile_data; rows
in TMS order, row = 2**z - 1 - y) and 'metadata' (name, value). The file is data/map_tiles_web.mbtiles - the path
comes from the code, never from a request. Where the file comes from is the sysop's decision; PoPT never
downloads it and never writes to it.

Read only: sqlite3 of the stdlib with the URI mode=ro, PRAGMA query_only and trusted_schema off (a view of the file
cannot call functions with side effects). No request to any host. A tile larger than max_bytes counts as missing
(the size is checked in SQL, the blob is never loaded then). Errors -> missing tile; the caller shows the grid.
stdlib only (Python >= 3.8), no Tk.
"""
import html
import os
import pathlib
import re
import sqlite3
import threading
import time

from cfg.constant import CFG_data_path

FILE_NAME = 'map_tiles_web.mbtiles'
ATTRIBUTION_MAX = 160           # characters shown
ZOOM_MAX = 30                   # beyond any tile scheme; a bigger value in the file is ignored
REOPEN_S = 60.0                 # file missing or broken: next try to open it after so many seconds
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
                db.execute('PRAGMA query_only = ON')
                db.execute('PRAGMA trusted_schema = OFF')
                db.execute('SELECT 1 FROM tiles LIMIT 1').fetchall()     # not an MBTiles file -> error here
            except Exception:
                db.close()
                raise
        except (OSError, sqlite3.Error, ValueError):
            self._failed = now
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
        text = _CTRL.sub(' ', html.unescape(_TAGS.sub('', value[:4 * ATTRIBUTION_MAX])))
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
