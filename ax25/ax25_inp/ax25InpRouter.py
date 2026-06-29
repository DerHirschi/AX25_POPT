from __future__ import annotations
import time
import threading
from cfg.logger_config import logger
from ax25.ax25_routing import RoutingProtocol
from ax25.ax25_routing.ax25CircuitMonitor import (
    StatisticCollector, ParameterControl, NodeState,
)


class InpProtocol(RoutingProtocol):
    pid = 0xCF
    name = "INP"
    version = "1.0"

    def __init__(self, engine, config):
        super().__init__(engine, config)
        self._routes = {}
        self._routes_lock = threading.Lock()
        self._stats = None
        self._params = None
        self._filter = None
        self._rtt_interval = config.get('rtt_interval', 60)
        self._max_trip_time = config.get('max_trip_time', 600)
        self._max_hops = config.get('max_hops', 30)
        self._link_timeout = config.get('link_timeout', 180)
        self._poison_reverse = config.get('poison_reverse', True)
        self._adaptive_bandwidth = config.get('adaptive_bandwidth', True)
        self._broadcast_interval = config.get('broadcast_interval', 120)
        self._max_routes = config.get('max_routes', 500)
        self._heartbeat_counter = 0

    def _wire(self, stats=None, params=None, route_filter=None):
        if stats is not None:
            self._stats = stats
        if params is not None:
            self._params = params
        if route_filter is not None:
            self._filter = route_filter

    def handle_rx_frame(self, frame: dict, port: int) -> bool:
        if not self._enabled:
            return False
        netrom_cfg = frame.get('netrom_cfg', {})
        inp_routes = netrom_cfg.get('inp_routes', [])
        if not inp_routes:
            raw_payload = netrom_cfg.get('payload', b'')
            inp_routes = self._extract_inp_routes(raw_payload)
            if not inp_routes:
                return False

        source_call = frame.get('from_call_str', '').upper()
        if not source_call:
            source_call = netrom_cfg.get('src_call', '').upper()
        if not source_call:
            return False

        logger.info(f"[INP] RX {len(inp_routes)} routes from {source_call} port={port}")

        for route in inp_routes:
            dest = route.get('dest', '').upper()
            if not dest:
                continue
            hop_count = route.get('hop_count', 1)
            trip_time = route.get('trip_time', 0)

            via_call = route.get('via', source_call)
            quality = self._trip_time_to_quality(trip_time, hop_count)

            self._update_route(dest, via_call, port, hop_count,
                               trip_time, quality, source_call)

        return True

    def _extract_inp_routes(self, payload: bytes) -> list:
        if len(payload) < 8:
            return []
        pos = 7
        while pos + 21 <= len(payload):
            pos += 21
        if pos >= len(payload):
            return []

        remaining = payload[pos:]
        routes = []

        if len(remaining) >= 3 and remaining[0] == 0xFF:
            pos = 1
            while pos + 10 <= len(remaining):
                call_bytes = remaining[pos:pos + 7]
                if len(call_bytes) < 7:
                    break
                from ax25.ax25_util.ax25call_codec import decode_ax25call
                dest = decode_ax25call(call_bytes)[0]
                hop_count = remaining[pos + 7]
                trip_time = int.from_bytes(remaining[pos + 8:pos + 10], 'big')
                if dest and dest != 'INVALID':
                    routes.append({
                        'dest': dest,
                        'hop_count': hop_count,
                        'trip_time': trip_time,
                    })
                if pos + 10 + 4 > len(remaining):
                    break
                tlv_len = remaining[pos + 10]
                pos += 10 + tlv_len + 1

        return routes

    def _update_route(self, dest, via, port, hop_count, trip_time,
                      quality, source_call):
        dest = dest.upper()
        now = time.time()
        with self._routes_lock:
            if len(self._routes) >= self._max_routes:
                oldest = min(self._routes.keys(),
                             key=lambda k: self._routes[k].get('timestamp', 0))
                del self._routes[oldest]
            existing = self._routes.get(dest)
            metric = self._inp_metric(trip_time, hop_count)
            if existing:
                old_metric = existing.get('metric', 9999)
                if metric < old_metric:
                    existing.update({
                        'via': via,
                        'port': port,
                        'hop_count': hop_count,
                        'trip_time': trip_time,
                        'quality': quality,
                        'metric': metric,
                        'timestamp': now,
                        'source_call': source_call,
                    })
                    logger.info(f"[INP] Route update {dest} via {via} "
                                f"metric {old_metric}->{metric} port={port}")
                    if self._stats:
                        self._stats.record_route_update(
                            proto='inp', dest=dest,
                            old_metric=old_metric, new_metric=metric)
            else:
                self._routes[dest] = {
                    'dest': dest,
                    'via': via,
                    'port': port,
                    'hop_count': hop_count,
                    'trip_time': trip_time,
                    'quality': quality,
                    'metric': metric,
                    'timestamp': now,
                    'source_call': source_call,
                }
                logger.info(f"[INP] New route {dest} via {via} "
                            f"metric={metric} port={port}")
                if self._stats:
                    self._stats.record_route_add(proto='inp', dest=dest,
                                                 metric=metric)

    def _inp_metric(self, trip_time: int, hop_count: int) -> int:
        if trip_time <= 0:
            return 255
        if hop_count <= 0:
            hop_count = 1
        base = max(1, trip_time)
        if self._adaptive_bandwidth:
            return base + (hop_count - 1) * 10
        return base

    def _trip_time_to_quality(self, trip_time: int, hop_count: int) -> int:
        if trip_time <= 0:
            return 0
        q = max(0, 255 - trip_time)
        if hop_count > 1:
            q = max(0, q - (hop_count - 1) * 20)
        return min(255, q)

    def heartbeat_tick(self):
        if not self._enabled:
            return
        self._heartbeat_counter += 1
        now = time.time()

        expired = []
        with self._routes_lock:
            for dest, info in list(self._routes.items()):
                age = now - info.get('timestamp', 0)
                if age > self._max_trip_time:
                    expired.append(dest)
                elif self._link_timeout and age > self._link_timeout:
                    expired.append(dest)
            if expired:
                logger.info(f"[INP] {len(expired)} routes expired")
            for dest in expired:
                old_metric = self._routes[dest].get('metric', 0)
                del self._routes[dest]
                logger.debug(f"[INP] Route {dest} expired metric={old_metric}")
                if self._stats:
                    self._stats.record_route_remove(proto='inp', dest=dest,
                                                    metric=old_metric)
                if self._poison_reverse:
                    logger.debug(f"[INP] Poison-reverse for {dest}")

    def get_best_route(self, dest: str, proto: str = None) -> dict:
        if proto and proto.lower() != 'inp':
            return None
        dest = dest.upper()
        with self._routes_lock:
            info = self._routes.get(dest)
            if not info:
                return None
            if self._filter:
                if not self._filter.is_allowed({'from_call_str': dest}):
                    return None
            return {
                'dest': dest,
                'via': info.get('via', ''),
                'port': info.get('port', 0),
                'trip_time': info.get('trip_time', 0),
                'hop_count': info.get('hop_count', 1),
                'metric': info.get('metric', 255),
                'quality': info.get('quality', 0),
                'protocol': 'INP',
                'source': 'dyn',
                'age_seconds': time.time() - info.get('timestamp', 0),
            }

    def get_routes(self) -> list:
        routes = []
        with self._routes_lock:
            for dest, info in self._routes.items():
                routes.append({
                    'dest': dest,
                    'via': info.get('via', ''),
                    'port': info.get('port', 0),
                    'trip_time': info.get('trip_time', 0),
                    'hop_count': info.get('hop_count', 1),
                    'metric': info.get('metric', 255),
                    'quality': info.get('quality', 0),
                    'protocol': 'INP',
                    'source': 'dyn',
                    'age_seconds': time.time() - info.get('timestamp', 0),
                })
        return routes

    def get_status(self) -> dict:
        return {
            'name': self.name,
            'version': self.version,
            'enabled': self._enabled,
            'routes': len(self._routes),
            'max_routes': self._max_routes,
            'max_trip_time': self._max_trip_time,
            'max_hops': self._max_hops,
            'poison_reverse': self._poison_reverse,
            'adaptive_bandwidth': self._adaptive_bandwidth,
            'rtt_interval': self._rtt_interval,
            'link_timeout': self._link_timeout,
        }
