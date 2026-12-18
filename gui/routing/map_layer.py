"""
Markers and paths of the NET/ROM network on a SafeTkinterMapView (gui/MapView).

Only this marker/path bookkeeping is new: creation, tile threads, tasker and the
release of the map follow the existing MapView mechanism (guiAPRSmon.py): the owner
calls map.tasker() from its own tasker(), stops the map on close, hands the map
threads to guiMain's thread GC and reports all_dead() to guiMain's win_gc.

Diff based: a marker stays as long as call, position, text and colour are unchanged,
paths are only redrawn when an edge appears, disappears or changes its state.
"""
from cfg.logger_config import logger

MAX_PATHS = 400


class NetworkMapLayer:
    def __init__(self, map_widget, colors: dict, on_click=None):
        self._map = map_widget
        self._colors = colors
        self._on_click = on_click
        self._markers = {}          # call -> (key, marker)
        self._paths = {}            # (a, b, kind) -> (key, path)

    def update(self, nodes: dict, positions: dict, edges: list):
        """nodes: call -> NetNode, positions: call -> (lat, lon), edges: NetEdge list."""
        wanted = {}
        for call, node in nodes.items():
            pos = positions.get(call)
            if not pos:
                continue
            label = f'{node.alias}:{call}' if node.alias else call
            wanted[call] = ((round(pos[0], 5), round(pos[1], 5), label, node.state, node.kind), pos, label, node)
        for call in [c for c in self._markers if c not in wanted]:
            self._delete(self._markers.pop(call)[1])
        for call, (key, pos, label, node) in wanted.items():
            old = self._markers.get(call)
            if old is not None and old[0] == key:
                continue
            if old is not None:
                self._delete(old[1])
            color = self._colors.get(node.state, self._colors['off'])
            try:
                marker = self._map.set_marker(
                    pos[0], pos[1], text=label, text_color=color, marker_color_circle=color,
                    marker_color_outside=self._colors['own'] if node.kind == 'own' else color,
                    command=(lambda m, c=call: self._on_click(c)) if self._on_click else None)
            except Exception as ex:
                logger.error(f'Routing map: marker {call}: {ex}', exc_info=True)
                continue
            self._markers[call] = (key, marker)
        wanted_paths = {}
        for edge in edges:
            if edge.a not in positions or edge.b not in positions or edge.kind == 'alt':
                continue
            key = (edge.a, edge.b, edge.kind)
            wanted_paths[key] = ((edge.state, positions[edge.a], positions[edge.b]), edge)
            if len(wanted_paths) >= MAX_PATHS:
                break
        for key in [k for k in self._paths if k not in wanted_paths]:
            self._delete(self._paths.pop(key)[1])
        for key, (state_key, edge) in wanted_paths.items():
            old = self._paths.get(key)
            if old is not None and old[0] == state_key:
                continue
            if old is not None:
                self._delete(old[1])
            color = self._colors['own'] if edge.kind == 'nrr' else self._colors.get(edge.state, self._colors['off'])
            width = 3 if edge.kind in ('link', 'nrr') else (2 if edge.kind == 'check' else 1)
            try:
                path = self._map.set_path([positions[edge.a], positions[edge.b]], color=color, width=width)
            except Exception as ex:
                logger.error(f'Routing map: path {key}: {ex}', exc_info=True)
                continue
            self._paths[key] = (state_key, path)

    def fit(self, positions: dict):
        if not positions:
            return
        lats = [p[0] for p in positions.values()]
        lons = [p[1] for p in positions.values()]
        pad = 0.2
        if len(positions) == 1:
            self._map.set_position(lats[0], lons[0])
            self._map.set_zoom(9)
            return
        self._map.fit_bounding_box((max(lats) + pad, min(lons) - pad), (min(lats) - pad, max(lons) + pad))

    def clear(self):
        for _key, marker in self._markers.values():
            self._delete(marker)
        for _key, path in self._paths.values():
            self._delete(path)
        self._markers.clear()
        self._paths.clear()

    @staticmethod
    def _delete(item):
        try:
            item.delete()
        except Exception:
            pass
