"""
Map of the network picture (PRIO 101, N177.3, sketch section 4): the stations of a View with a position as markers,
their edges as lines, on a SafeTkinterMapView (gui/MapView) - the pattern of gui/routing/map_layer.py.

- map_items(view, marked) is Tk-free: which markers and lines, in which colour, within the limits (300 markers,
  600 lines, the own surroundings first - View.stations is in that order already), how many stations have no
  position. NET/ROM routes (logical, no radio path) are never drawn; uncertain edges grey and thin (tkintermapview
  draws no dashes); a position from a locator (approx) is a hollow marker, its label says '≈' and the origin.
- NetMap is the frame around the map: the map is built on the first show() only (whoever never opens the map loads
  no tile), markers and lines are kept while unchanged (diff), the tiles come in over its own tick (Tk thread,
  100 ms, only while the map is viewable). On destroy the map stops and its threads go to the main window's
  thread GC - they only fetch tile images, Tk work is done in tasker() alone, so the frame may go at once.
  Tiles: one disk cache for all maps, one request per tile at a time (core/map/tile_disk_cache.py).
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from gui.netmap import styles

MAX_MARKERS = 300
MAX_PATHS = 600
TICK_MS = 100
FIT_WAIT_MS = 100                       # the library's wait before a fit (the window's size settles)
NOT_ON_MAP = ('netrom_route',)          # logical NET/ROM destinations: no radio path
MAP_UP = '#2e8b57'                      # the tiles stay light in every theme: the light colours (routing map)
MARKED = '#e67e22'
TYP_COLOURS = {'own': '#c0392b', 'node': '#3a7bd5', 'digi': '#2e8b57', 'bbs': '#9b59b6'}
OTHER_COLOUR = '#555555'
HOLLOW = '#ffffff'
SAME_PLACE_DIGITS = 3                   # PRIO 143: positions equal to ~100 m share one label (locator centres)
STACK_MAX = 4                           # labels stacked at one place, then '+n'


def _pos(st):
    return round(st.lat, 5), round(st.lon, 5)


def map_items(view, marked=frozenset()):
    """ View -> (markers {call: (lat, lon, label, colour, hollow, pos_src)},
                 paths {(a, b, layer, live): ((lat, lon), (lat, lon), colour, width)}, without_pos) """
    markers, missing = {}, 0
    for call, st in view.stations.items():
        if not st.has_pos:
            missing += 1
            continue
        if len(markers) >= MAX_MARKERS:
            continue                    # View order: own surroundings first, the far ones go
        label = f'{st.alias}:{call}' if st.alias else call
        if st.approx:
            label = '≈ ' + label
        markers[call] = _pos(st) + (label, TYP_COLOURS.get(st.typ, OTHER_COLOUR), st.approx, st.pos_src)
    _stack_labels(markers)
    marked = {frozenset(pair) for pair in marked}
    paths = {}
    for edge in view.edges:
        if edge.layer in NOT_ON_MAP or edge.a not in markers or edge.b not in markers:
            continue
        if len(paths) >= MAX_PATHS:
            break
        style = styles.edge_style(edge.layer, edge.cert, edge.n)
        colour, width = (MAP_UP if style.colour == 'theme_up' else style.colour), style.width
        if frozenset((edge.a, edge.b)) in marked:
            colour, width = MARKED, 4
        paths[edge.key] = (markers[edge.a][:2], markers[edge.b][:2], colour, width)
    return markers, paths, missing


def _stack_labels(markers: dict):
    """ PRIO 143 (user 28.12.): stations at the same place wrote their labels over each other. The first of a place
        (View order: own surroundings first) carries the labels of all, one per line (at most STACK_MAX, then '+n');
        the others keep their marker without text """
    places = {}
    for call, item in markers.items():
        places.setdefault((round(item[0], SAME_PLACE_DIGITS), round(item[1], SAME_PLACE_DIGITS)), []).append(call)
    for calls in places.values():
        if len(calls) < 2:
            continue
        labels = [markers[c][2] for c in calls]
        text = labels[:STACK_MAX]
        if len(labels) > STACK_MAX:
            text.append(f'+{len(labels) - STACK_MAX}')
        lead = markers[calls[0]]
        markers[calls[0]] = lead[:2] + ('\n'.join(text),) + lead[3:]
        for call in calls[1:]:
            item = markers[call]
            markers[call] = item[:2] + ('',) + item[3:]


class NetMap(ttk.Frame):
    def __init__(self, master, root_win, on_select=None, zoom: int = 6):
        super().__init__(master)
        self._root_win = root_win
        self._on_select = on_select
        self._zoom = zoom
        self.map = None
        self._markers = {}              # call -> (item, marker)
        self._paths = {}                # key -> (item, path)
        self._fitted = False
        self._after = None
        self._fit_after = None
        self._alive = True
        self.missing = 0

    # ---------------------------------------------------------------- map
    def _ensure_map(self):
        if self.map is not None:
            return
        from gui.MapView.tkMapView_override import SafeTkinterMapView
        self.map = SafeTkinterMapView(root_win=self._root_win, master=self, corner_radius=0)
        self.map.pack(fill=tk.BOTH, expand=True)
        self.map.set_zoom(self._zoom)
        self._after = self.after(TICK_MS, self._tick)

    def _tick(self):
        self._after = None
        if not self._alive or self.map is None:
            return
        try:
            if self.winfo_viewable():
                self.map.tasker()
            self._after = self.after(TICK_MS, self._tick)
        except tk.TclError:
            pass                        # the window is going

    def show(self, view, marked=frozenset()):
        """ draw a View (builds the map at the first call) """
        self._ensure_map()
        markers, paths, self.missing = map_items(view, marked)
        for call in [c for c in self._markers if c not in markers]:
            self._delete(self._markers.pop(call)[1])
        for call, item in markers.items():
            old = self._markers.get(call)
            if old is not None and old[0] == item:
                continue
            if old is not None:
                self._delete(old[1])
            lat, lon, label, colour, hollow, _src = item
            try:
                marker = self.map.set_marker(lat, lon, text=label, text_color=colour,
                                             marker_color_circle=HOLLOW if hollow else colour,
                                             marker_color_outside=colour,
                                             command=lambda _m, c=call: self._clicked(c))
            except Exception as ex:
                logger.error(f'Network map: marker {call}: {ex!r}')
                continue
            self._markers[call] = (item, marker)
        for key in [k for k in self._paths if k not in paths]:
            self._delete(self._paths.pop(key)[1])
        for key, item in paths.items():
            old = self._paths.get(key)
            if old is not None and old[0] == item:
                continue
            if old is not None:
                self._delete(old[1])
            a, b, colour, width = item
            try:
                path = self.map.set_path([a, b], color=colour, width=width)
            except Exception as ex:
                logger.error(f'Network map: line {key}: {ex!r}')
                continue
            self._paths[key] = (item, path)
        if markers and not self._fitted:
            self._fitted = True
            self._fit([m[:2] for m in markers.values()])

    def _fit(self, points):
        lats = [p[0] for p in points]
        lons = [p[1] for p in points]
        try:
            if len(points) == 1:
                self.map.set_position(lats[0], lons[0])
                self.map.set_zoom(9)
                return
            pad = 0.2
            box = (max(lats) + pad, min(lons) - pad), (min(lats) - pad, max(lons) + pad)
            # the library's fit_bounding_box waits 100 ms in an after of its own that outlives a closed map
            # ("invalid command name ..._fit_bounding_box"): the same wait here, cancelled in stop()
            self._fit_after = self.after(FIT_WAIT_MS, self._fit_now, box)
        except Exception as ex:          # a map not mapped yet: the next show() does not fit again
            logger.debug(f'Network map: fit: {ex!r}')

    def _fit_now(self, box):
        self._fit_after = None
        if self.map is None:
            return
        try:
            self.map._fit_bounding_box(*box)
        except Exception as ex:
            logger.debug(f'Network map: fit: {ex!r}')

    def _clicked(self, call):
        if self._on_select is not None:
            self._on_select(call)

    def origin(self, call) -> str:
        """ where the position of a shown station comes from ('' = not on the map) """
        item = self._markers.get(call)
        return item[0][5] if item is not None else ''

    @staticmethod
    def _delete(item):
        try:
            item.delete()
        except Exception:
            pass                        # already gone with the map

    # ---------------------------------------------------------------- close
    def stop(self):
        """ the map stops, its threads go to the thread GC of the main window (they touch no Tk) """
        self._alive = False
        for name in ('_after', '_fit_after'):
            after_id = getattr(self, name)
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, name, None)
        if self.map is None:
            return
        threads = list(self.map.get_threads())
        self._markers.clear()
        self._paths.clear()
        try:
            self.map.destroy()
        except tk.TclError:
            pass
        self.map = None
        add = getattr(self._root_win, 'add_thread_gc', None)
        for thread in threads:
            if callable(add) and thread.is_alive():
                add(thread)

    def all_dead(self) -> bool:
        return self.map is None or all(not t.is_alive() for t in self.map.get_threads())

    def destroy(self):
        self.stop()
        super().destroy()
