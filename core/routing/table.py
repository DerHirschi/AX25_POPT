from collections import defaultdict
from threading import RLock
import time
from typing import Any

from core.routing.models import NeighborInfo, NodeInfo, Route, now_ts, norm_call


class RoutingTable:
    def __init__(self, max_routes_per_destination: int = 3, max_history: int = 8):
        self._lock = RLock()
        self._routes: dict[tuple, Route] = {}
        self._nodes: dict[tuple, NodeInfo] = {}
        self._neighbors: dict[tuple, NeighborInfo] = {}
        self._max_routes_per_destination = max(1, int(max_routes_per_destination))
        self._max_history = max(1, int(max_history))

    @property
    def table(self) -> dict:
        with self._lock:
            nodes: dict[str, dict] = {}
            for node in self._nodes.values():
                entry = node.to_dict()
                ports = entry.get('ports', {})
                if node.port_id >= 0:
                    ports[node.port_id] = {
                        'quality': node.quality,
                        'last_seen': node.last_seen,
                        'source': node.source,
                    }
                entry['ports'] = ports
                nodes[node.call] = entry

            for route in self._routes.values():
                for call in (route.destination, route.next_hop):
                    if not call:
                        continue
                    entry = nodes.setdefault(call, dict(
                        alias='',
                        protocol=route.protocol,
                        ports={},
                        last_seen=route.last_seen,
                        info='',
                        address='',
                        source=route.source,
                        info_history=[],
                    ))
                    ports = entry.setdefault('ports', {})
                    if route.port_id >= 0:
                        ports[route.port_id] = {
                            'quality': route.quality,
                            'last_seen': route.last_seen,
                        }
                    entry['last_seen'] = max(float(entry.get('last_seen', 0)), route.last_seen)

            connections: dict[tuple[str, str], list[dict]] = defaultdict(list)
            for route in self._routes.values():
                from_call = '' if route.destination == route.next_hop else route.next_hop
                connections[(from_call, route.destination)].append(dict(
                    type=route.protocol,
                    timestamp=route.last_seen,
                    source=route.source,
                    alias=route.alias,
                    locked=route.locked,
                    metrics=dict(
                        quality=route.quality,
                        rtt=route.rtt,
                        hop_counter=route.hop_count,
                        port_id=route.port_id,
                        metric=route.metric,
                    ),
                ))

            return dict(nodes=nodes, connections=dict(connections))

    def filter_by_port(self, port_id: int | None) -> dict:
        if port_id is None:
            return self.table
        try:
            wanted = int(port_id)
        except (TypeError, ValueError):
            return self.table
        with self._lock:
            table = self.table
            nodes = {}
            for call, node in dict(table.get('nodes', {})).items():
                ports = dict(node.get('ports', {}))
                if wanted not in ports:
                    continue
                entry = dict(node)
                entry['ports'] = {wanted: ports[wanted]}
                nodes[call] = entry
            connections = {}
            for link, entries in dict(table.get('connections', {})).items():
                filtered = [entry for entry in entries if entry['metrics']['port_id'] == wanted]
                if filtered:
                    connections[link] = filtered
            return dict(nodes=nodes, connections=connections)

    def add_route(self, route: Route | dict) -> bool:
        if not isinstance(route, Route):
            route = Route.from_dict(route)
        if not route.destination or not route.next_hop:
            return False
        with self._lock:
            current = self._routes.get(route.key)
            if current and current.locked:
                return False
            if current:
                better = (route.quality, -route.hop_count, -route.metric, route.last_seen)
                worse = (current.quality, -current.hop_count, -current.metric, current.last_seen)
                if better <= worse:
                    current.touch(route.last_seen)
                    current.obsolescence = max(current.obsolescence, route.obsolescence)
                    return False
                route.obsolescence = route.obsolescence or current.obsolescence
            self._routes[route.key] = route
            self._prune_destination_locked(route.destination)
            return True

    def _prune_destination_locked(self, destination: str):
        routes = [route for route in self._routes.values() if route.destination == destination]
        if len(routes) <= self._max_routes_per_destination:
            return
        locked = [route for route in routes if route.locked]
        unlocked = sorted(
            [route for route in routes if not route.locked],
            key=lambda item: (item.quality, -item.hop_count, -item.metric, item.last_seen),
            reverse=True,
        )
        keep = locked[:self._max_routes_per_destination]
        keep.extend(unlocked[:max(0, self._max_routes_per_destination - len(keep))])
        keep_keys = {route.key for route in keep}
        for route in routes:
            if route.key not in keep_keys:
                del self._routes[route.key]

    def best_route(self, destination: str, protocol: str | None = None, exclude: set | None = None) -> Route | None:
        destination = norm_call(destination)
        excluded = {norm_call(call) for call in (exclude or set())}
        with self._lock:
            candidates = [
                route for route in self._routes.values()
                if route.destination == destination
                and (not protocol or route.protocol == protocol)
                and route.next_hop not in excluded
                and route.quality > 0
            ]
            if not candidates:
                return None
            candidates.sort(
                key=lambda item: (item.quality, -item.hop_count, -item.metric, item.last_seen),
                reverse=True,
            )
            return candidates[0]

    def get_routes(self, destination: str | None = None, protocol: str | None = None) -> list[Route]:
        destination = norm_call(destination) if destination else ''
        with self._lock:
            routes = [
                route for route in self._routes.values()
                if (not destination or route.destination == destination)
                and (not protocol or route.protocol == protocol)
            ]
            routes.sort(
                key=lambda item: (item.quality, -item.hop_count, -item.metric, item.last_seen),
                reverse=True,
            )
            return list(routes)

    def touch_route(self, destination: str, next_hop: str, port_id: int, protocol: str = 'netrom'):
        key = (norm_call(destination), norm_call(next_hop), int(port_id), str(protocol).lower())
        with self._lock:
            route = self._routes.get(key)
            if route:
                route.touch()
                if route.obsolescence:
                    route.obsolescence += 1

    def add_node(self, node: NodeInfo | dict) -> bool:
        if not isinstance(node, NodeInfo):
            data = dict(node or {})
            ports = dict(data.pop('ports', {}) or {})
            if not data.get('port_id') and ports:
                data['port_id'] = sorted(ports)[0]
            node = NodeInfo(**{key: value for key, value in data.items() if key in NodeInfo.__dataclass_fields__})
        if not node.call:
            return False
        with self._lock:
            current = self._nodes.get(node.key)
            if current:
                current.merge(node, self._max_history)
                return False
            self._nodes[node.key] = node
            return True

    def get_node(self, call: str, protocol: str = 'netrom') -> NodeInfo | None:
        return self._nodes.get((norm_call(call), str(protocol).lower()))

    def get_nodes(self, protocol: str | None = None) -> list[NodeInfo]:
        with self._lock:
            return [
                node for node in self._nodes.values()
                if not protocol or node.protocol == protocol
            ]

    def add_neighbor(self, neighbor: NeighborInfo | dict) -> bool:
        if not isinstance(neighbor, NeighborInfo):
            neighbor = NeighborInfo(**{
                key: value for key, value in dict(neighbor or {}).items()
                if key in NeighborInfo.__dataclass_fields__
            })
        if not neighbor.call:
            return False
        with self._lock:
            current = self._neighbors.get(neighbor.key)
            if current:
                current.quality = max(current.quality, neighbor.quality)
                current.via = list(neighbor.via) or current.via
                current.last_seen = max(current.last_seen, neighbor.last_seen)
                return False
            self._neighbors[neighbor.key] = neighbor
            return True

    def get_neighbor(self, call: str, port_id: int | None = None, protocol: str | None = None) -> NeighborInfo | None:
        with self._lock:
            candidates = [
                item for item in self._neighbors.values()
                if item.call == norm_call(call)
                and (port_id is None or item.port_id == int(port_id))
                and (not protocol or item.protocol == protocol)
            ]
            if not candidates:
                return None
            return max(candidates, key=lambda item: (item.quality, item.last_seen))

    def get_neighbors(self, protocol: str | None = None) -> list[NeighborInfo]:
        with self._lock:
            return [
                item for item in self._neighbors.values()
                if not protocol or item.protocol == protocol
            ]

    def decay_obsolescence(self):
        with self._lock:
            for route in list(self._routes.values()):
                if route.locked or not route.obsolescence:
                    continue
                route.obsolescence -= 1
                if route.obsolescence <= 0:
                    del self._routes[route.key]

    def expire(self, max_age: int | float, timestamp: float | None = None):
        timestamp = float(timestamp or now_ts())
        with self._lock:
            for collection in (self._routes, self._nodes):
                for key, entry in list(collection.items()):
                    if getattr(entry, 'locked', False):
                        continue
                    if timestamp - float(entry.last_seen) > float(max_age):
                        del collection[key]
            for key, entry in list(self._neighbors.items()):
                if timestamp - entry.last_seen > float(max_age):
                    del self._neighbors[key]

    def get_routes_for_de(self, de_call: str, max_routes: int = 3, port_id: int | None = None) -> dict:
        routes = []
        for route in self.get_routes(de_call, protocol='netrom'):
            if port_id is not None and route.port_id != int(port_id):
                continue
            routes.append(dict(
                route=[route.next_hop, route.destination, route.quality],
                quality=route.quality,
                hop_counter=route.hop_count,
            ))
        routes = sorted(routes, key=lambda item: (item['quality'], -item['hop_counter']), reverse=True)[:max(1, int(max_routes))]
        result = {}
        for index in range(1, max(1, int(max_routes)) + 1):
            result[f'route_{index}'] = routes[index - 1]['route'] if index <= len(routes) else []
        return result

    def _to_ts(self, value):
        if value is None:
            return now_ts()
        if hasattr(value, 'timestamp'):
            try:
                return float(value.timestamp())
            except Exception:
                pass
        try:
            return float(value)
        except Exception:
            return now_ts()

    def update(self, ax25frame_cfg: dict):
        frame = dict(ax25frame_cfg or {})
        cfg = dict(frame.get('netrom_cfg', {}) or {})
        if not cfg:
            return
        timestamp = self._to_ts(frame.get('rx_time'))
        port_id = int(frame.get('port_id', -1))
        digi_path = list(frame.get('digi_path', []) or [])
        rtt = int(frame.get('rtt', 0) or 0)
        if 'node_call' in cfg:
            node_call = norm_call(cfg.get('node_call'))
            alias = str(cfg.get('node_id', '') or '')
            self.add_node(NodeInfo(
                call=node_call,
                alias=alias,
                protocol='netrom',
                port_id=port_id,
                info=str(cfg.get('node_id', '') or ''),
                source='nodes',
                last_seen=timestamp,
            ))
            for neighbor in dict(cfg.get('node_nb_list', {}) or {}).values():
                nb_call = norm_call(neighbor.get('best_neighbor_call'))
                if not nb_call:
                    continue
                self.add_route(Route(
                    destination=nb_call,
                    next_hop=node_call,
                    port_id=port_id,
                    protocol='netrom',
                    quality=int(neighbor.get('qual', 0) or 0),
                    hop_count=1,
                    alias=str(neighbor.get('dest_id', '') or ''),
                    source='nodes-analysis',
                    rtt=rtt,
                    last_seen=timestamp,
                ))
        elif 'inp_route' in cfg:
            route = list(cfg.get('inp_route', []) or [])
            for index, hop in enumerate(route):
                call = norm_call(hop[0] if isinstance(hop, (list, tuple)) and hop else hop)
                if not call:
                    continue
                self.add_node(NodeInfo(
                    call=call,
                    protocol='inp',
                    port_id=port_id,
                    source='inp-route',
                    last_seen=timestamp,
                ))
                if index:
                    previous = norm_call(route[index - 1][0])
                    hop_counter = int(hop[1]) if isinstance(hop, (list, tuple)) and len(hop) > 1 else index
                    self.add_route(Route(
                        destination=call,
                        next_hop=previous,
                        port_id=port_id,
                        protocol='inp',
                        quality=255 - min(255, hop_counter),
                        hop_count=max(1, hop_counter),
                        source='inp-route',
                        last_seen=timestamp,
                    ))
        elif 'rif_data' in cfg:
            for item in list(cfg.get('rif_data', []) or []):
                rip = dict(item.get('rif_data', {}) or {})
                call = norm_call(rip.get('call'))
                if not call:
                    continue
                self.add_node(NodeInfo(
                    call=call,
                    alias=str(rip.get('alias', '') or ''),
                    protocol='rif',
                    port_id=port_id,
                    address=str(rip.get('ip', '') or ''),
                    source='rif',
                    last_seen=timestamp,
                ))
                source = norm_call(cfg.get('call_from'))
                self.add_route(Route(
                    destination=call,
                    next_hop=source,
                    port_id=port_id,
                    protocol='rif',
                    quality=255 - min(255, int(rip.get('hop_count', 0) or 0)),
                    hop_count=max(1, int(rip.get('hop_count', 0) or 0)),
                    alias=str(rip.get('alias', '') or ''),
                    source='rif',
                    rtt=int(rip.get('transport_time', 0) or 0),
                    last_seen=timestamp,
                ))

    def to_dict(self) -> dict:
        with self._lock:
            return dict(
                routes=[route.to_dict() for route in self._routes.values()],
                nodes=[node.to_dict() for node in self._nodes.values()],
                neighbors=[item.to_dict() for item in self._neighbors.values()],
                table=self.table,
            )

    def clear(self, protocol: str | None = None):
        with self._lock:
            if protocol is None:
                self._routes.clear()
                self._nodes.clear()
                self._neighbors.clear()
                return
            for collection in (self._routes, self._nodes, self._neighbors):
                for key, entry in list(collection.items()):
                    if getattr(entry, 'protocol', None) == protocol:
                        del collection[key]
