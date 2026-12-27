"""Disk cache for map tiles (PRIO 27, DEV-GUI; moved here from gui/MapView for the web map, PRIO 66).

Tk-free. Used from the tile threads of SafeTkinterMapView and by the web map (web/api_map.py, peek only:
never a request to the tile server from there). Any thread, internally locked.

* Files: <root>/<server>/<z>/<x>/<y>.img (raw tile bytes) and <y>.json (validators and expiry).
* Fresh for max(Cache-Control max-age / Expires, MIN_FRESH_S); OSM Tile Usage Policy asks for >= 7 days.
* Expired tile: conditional request (If-None-Match / If-Modified-Since); 304 keeps the cached bytes.
  Server or network down: the stale tile is served instead of an empty one.
* Size limit with LRU: the file mtime is the last use (touched at most once per TOUCH_S),
  over the limit the oldest tiles go until LOW_WATER of the limit is left.
* 'no-store' from the server is respected (tile not written).
* One request per tile at a time (PRIO 101 N177.3): a thread that wants a tile another thread is fetching
  waits for that answer instead of asking the server again - two map windows, or worker and pre-cache thread
  of one map, never load the same tile twice.
Python >= 3.8, no new dependency (requests is already one).
"""
import email.utils
import hashlib
import json
import logging
import os
import re
import threading
import time
from urllib.parse import urlsplit

from cfg.logger_config import logger
from cfg.log_helpers import log_throttled

MIN_FRESH_S = 7 * 24 * 3600
DEFAULT_LIMIT_MB = 500
LIMIT_KEY = 'gui_parm_map_tile_cache_mb'        # gui_main_parm; missing -> DEFAULT_LIMIT_MB, 0 -> cache off
TOUCH_S = 3600
LOW_WATER = 0.9
TIMEOUT_S = 10
# OSM Tile Usage Policy: identify the application with a contact (GUI map and web map, moved here for PRIO 66 K3).
# The mail address is the public project contact from the README (set by the project owner, dcae5fbb) - keep it.
USER_AGENT = "PoPT/2.x (AX25 Packet Terminal; https://github.com/DerHirschi/AX25_POPT; contact: cb0saw@e-mail.de)"

_MAX_AGE = re.compile(r'(?:^|[,\s])max-age\s*=\s*"?(\d+)', re.IGNORECASE)


def expiry_of(headers, now: float) -> float:
    """Absolute expiry time from response headers, at least now + MIN_FRESH_S."""
    headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    fresh = 0.0
    match = _MAX_AGE.search(headers.get('cache-control', ''))
    if match:
        fresh = float(match.group(1))
    elif headers.get('expires'):
        try:
            fresh = email.utils.parsedate_to_datetime(headers['expires']).timestamp() - now
        except (TypeError, ValueError, IndexError, OverflowError):
            fresh = 0.0
    return now + max(fresh, MIN_FRESH_S)


def no_store(headers) -> bool:
    for key, value in (headers or {}).items():
        if str(key).lower() == 'cache-control' and 'no-store' in str(value).lower():
            return True
    return False


def server_dir_name(url_template: str) -> str:
    """Folder name of one tile server: host plus a short hash of the template (no path tricks)."""
    host = re.sub(r'[^A-Za-z0-9.-]', '_', urlsplit(url_template).hostname or 'tiles') or 'tiles'
    return f"{host[:60]}_{hashlib.sha1(url_template.encode('utf-8')).hexdigest()[:8]}"


def _requests_get(url: str, headers: dict, timeout: float):
    import requests
    resp = requests.get(url, headers=headers, timeout=timeout)
    return resp.status_code, dict(resp.headers), resp.content


class TileDiskCache:
    def __init__(self, root: str, limit_bytes: int, http_get=_requests_get, clock=time.time):
        self.root = root
        self.limit = max(0, int(limit_bytes))
        self._http_get = http_get
        self._clock = clock
        self._lock = threading.Lock()
        self._index = None                  # img path -> [size incl. meta, last use]; built on first use
        self._total = 0
        self._flight = {}                   # url -> _Flight of the request running for it
        self.stats = dict(hit=0, revalidated=0, fetched=0, stale=0, evicted=0, failed=0, joined=0)

    # ------------------------------------------------------------------ public
    def get(self, url_template: str, zoom: int, x: int, y: int, user_agent: str):
        """Tile bytes (cache or server), None if neither has it. Any thread."""
        url = url_template.replace('{x}', str(x)).replace('{y}', str(y)).replace('{z}', str(zoom))
        img_path = self._path(url_template, zoom, x, y) if self.limit else ''
        if img_path:
            data, meta = self._read(img_path)
            if data is not None and meta.get('expires', 0) > self._clock():
                self._count('hit')
                self._touch(img_path, self._clock())
                return data
        with self._lock:
            flight = self._flight.get(url)
            owner = flight is None
            if owner:
                flight = self._flight[url] = _Flight()
        if not owner:
            self._count('joined')
            if flight.done.wait(2 * TIMEOUT_S + 1):
                return flight.result
            return self._read(img_path)[0] if img_path else None    # the other request hangs: no second one
        try:
            flight.result = self._load(url, img_path, user_agent)
            return flight.result
        finally:
            with self._lock:
                self._flight.pop(url, None)
            flight.done.set()

    def _load(self, url, img_path, user_agent):
        """The one request for url (see get). img_path '' = cache off."""
        if not img_path:
            return self._fetch(url, {'User-Agent': user_agent})[1]
        data, meta = self._read(img_path)        # again: an earlier request may have just written it
        now = self._clock()
        if data is not None and meta.get('expires', 0) > now:
            self._count('hit')
            return data
        headers = {'User-Agent': user_agent}
        if data is not None:
            if meta.get('etag'):
                headers['If-None-Match'] = meta['etag']
            if meta.get('last_modified'):
                headers['If-Modified-Since'] = meta['last_modified']
        status, body, resp_headers = self._fetch(url, headers, with_headers=True)
        if status == 304 and data is not None:
            self._count('revalidated')
            meta['expires'] = expiry_of(resp_headers, now)
            self._write(img_path, None, meta, now)
            return data
        if status == 200 and body:
            self._count('fetched')
            if not no_store(resp_headers):
                self._write(img_path, body, self._meta_of(resp_headers, now), now)
            return body
        if data is not None:
            self._count('stale')
            return data
        return None

    def peek(self, url_template: str, zoom: int, x: int, y: int):
        """Tile bytes from the disk only, expired or not; None if not cached. Never asks the server.
        For the web map in 'cache' mode (PRIO 66 K2): offline, no request to any other host. Any thread."""
        if not self.limit:
            return None
        img_path = self._path(url_template, zoom, x, y)
        data, _meta = self._read(img_path)
        if data is None:
            return None
        self._count('hit')
        self._touch(img_path, self._clock())
        return data

    def size(self) -> int:
        with self._lock:
            self._ensure_index()
            return self._total

    # ------------------------------------------------------------------ internals
    def _count(self, key):
        with self._lock:
            self.stats[key] += 1

    def _path(self, url_template, zoom, x, y) -> str:
        return os.path.join(self.root, server_dir_name(url_template), str(int(zoom)), str(int(x)), f"{int(y)}.img")

    @staticmethod
    def _meta_path(img_path: str) -> str:
        return img_path[:-4] + '.json'

    def _meta_of(self, headers, now) -> dict:
        low = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        return dict(expires=expiry_of(headers, now), etag=low.get('etag', ''),
                    last_modified=low.get('last-modified', ''))

    def _fetch(self, url, headers, with_headers=False):
        try:
            status, resp_headers, body = self._http_get(url, headers, TIMEOUT_S)
        except Exception as e:
            self._count('failed')
            log_throttled(logger, logging.WARNING, 'map_tile_request', f"Map: tile request failed: {e}")
            status, resp_headers, body = 0, {}, None
        if status not in (200, 304):
            body = None
        if with_headers:
            return status, body, resp_headers
        return status, body

    def _read(self, img_path):
        try:
            with open(self._meta_path(img_path), 'r', encoding='utf-8') as f:
                meta = json.load(f)
            with open(img_path, 'rb') as f:
                data = f.read()
            if not isinstance(meta, dict) or not data:
                return None, {}
            return data, meta
        except (OSError, ValueError):
            return None, {}

    def _touch(self, img_path, now):
        with self._lock:
            self._ensure_index()
            entry = self._index.get(img_path)
            if entry is None or now - entry[1] < TOUCH_S:
                return
            entry[1] = now
        try:
            os.utime(img_path, (now, now))
        except OSError:
            pass                                    # only the LRU order on disk: the index has the new time

    def _write(self, img_path, data, meta, now):
        """data None: only the meta file (304). Atomic per file (tmp + replace)."""
        try:
            os.makedirs(os.path.dirname(img_path), exist_ok=True)
            if data is not None:
                self._atomic(img_path, data)
            self._atomic(self._meta_path(img_path), json.dumps(meta).encode('utf-8'))
            os.utime(img_path, (now, now))
            size = os.path.getsize(img_path) + os.path.getsize(self._meta_path(img_path))
        except OSError as e:
            log_throttled(logger, logging.WARNING, 'map_tile_disk', f"Map: tile cache write failed: {e!r}")
            return
        with self._lock:
            self._ensure_index()
            old = self._index.get(img_path)
            self._total += size - (old[0] if old else 0)
            self._index[img_path] = [size, now]
            victims = self._victims()
        for path in victims:
            self._remove(path)

    @staticmethod
    def _atomic(path, data: bytes):
        tmp = f"{path}.{threading.get_ident()}.tmp"
        with open(tmp, 'wb') as f:
            f.write(data)
        os.replace(tmp, path)

    def _ensure_index(self):
        """Lock held. One scan of the cache folder on first use."""
        if self._index is not None:
            return
        self._index, self._total = {}, 0
        for folder, _dirs, files in os.walk(self.root):
            for name in files:
                path = os.path.join(folder, name)
                if name.endswith('.tmp'):
                    try:
                        os.remove(path)             # left over from a crash
                    except OSError:
                        pass                        # not ours to remove now: tried again at the next start
                    continue
                if not name.endswith('.img'):
                    continue
                try:
                    st = os.stat(path)
                    size = st.st_size
                    try:
                        size += os.path.getsize(self._meta_path(path))
                    except OSError:
                        pass                        # no meta file (old tile or crash): the image counts alone
                except OSError:
                    continue
                self._index[path] = [size, st.st_mtime]
                self._total += size

    def _victims(self) -> list:
        """Lock held. Least recently used tiles to remove until LOW_WATER of the limit is left."""
        if self._total <= self.limit:
            return []
        goal = self.limit * LOW_WATER
        victims = []
        for path, (size, _used) in sorted(self._index.items(), key=lambda item: item[1][1]):
            if self._total <= goal:
                break
            victims.append(path)
            self._total -= size
            del self._index[path]
            self.stats['evicted'] += 1
        return victims

    def _remove(self, img_path):
        for path in (img_path, self._meta_path(img_path)):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass                                # already gone (meta of an old tile, or removed by hand)
            except OSError as e:
                log_throttled(logger, logging.DEBUG, ('map_tile_remove', e.__class__.__name__),
                              f"Map: tile cache file not removed ({e.__class__.__name__})")


class _Flight:
    __slots__ = ('done', 'result')

    def __init__(self):
        self.done = threading.Event()
        self.result = None


_shared = {'cache': None}
_shared_lock = threading.Lock()


def shared_cache():
    """The one disk cache of all map windows (lazy). Limit from gui_main_parm, see LIMIT_KEY."""
    with _shared_lock:
        if _shared['cache'] is None:
            from cfg.constant import CFG_data_path
            limit_mb = DEFAULT_LIMIT_MB
            try:
                from cfg.popt_config import POPT_CFG
                value = POPT_CFG.get_guiPARM_main_param_by_key(LIMIT_KEY)
                if value is not None:
                    limit_mb = max(0, int(value))
            except Exception as e:
                log_throttled(logger, logging.WARNING, 'map_tile_disk', f"Map: tile cache limit unreadable: {e!r}")
            _shared['cache'] = TileDiskCache(os.path.join(CFG_data_path, 'map_tiles'), limit_mb * 1024 * 1024)
        return _shared['cache']
