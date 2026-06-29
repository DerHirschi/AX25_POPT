from __future__ import annotations
import time
import threading
from cfg.logger_config import logger
from ax25.ax25_routing import RoutingProtocol
from ax25.ax25_flexnet.ax25FlexNetFrame import (
    decode_flexnet_frame, encode_flexnet_route_add, encode_flexnet_route_drop,
    encode_flexnet_who_has, encode_flexnet_i_have, encode_flexnet_data,
    FLEXNET_CTRL_DATA, FLEXNET_CTRL_ROUTE_ADD,
    FLEXNET_CTRL_ROUTE_DROP, FLEXNET_CTRL_WHO_HAS, FLEXNET_CTRL_I_HAVE,
)


class FlexNetProtocol(RoutingProtocol):
    pid = 0xCE
    name = "FlexNet"
    version = "0.1"

    def __init__(self, engine, config):
        super().__init__(engine, config)
        self._heardlist = {}
        self._heardlist_lock = threading.Lock()
        self._destination_table = {}
        self._link_table = []
        self._forward_queue = []
        self._stats = None
        self._params = None
        self._filter = None
        self._heardlist_size = config.get('heardlist_size', 200)
        self._heardlist_age = config.get('heardlist_age', 30)
        self._forward_ttl = config.get('forward_ttl', 10)
        self._ssid_routing = config.get('ssid_routing', True)
        self._heartbeat_divider = 0

        for entry in config.get('destination_table', []):
            self._destination_table[entry['dest'].upper()] = entry
        for entry in config.get('link_table', []):
            self._link_table.append(entry)

    def _wire(self, circuit_table=None, stats=None, params=None, route_filter=None):
        if stats is not None:
            self._stats = stats
        if params is not None:
            self._params = params
        if route_filter is not None:
            self._filter = route_filter

    def handle_rx_frame(self, frame: dict, port: int) -> bool:
        if not self._enabled:
            return False
        raw_payload = frame.get('payload', b'')
        if isinstance(raw_payload, str):
            raw_payload = raw_payload.encode('latin-1')

        if len(raw_payload) < 15:
            return False

        decoded = decode_flexnet_frame(raw_payload)
        if not decoded:
            return False

        source_call = frame.get('from_call_str', '').upper()
        if not source_call:
            source_call = decoded.get('src_call', '').upper()

        ctrl = decoded.get('control', -1)

        if ctrl == FLEXNET_CTRL_ROUTE_ADD:
            logger.info(f"[FlexNet] ROUTE_ADD from {source_call} port={port}")
            self._handle_route_add(decoded, port, source_call)
        elif ctrl == FLEXNET_CTRL_ROUTE_DROP:
            logger.info(f"[FlexNet] ROUTE_DROP from {source_call} port={port}")
            self._handle_route_drop(decoded)
        elif ctrl == FLEXNET_CTRL_WHO_HAS:
            logger.debug(f"[FlexNet] WHO_HAS from {source_call} port={port}")
            self._handle_who_has(decoded, source_call, port)
        elif ctrl == FLEXNET_CTRL_I_HAVE:
            logger.debug(f"[FlexNet] I_HAVE from {source_call} port={port}")
            self._handle_i_have(decoded, port, source_call)
        elif ctrl == FLEXNET_CTRL_DATA:
            logger.debug(f"[FlexNet] DATA from {source_call} port={port}")
            self._handle_data(decoded, port)
        else:
            self._update_heardlist(source_call, port, quality=50)

        if self._filter:
            self._filter.linkcheck_rx(source_call)

        return True

    def _handle_route_add(self, decoded, port, source_call):
        announced = decoded.get('src_call', '').upper()
        via = decoded.get('via_call', '').upper()
        quality = decoded.get('quality', 100)
        if self._filter and not self._filter.is_allowed({'from_call_str': announced}):
            return
        self._update_heardlist(announced, port, quality)
        if via:
            self._update_heardlist(via, port, quality)
        if self._stats:
            self._stats.record_route_add(proto='flexnet', dest=announced,
                                         metric=_metric_flexnet(quality))
        logger.info(f"[FlexNet] ROUTE_ADD {announced} via {via} q={quality} port={port}")

    def _handle_route_drop(self, decoded):
        src = decoded.get('src_call', '').upper()
        dst = decoded.get('dest_call', '').upper()
        with self._heardlist_lock:
            self._heardlist.pop(dst, None)
            self._heardlist.pop(src, None)
        if self._stats:
            self._stats.record_route_remove(proto='flexnet', dest=dst)
        logger.info(f"[FlexNet] ROUTE_DROP {dst} from {src}")

    def _handle_who_has(self, decoded, source_call, port):
        target = decoded.get('target_call', '').upper()
        if not target:
            target = decoded.get('dest_call', '').upper()
        self._update_heardlist(source_call, port, quality=50)
        with self._heardlist_lock:
            if target in self._heardlist:
                quality = self._heardlist[target].get('quality', 100)
                response = encode_flexnet_i_have(source_call, target,
                                                  self._heardlist[target].get('via', ''))
                if self.engine and hasattr(self.engine, 'handle_tx_frame'):
                    self.engine.handle_tx_frame({
                        'payload': response,
                        'pid': 0xCE,
                    }, port, self.name)
                logger.info(f"[FlexNet] WHO_HAS {target} -> I_HAVE q={quality}")

    def _handle_i_have(self, decoded, port, source_call):
        target = decoded.get('target_call', '').upper()
        via = decoded.get('via_call', '').upper()
        quality = 100
        if via:
            self._update_heardlist(target, port, quality, via=via)
        else:
            self._update_heardlist(target, port, quality)
        self._update_heardlist(source_call, port, quality=50)

    def _handle_data(self, decoded, port):
        src = decoded.get('src_call', '').upper()
        dst = decoded.get('dest_call', '').upper()
        self._update_heardlist(src, port, quality=50)
        dest_entry = self._destination_table.get(dst)
        if dest_entry and dest_entry.get('port', port) != port:
            logger.debug(f"[FlexNet] DATA {src}->{dst} forwarded port {port}->{dest_entry['port']}")

    def _update_heardlist(self, callsign, port, quality, via=''):
        callsign = callsign.upper()
        if not callsign:
            return
        with self._heardlist_lock:
            now = time.time()
            existing = self._heardlist.get(callsign)
            if existing:
                existing['last_heard'] = now
                existing['port'] = port
                existing['heard_count'] = existing.get('heard_count', 0) + 1
                if quality > existing.get('quality', 0):
                    existing['quality'] = quality
                if via and via != existing.get('via', ''):
                    existing['via'] = via
            else:
                if len(self._heardlist) >= self._heardlist_size:
                    oldest = min(self._heardlist.keys(),
                                 key=lambda k: self._heardlist[k].get('last_heard', 0))
                    del self._heardlist[oldest]
                self._heardlist[callsign] = {
                    'callsign': callsign,
                    'quality': quality,
                    'port': port,
                    'via': via,
                    'first_heard': now,
                    'last_heard': now,
                    'heard_count': 1,
                }

    def heartbeat_tick(self):
        if not self._enabled:
            return
        self._heartbeat_divider += 1
        now = time.time()

        with self._heardlist_lock:
            expired = []
            for call, info in self._heardlist.items():
                age = now - info.get('last_heard', now)
                if age > self._heardlist_age * 60:
                    expired.append(call)
            if expired:
                logger.info(f"[FlexNet] {len(expired)} heardlist entries expired")
            for call in expired:
                del self._heardlist[call]
                logger.debug(f"[FlexNet] Heardlist entry {call} expired")
                if self._stats:
                    self._stats.record_route_remove(proto='flexnet', dest=call)

        stale = [item for item in self._forward_queue
                 if now - item.get('time', now) > self._forward_ttl]
        for item in stale:
            self._forward_queue.remove(item)

    def get_best_route(self, dest: str, proto: str = None) -> dict:
        if proto and proto.lower() != 'flexnet':
            return None
        dest = dest.upper()
        if self._filter and not self._filter.is_allowed({'from_call_str': dest}):
            return None
        with self._heardlist_lock:
            info = self._heardlist.get(dest)
            if info:
                return {
                    'dest': dest,
                    'via': info.get('via', ''),
                    'port': info.get('port', 0),
                    'quality': info.get('quality', 0),
                    'metric': _metric_flexnet(info.get('quality', 0)),
                    'protocol': self.name,
                    'source': 'heard',
                    'age_seconds': time.time() - info.get('last_heard', 0),
                }
        dest_entry = self._destination_table.get(dest)
        if dest_entry:
            return {
                'dest': dest,
                'via': dest_entry.get('via', ''),
                'port': dest_entry.get('port', 0),
                'quality': 200,
                'metric': _metric_flexnet(200),
                'protocol': self.name,
                'source': 'static',
                'age_seconds': 0,
            }
        return None

    def get_routes(self) -> list:
        routes = []
        with self._heardlist_lock:
            for call, info in self._heardlist.items():
                routes.append({
                    'dest': call,
                    'via': info.get('via', ''),
                    'port': info.get('port', 0),
                    'quality': info.get('quality', 0),
                    'metric': _metric_flexnet(info.get('quality', 0)),
                    'protocol': self.name,
                    'source': 'heard',
                    'age_seconds': time.time() - info.get('last_heard', 0),
                })
        for dest, entry in self._destination_table.items():
            if not any(r['dest'] == dest for r in routes):
                routes.append({
                    'dest': dest,
                    'via': entry.get('via', ''),
                    'port': entry.get('port', 0),
                    'quality': 200,
                    'metric': _metric_flexnet(200),
                    'protocol': self.name,
                    'source': 'static',
                    'age_seconds': 0,
                })
        return routes

    def get_status(self) -> dict:
        return {
            'name': self.name,
            'version': self.version,
            'enabled': self._enabled,
            'heardlist': len(self._heardlist),
            'heardlist_size': self._heardlist_size,
            'heardlist_age': self._heardlist_age,
            'destination_table': len(self._destination_table),
            'forward_queue': len(self._forward_queue),
            'ssid_routing': self._ssid_routing,
            'config': {
                'ports': self.config.get('ports', []),
                'forward_ttl': self._forward_ttl,
            },
        }


def _metric_flexnet(quality: int) -> int:
    if quality <= 0:
        return 255
    scaled = 255 - quality
    return max(1, scaled)
