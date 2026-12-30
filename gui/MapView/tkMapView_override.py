"""TkinterMapView with own tile threads (OSM user agent, tile cache, pre-cache, disk cache tile_disk_cache.py).

Thread rules (DEV-GUI 2026-12-19):
* The worker and pre-cache threads only download tiles as PIL images. ImageTk.PhotoImage objects
  are created, cached and released only in the Tk thread (tasker).
* The threads run for the life of the map and are woken up; the Tk thread does not start threads
  while the map runs. Before, every tick started new threads; Thread.start() blocks the Tk thread until
  the new thread runs, and a garbage collection in that new thread can run tkinter __del__ (e.g. a
  Variable of a closed window), which waits for the Tk thread -> random deadlock (GUI smoke, DEV-Config)."""
import logging
import threading
import tkinter as tk
import time
from collections import deque
from tkintermapview import TkinterMapView
from PIL import Image, ImageTk
from io import BytesIO

from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from core.map.tile_disk_cache import USER_AGENT, shared_cache  # noqa: F401  (USER_AGENT: tests, PRIO 66)

TILE_WORKERS = 15                   # parallel tile downloads (Erhöht auf 15 für bessere Zoom-Performance)
PRE_CACHE_PAUSE = 0.2               # s between pre-cache rounds
# R46: rings of tiles around the centre fetched ahead, once per position. 1 = what was in effect so far (the radius
# never grew); every more ring means 8 more tiles per ring from the tile server at each move
PRE_CACHE_RADIUS = 1
PRE_CACHED_MAX = 64                 # fetched tiles waiting for the Tk thread


def tile_key(zoom: int, x: int, y: int) -> str:
    """ R82 (KOORDINATION>GUI-288): the key of a tile in tile_image_cache. The library's f"{zoom}{x}{y}" is not
        unique - z1/x12/y3 and z11/x2/y3 are both '1123', so the map showed a tile of another zoom level """
    return f"{zoom}/{x}/{y}"


def ring(cx: int, cy: int, radius: int):
    """ the tiles of one ring around (cx, cy): the rows above and below with their corners, then the columns
        between them (no corner twice) """
    for x in range(cx - radius, cx + radius + 1):
        yield x, cy + radius
        yield x, cy - radius
    for y in range(cy - radius + 1, cy + radius):
        yield cx + radius, y
        yield cx - radius, y


def tile_valid(zoom: int, x: int, y: int) -> bool:
    """ a tile that exists at zoom: 0 <= x, y < 2**zoom (the pre-cache ring left the world at its edges and asked
        the tile server for tiles that are not there) """
    if zoom < 0:
        return False
    side = 1 << int(zoom)
    return 0 <= x < side and 0 <= y < side


class SafeTkinterMapView(TkinterMapView):
    def __init__(self, root_win, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.running = False
        self._root_win = root_win
        while self.pre_cache_thread.is_alive():
            time.sleep(0.03)

        self._task_timer = time.time() + 0.1
        self.last_pre_cache_position = None
        self._radius = 1
        self._image_load_thread_pool = []
        # (key, PIL image) from the pre-cache thread; bounded (R46): the Tk thread empties it only while the map is
        # shown - with the MH window hidden it grew for days
        self._pre_cached = deque(maxlen=PRE_CACHED_MAX)
        self._wake = threading.Condition()      # wakes idle tile workers
        self._stop = threading.Event()
        self.running = True
        # all threads once, here; the tasker only restarts one that died
        self.pre_cache_thread = threading.Thread(daemon=False, target=self._pre_cache_loop)
        self.pre_cache_thread.start()
        for _i in range(TILE_WORKERS):
            self._start_worker()

    """Override's"""
    def manage_z_order(self):
        """ The library calls this after every single marker, path and tile draw; it lifts all canvas items of
            six tags each time. With thousands of markers every move, zoom or fit_bounding_box was O(n^2)
            (10 000 user DB entries: one click on an entry took minutes, KOORDINATION>USERDB-26). The order only
            matters for the next screen update: lift once, when Tk is idle. """
        if getattr(self, '_z_order_after', None) is not None:
            return
        try:
            self._z_order_after = self.after_idle(self._apply_z_order)
        except (tk.TclError, RuntimeError):     # widget gone or no main loop: lift now, as the library does
            self._z_order_after = None
            self._apply_z_order()

    def _apply_z_order(self):
        self._z_order_after = None
        try:
            TkinterMapView.manage_z_order(self)
        except tk.TclError:                     # map closed in the meantime
            pass

    def pre_cache(self):
        pass

    def update_canvas_tile_images(self):
        pass

    def load_images_background(self):
        pass

    def tasker(self):
        if not self.running:
            return False
        if time.time() < self._task_timer:
            return False
        self._task_timer = time.time() + 0.1
        self._pre_cache_task()
        self._convert_pre_cached()
        self._update_canvas_tile_images()
        self._img_loader_task()
        self._clean_cache()  # Cache-Cleanup im Hauptthread
        return True

    def request_image(self, zoom: int, x: int, y: int, db_cursor=None):
        """Library API, Tk thread only: PhotoImage of one tile (cached). The threads use _fetch_tile."""
        image = self._fetch_tile(zoom, x, y, db_cursor=db_cursor)
        if image is None:
            return self.empty_tile_image
        return self._to_photo(tile_key(zoom, x, y), image)

    def get_tile_image_from_cache(self, zoom: int, x: int, y: int):
        """ Library API (draw_initial_array, draw_move, draw_zoom): the cached PhotoImage, False if none - with the
            unique key (tile_key) """
        return self.tile_image_cache.get(tile_key(zoom, x, y), False)

    def _to_photo(self, key: str, image):
        """Tk thread: PhotoImage from a PIL image, stored in the tile cache."""
        image_tk = ImageTk.PhotoImage(image)
        self.tile_image_cache[key] = image_tk
        return image_tk

    def _fetch_tile(self, zoom: int, x: int, y: int, db_cursor=None):
        """
        Any thread: one tile as PIL image, None if it could not be loaded. No Tk objects here.
        Überschrieben wegen OSM Tile Usage Policy.
        Setzt einen identifizierbaren User-Agent.
        """
        # Optional: Offline-DB zuerst prüfen (Original-Logik beibehalten)
        if db_cursor is not None:
            try:
                db_cursor.execute(
                    "SELECT t.tile_image FROM tiles t WHERE t.zoom=? AND t.x=? AND t.y=? AND t.server=?;",
                    (zoom, x, y, self.tile_server)
                )
                result = db_cursor.fetchone()
                if result:
                    return Image.open(BytesIO(result[0]))
            except Exception as e:
                log_throttled(logger, logging.WARNING, 'map_tile_cache', f"Map: tile cache read failed: {e!r}")

        # Disk cache, then server (OSM Tile Usage Policy: identifying User-Agent, cache >= 7 days)
        try:
            cache = shared_cache()
            data = cache.get(self.tile_server, zoom, x, y, USER_AGENT)
            if data is None or not self.running:
                return None
            image = Image.open(BytesIO(data))

            # Overlay falls gesetzt
            if self.overlay_tile_server is not None:
                overlay = cache.get(self.overlay_tile_server, zoom, x, y, USER_AGENT)
                if overlay is not None:
                    image_overlay = Image.open(BytesIO(overlay)).convert("RGBA")
                    image = image.convert("RGBA")
                    if image_overlay.size != (self.tile_size, self.tile_size):
                        image_overlay = image_overlay.resize((self.tile_size, self.tile_size), Image.LANCZOS)
                    image.paste(image_overlay, (0, 0), image_overlay)

            if self.running:
                image.load()                    # decode now, not later in the Tk thread
                return image

        except Exception as e:
            # broken tile data: one line per minute
            log_throttled(logger, logging.WARNING, 'map_tile_request', f"Map: tile request failed: {e}")

        return None

    def _start_worker(self):
        image_load_thread = threading.Thread(daemon=False, target=self._worker_loop)
        image_load_thread.start()
        self._image_load_thread_pool.append(image_load_thread)

    def _worker_loop(self):
        """Tile worker for the life of the map: load while there are tasks, else wait to be woken."""
        while self.running:
            if self.image_load_queue_tasks:
                self._load_images_background()
                continue
            with self._wake:
                self._wake.wait(1.0)

    def _pre_cache_loop(self):
        while self.running:
            self._pre_cache()
            self._stop.wait(PRE_CACHE_PAUSE)

    def _img_loader_task(self):
        """Tk thread: wake the workers when there is work; restart only a worker that died."""
        for thr in list(self._image_load_thread_pool):
            if not thr.is_alive():
                self._image_load_thread_pool.remove(thr)
        for _i in range(TILE_WORKERS - len(self._image_load_thread_pool)):
            self._start_worker()
        if self.image_load_queue_tasks:
            with self._wake:
                self._wake.notify_all()

    def _pre_cache_task(self):
        """Tk thread: restart the pre-cache thread only if it died."""
        if self.pre_cache_thread.is_alive():
            return False
        self.pre_cache_thread = threading.Thread(daemon=False, target=self._pre_cache_loop)
        self.pre_cache_thread.start()
        return True

    def _load_images_background(self):
        n = 15
        while len(self.image_load_queue_tasks) > 0 and n and self.running:
            n -= 1
            task = self.image_load_queue_tasks.pop()
            zoom = task[0][0]
            x, y = task[0][1], task[0][2]
            canvas_tile = task[1]

            image = None                        # None: take the cache (or the empty tile) in the Tk thread
            if tile_key(zoom, x, y) not in self.tile_image_cache:  # only 'in': never hold a PhotoImage here
                try:
                    image = self._fetch_tile(zoom, x, y)
                except Exception as e:
                    log_throttled(logger, logging.ERROR, 'map_request_image', f"Map: request_image failed: {e!r}")
                    self.image_load_queue_tasks.append(task)
                    task = canvas_tile = None
                    continue

            # PIL image (or None) to the Tk thread, which makes the PhotoImage
            self.image_load_queue_results.append(((zoom, x, y), canvas_tile, image))
            task = canvas_tile = None

    def _update_canvas_tile_images(self):
        n = 15
        while self.image_load_queue_results and self.running and n:
            result = self.image_load_queue_results.pop(0)
            zoom, x, y = result[0][0], result[0][1], result[0][2]
            canvas_tile = result[1]
            image = result[2]
            key = tile_key(zoom, x, y)
            try:
                if image is not None:
                    photo = self._to_photo(key, image)
                else:
                    photo = self.tile_image_cache.get(key, self.empty_tile_image)
                if zoom == round(self.zoom):
                    canvas_tile.set_image(photo)  # Im Hauptthread
            except Exception as e:
                log_throttled(logger, logging.ERROR, 'map_set_image', f"Map: set_image failed: {e!r}")
            n -= 1
        if n == 15:
            return False
        return True

    def _pre_cache(self):
        if not hasattr(self, '_radius'):
            return
        if not self.running:
            return
        radius = self._radius
        zoom = round(self.zoom)
        if self.last_pre_cache_position != self.pre_cache_position:
            self.last_pre_cache_position = self.pre_cache_position
            zoom = round(self.zoom)
            radius = 1

        if self.last_pre_cache_position is not None and radius <= PRE_CACHE_RADIUS and self.running:
            cx, cy = self.pre_cache_position[0], self.pre_cache_position[1]
            for x, y in ring(cx, cy, radius):
                if not self.running:
                    return
                if tile_valid(zoom, x, y) and tile_key(zoom, x, y) not in self.tile_image_cache:
                    self._pre_fetch(zoom, x, y, db_cursor=None)

            radius += 1
        # R46: the next ring at the next call - the radius stayed 1, the same 8 tiles were fetched and queued again
        # every PRE_CACHE_PAUSE until the Tk thread had taken them (never while the MH window is hidden)
        self._radius = radius

        # Kein del hier – Cache-Cleanup in _clean_cache

    def _pre_fetch(self, zoom: int, x: int, y: int, db_cursor=None):
        """Pre-cache thread: download only; the Tk thread turns it into a PhotoImage (_convert_pre_cached)."""
        image = self._fetch_tile(zoom, x, y, db_cursor=db_cursor)
        if image is not None and self.running:
            self._pre_cached.append((tile_key(zoom, x, y), image))

    def _convert_pre_cached(self, n: int = 20):
        """Tk thread: pre-cached tiles into the tile cache."""
        while self._pre_cached and self.running and n:
            key, image = self._pre_cached.popleft()
            if key not in self.tile_image_cache:
                try:
                    self._to_photo(key, image)
                except Exception as e:
                    log_throttled(logger, logging.ERROR, 'map_set_image', f"Map: set_image failed: {e!r}")
            n -= 1

    def _clean_cache(self):
        """ Cache-Cleanup im Hauptthread """
        while len(self.tile_image_cache) > 1000 and self.running:
            logger.debug(f"Del Cache, size: {len(self.tile_image_cache)}")  # Debugging
            del self.tile_image_cache[list(self.tile_image_cache.keys())[0]]
        #if hasattr(self._root_win, 'set_MapView_cache'):
        #    self._root_win.set_MapView_cache(self.tile_image_cache)

    def get_threads(self):
        return self._image_load_thread_pool + [self.pre_cache_thread]

    def clean_cache(self):
        while self.tile_image_cache:
            del self.tile_image_cache[list(self.tile_image_cache.keys())[0]]
        logger.debug("MapView: clean_cache() - Done")

    def destroy(self):
        pending, self._z_order_after = getattr(self, '_z_order_after', None), None
        if pending is not None:
            try:
                self.after_cancel(pending)
            except tk.TclError:                 # Tk already gone: nothing left to cancel
                pass
        self.running = False
        self._stop.set()
        with self._wake:
            self._wake.notify_all()             # idle workers end now
        self.image_load_queue_tasks = []
        self.image_load_queue_results = []
        self._pre_cached.clear()
        self._clean_cache()  # Cache leeren im Hauptthread
        self.tile_image_cache.clear()  # Sicherstellen, dass alle Images freigegeben werden
        super().destroy()
