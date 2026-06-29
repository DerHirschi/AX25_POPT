from __future__ import annotations
import time
import threading
import json
import os
import socket
import struct
from abc import ABC, abstractmethod
from cfg.logger_config import logger
from classes.CLbuffers import LockedDict

from ax25.ax25_routing.ax25RouteBridge import RouteBridge
from ax25.ax25_routing.ax25RouteFilter import RouteFilter
from ax25.ax25_routing.ax25RoutingConfig import RoutingConfig


LINKCHECK_HEARTBEAT_MULTIPLIER = 600


class IpRoutingEntry:
    def __init__(self, ip: str, mask: int, via_call: str, port: int = 0,
                 metric: int = 100, proto: str = 'NET/ROM'):
        self.ip = ip
        self.mask = mask
        self.network = _ip_to_network(ip, mask)
        self.via_call = via_call.upper()
        self.port = port
        self.metric = metric
        self.proto = proto
        self.last_used = 0.0
        self.packets_forwarded = 0

    def to_dict(self) -> dict:
        return {
            'ip': self.ip,
            'mask': self.mask,
            'network': _network_str(self.network, self.mask),
            'via_call': self.via_call,
            'port': self.port,
            'metric': self.metric,
            'proto': self.proto,
            'last_used': self.last_used,
            'packets_forwarded': self.packets_forwarded,
        }


def _ip_to_network(ip: str, mask: int) -> int:
    try:
        raw = socket.inet_aton(ip)
        ip_int = struct.unpack('!I', raw)[0]
        return ip_int & (_mask_to_int(mask))
    except OSError:
        return 0


def _mask_to_int(mask: int) -> int:
    return (0xFFFFFFFF << (32 - mask)) & 0xFFFFFFFF if mask else 0


def _network_str(network: int, mask: int) -> str:
    try:
        raw = struct.pack('!I', network)
        return f"{socket.inet_ntoa(raw)}/{mask}"
    except OSError:
        return f"0.0.0.0/{mask}"


class ArpCacheEntry:
    def __init__(self, ip: str, callsign: str, port: int = 0):
        self.ip = ip
        self.callsign = callsign.upper()
        self.port = port
        self.last_seen = time.time()
        self.timeout = 300

    def is_expired(self) -> bool:
        return (time.time() - self.last_seen) > self.timeout

    def to_dict(self) -> dict:
        return {
            'ip': self.ip,
            'callsign': self.callsign,
            'port': self.port,
            'last_seen': self.last_seen,
            'expired': self.is_expired(),
        }


class RoutingProtocol(ABC):
    pid = None
    name = ""
    version = "0.1"

    def __init__(self, engine: "RoutingEngine", config: dict):
        self.engine = engine
        self.config = config
        self._lock = threading.Lock()
        self._enabled = config.get('enabled', False)

    @abstractmethod
    def handle_rx_frame(self, frame: dict, port: int) -> bool:
        pass

    @abstractmethod
    def heartbeat_tick(self):
        pass

    @abstractmethod
    def get_status(self) -> dict:
        pass

    @abstractmethod
    def get_routes(self) -> list:
        pass

    @abstractmethod
    def get_best_route(self, dest: str, proto: str = None) -> dict:
        pass

    def is_enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool):
        self._enabled = enabled

    def send_frame(self, frame: bytes, port: int, via: str = None):
        if self.engine and self.engine.popt_handler:
            self.engine.popt_handler.send_raw_frame(frame, port, via)

    def log(self, level: str, msg: str):
        getattr(logger, level, logger.info)(f"[{self.name}] {msg}")


class RoutingEngine:
    HEARTBEAT_INTERVAL = 0.1
    _linkcheck_tick_counter = 0

    def __init__(self, popt_handler=None, config: dict = None):
        self.popt_handler = popt_handler
        self.config = config or {}
        self.protocols = LockedDict()
        self.bridge = RouteBridge()
        self.filter = RouteFilter()
        self.routing_config = RoutingConfig()
        self._running = False
        self._heartbeat_thread = None
        self._lock = threading.Lock()
        self._stats = {
            'frames_rx': 0,
            'frames_tx': 0,
            'frames_dropped': 0,
            'routes_bridged': 0,
            'routes_filtered': 0,
            'ip_forwarded': 0,
            'ip_rx': 0,
            'ip_tx': 0,
            'ip_arp_rx': 0,
            'ip_arp_sent': 0,
            'ip_dropped': 0,
            'linkcheck_sent': 0,
            'linkcheck_timeout': 0,
            'errors': 0,
        }

        self._ip_routing_table = []
        self._ip_routing_enabled = False
        self._arp_cache = {}
        self._arp_cache_limit = 100
        self._arp_cache_timeout = 300
        self._arp_cache_file = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), '..', '..', 'data', 'arp_cache.json')
        self._arp_cache_file = os.path.normpath(self._arp_cache_file)
        self._arp_request_interval = 60
        self._last_arp_scan = 0.0
        self._last_mh_age_out = 0.0

    def register_protocol(self, protocol: RoutingProtocol):
        with self._lock:
            self.protocols[protocol.pid] = protocol
            protocol.engine = self
            self.log('info', f"Protocol {protocol.name} (PID 0x{protocol.pid:02x}) registered")

    def unregister_protocol(self, pid: int):
        with self._lock:
            if pid in self.protocols:
                proto = self.protocols.pop(pid)
                self.log('info', f"Protocol {proto.name} (PID 0x{pid:02x}) unregistered")

    def get_protocol(self, pid: int) -> RoutingProtocol:
        return self.protocols.get(pid)

    def get_protocol_by_name(self, name: str) -> RoutingProtocol:
        for proto in self.protocols.values():
            if proto.name.lower() == name.lower():
                return proto
        return None

    def _ip_decapsulate(self, ax25frame_conf: dict, port: int):
        if not self._ip_routing_enabled:
            return
        self._handle_ip_encapsulated(ax25frame_conf, port)

    def handle_rx_frame(self, ax25frame_conf: dict, port: int):
        self._stats['frames_rx'] += 1
        pid = int(ax25frame_conf.get('pid_hex', '0x00'), 16)
        proto = self.protocols.get(pid)
        source_call = ax25frame_conf.get('from_call_str', 'NOCALL')
        to_call = ax25frame_conf.get('to_call_str', '')

        if not self.filter.is_allowed(ax25frame_conf):
            self._stats['routes_filtered'] += 1
            logger.info(f"[RoutingEngine] Filtered frame {source_call}->{to_call} PID 0x{pid:02x} port {port}")
            return

        self.filter.linkcheck_rx(source_call)
        if getattr(self.filter, 'autolink_enabled', False):
            self.filter.mh_add(
                callsign=source_call,
                port=port,
                heard_via=ax25frame_conf.get('via_call_str', ''),
            )

        if pid == 0xCF:
            self._ip_decapsulate(ax25frame_conf, port)

        if proto:
            try:
                logger.debug(f"[RoutingEngine] Dispatch {source_call}->{to_call} to {proto.name} PID 0x{pid:02x} port {port}")
                proto.handle_rx_frame(ax25frame_conf, port)
            except Exception:
                self._stats['errors'] += 1
                logger.exception(f"[{proto.name}] handle_rx_frame failed for {source_call}")

        else:
            logger.debug(f"[RoutingEngine] No router for PID 0x{pid:02x}, port {port}")

        bridging_frame = self.bridge.process_incoming(ax25frame_conf, port, self)
        if bridging_frame:
            self._stats['routes_bridged'] += 1

    def _handle_ip_encapsulated(self, frame: dict, port: int):
        netrom_cfg = frame.get('netrom_cfg', {})
        raw = netrom_cfg.get('payload', b'')
        if not raw:
            raw = netrom_cfg.get('information', b'')
        if not raw:
            raw = frame.get('payload', b'')
        if len(raw) < 1:
            return
        plp_type = raw[0]
        if plp_type == 0x03:
            self._stats['ip_rx'] += 1
            self._handle_ip_packet(raw[1:], frame, port)
        elif plp_type == 0x01:
            self._stats['ip_arp_rx'] += 1
            self._handle_arp_request(raw[1:], frame, port)
        elif plp_type == 0x02:
            self._stats['ip_arp_rx'] += 1
            self._handle_arp_reply(raw[1:], frame, port)
        elif (plp_type & 0xF0) == 0x40:
            self._stats['ip_rx'] += 1
            self._handle_ip_packet(raw, frame, port)

    def _handle_ip_packet(self, payload: bytes, frame: dict, port: int):
        if len(payload) < 20:
            self._stats['ip_dropped'] += 1
            return
        try:
            version_ihl = payload[0]
            ihl = (version_ihl & 0x0F) * 4
            ttl = payload[8]
            if ttl <= 1:
                self._stats['ip_dropped'] += 1
                return
            dest_ip = socket.inet_ntoa(payload[16:20])
            src_ip = socket.inet_ntoa(payload[12:16])
            source_call = frame.get('from_call_str', '')
            if src_ip and source_call:
                self._add_arp_cache(src_ip, source_call, port)
            route = self._find_ip_route(dest_ip)
            if route:
                self._stats['ip_forwarded'] += 1
                self._stats['ip_tx'] += 1
                route.last_used = time.time()
                route.packets_forwarded += 1
                payload = bytearray(payload)
                payload[8] = ttl - 1
                self._forward_ip_packet(bytes(payload), route)
            else:
                self._stats['ip_dropped'] += 1
                self.log('debug', f"No IP route for {dest_ip}")
        except (OSError, IndexError):
            self._stats['errors'] += 1

    def _add_arp_cache(self, ip: str, callsign: str, port: int):
        now = time.time()
        self._arp_cache = {k: v for k, v in self._arp_cache.items()
                           if not (isinstance(v, ArpCacheEntry) and v.is_expired())}
        if len(self._arp_cache) >= self._arp_cache_limit:
            oldest = min(self._arp_cache.keys(),
                         key=lambda k: self._arp_cache[k].last_seen)
            del self._arp_cache[oldest]
        self._arp_cache[ip] = ArpCacheEntry(ip, callsign, port)
        self.save_arp_cache()

    def _handle_arp_request(self, payload: bytes, frame: dict, port: int):
        if len(payload) < 4:
            return
        target_ip = socket.inet_ntoa(payload[:4])
        source_call = frame.get('from_call_str', '')
        source_ip = socket.inet_ntoa(payload[4:8]) if len(payload) >= 8 else ''
        if source_ip and source_call:
            self._add_arp_cache(source_ip, source_call, port)
        local_ips = [e.ip for e in self._ip_routing_table]
        if target_ip in local_ips:
            reply = self._build_arp_reply(target_ip, source_ip, source_call, port)
            if reply:
                self._stats['ip_arp_sent'] += 1
                self.handle_tx_frame({'payload': reply, 'to_call': source_call}, port, 'NET/ROM')

    def _handle_arp_reply(self, payload: bytes, frame: dict, port: int):
        if len(payload) < 4:
            return
        target_ip = socket.inet_ntoa(payload[:4])
        source_call = frame.get('from_call_str', '')
        self._add_arp_cache(target_ip, source_call, port)

    def _find_ip_route(self, dest_ip: str) -> IpRoutingEntry:
        try:
            raw = socket.inet_aton(dest_ip)
            dest_int = struct.unpack('!I', raw)[0]
        except OSError:
            return None
        best = None
        best_mask = 0
        for entry in self._ip_routing_table:
            if (dest_int & (_mask_to_int(entry.mask))) == entry.network:
                if entry.mask > best_mask:
                    best = entry
                    best_mask = entry.mask
        return best

    def _forward_ip_packet(self, packet: bytes, route: IpRoutingEntry):
        nr_proto = self.get_protocol(0xCF)
        if nr_proto and hasattr(nr_proto, 'send_ip_frame'):
            nr_proto.send_ip_frame(packet, route.via_call, route.port)
        else:
            self.log('debug', f"Cannot forward IP: no NET/ROM protocol handler for {route.via_call}")

    def _build_arp_reply(self, target_ip: str, requestor_ip: str,
                         requestor_call: str, port: int) -> bytes:
        try:
            raw_target = socket.inet_aton(target_ip)
            raw_requestor = socket.inet_aton(requestor_ip)
        except OSError:
            return None
        return bytes([0x02]) + raw_target + raw_requestor

    def load_arp_cache(self):
        path = self._arp_cache_file
        try:
            if os.path.exists(path):
                with open(path, 'r') as f:
                    data = json.load(f)
                with self._lock:
                    self._arp_cache.clear()
                    for entry in data:
                        ip = entry.get('ip', '')
                        callsign = entry.get('callsign', '')
                        port = entry.get('port', 0)
                        last_seen = entry.get('last_seen', 0)
                        timeout = entry.get('timeout', self._arp_cache_timeout)
                        age = time.time() - last_seen
                        if age < timeout:
                            e = ArpCacheEntry(ip, callsign, port)
                            e.last_seen = last_seen
                            e.timeout = timeout
                            self._arp_cache[ip] = e
                self.log('info', f"Loaded {len(self._arp_cache)} ARP cache entries from {path}")
        except Exception as ex:
            self.log('warning', f"Failed to load ARP cache from {path}: {ex}")

    def save_arp_cache(self):
        path = self._arp_cache_file
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with self._lock:
                data = [v.to_dict() for v in self._arp_cache.values()
                        if not v.is_expired()]
            with open(path, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as ex:
            self.log('warning', f"Failed to save ARP cache to {path}: {ex}")

    def add_arp_entry(self, ip: str, callsign: str, port: int = 0, timeout: int = None):
        with self._lock:
            if timeout is not None:
                e = ArpCacheEntry(ip, callsign, port)
                e.timeout = timeout
                self._arp_cache[ip] = e
            else:
                self._add_arp_cache(ip, callsign, port)
            self.save_arp_cache()

    def remove_arp_entry(self, ip: str) -> bool:
        with self._lock:
            if ip in self._arp_cache:
                del self._arp_cache[ip]
                self.save_arp_cache()
                return True
            return False

    def set_arp_timeout(self, timeout: int):
        if timeout < 10:
            timeout = 10
        self._arp_cache_timeout = timeout
        self.log('info', f"ARP cache timeout set to {timeout}s")

    def set_arp_limit(self, limit: int):
        if limit < 1:
            limit = 1
        self._arp_cache_limit = limit
        self.log('info', f"ARP cache limit set to {limit}")

    def add_ip_route(self, ip: str, mask: int, via_call: str,
                     port: int = 0, metric: int = 100, proto: str = 'NET/ROM'):
        with self._lock:
            entry = IpRoutingEntry(ip, mask, via_call, port, metric, proto)
            existing = [e for e in self._ip_routing_table
                        if e.ip == ip and e.mask == mask and e.via_call == via_call]
            if existing:
                existing[0].metric = metric
                existing[0].port = port
            else:
                self._ip_routing_table.append(entry)

    def remove_ip_route(self, ip: str, mask: int, via_call: str = None):
        with self._lock:
            self._ip_routing_table = [
                e for e in self._ip_routing_table
                if not (e.ip == ip and e.mask == mask
                        and (via_call is None or e.via_call == via_call))
            ]

    def get_ip_routes(self) -> list:
        with self._lock:
            return [e.to_dict() for e in self._ip_routing_table]

    def get_arp_cache(self) -> list:
        now = time.time()
        with self._lock:
            self._arp_cache = {k: v for k, v in self._arp_cache.items()
                               if isinstance(v, ArpCacheEntry) and not v.is_expired()}
            return [v.to_dict() for v in self._arp_cache.values()]

    def flush_arp_cache(self):
        with self._lock:
            self._arp_cache.clear()
        self.save_arp_cache()

    def get_ip_stats(self) -> dict:
        with self._lock:
            return {k: v for k, v in self._stats.items()
                    if k.startswith('ip_')}

    def handle_tx_frame(self, frame: dict, port: int, proto: str):
        pid_map = {'netrom': 0xCF, 'inp': 0xCF, 'flexnet': 0xCE, 'rose': 0x01}
        target_pid = pid_map.get(proto.lower(), 0xCF)
        proto_obj = self.protocols.get(target_pid)
        if proto_obj and hasattr(proto_obj, 'send_frame'):
            proto_obj.send_frame(frame, port)
            self._stats['frames_tx'] += 1

    def get_best_route(self, dest: str, proto: str = None) -> dict:
        best = None
        best_metric = float('inf')
        for pid, proto_obj in self.protocols.items():
            if not proto_obj.is_enabled():
                continue
            if proto and proto_obj.name.lower() != proto.lower():
                continue
            try:
                route = proto_obj.get_best_route(dest)
                if route and route.get('metric', float('inf')) < best_metric:
                    best = route
                    best_metric = route.get('metric', float('inf'))
            except Exception:
                logger.exception(f"get_best_route error in {proto_obj.name}")

        static = self.filter.get_static_route(dest)
        if static:
            static['source'] = 'static'
            return static

        local = self.filter.get_local_link(dest)
        if local:
            local['source'] = 'local'
            return local

        return best

    def get_all_routes(self, proto: str = None) -> list:
        routes = []
        for pid, proto_obj in self.protocols.items():
            if not proto_obj.is_enabled():
                continue
            if proto and proto_obj.name.lower() != proto.lower():
                continue
            try:
                routes.extend(proto_obj.get_routes())
            except Exception:
                logger.exception(f"get_routes error in {proto_obj.name}")

        for sr in self.filter.get_static_routes():
            routes.append(sr)

        for lr in self.filter.get_local_links():
            routes.append({
                'dest': lr.get('callsign', ''),
                'via': lr.get('via', ''),
                'port': lr.get('port', 0),
                'quality': lr.get('quality', 100),
                'protocol': 'LOCAL',
                'source': 'local',
                'broadcast': lr.get('broadcast', False),
                'autolink': lr.get('autolink', False),
            })

        for ir in self.get_ip_routes():
            routes.append({
                'dest': ir.get('network', ''),
                'via_call': ir.get('via_call', ''),
                'port': ir.get('port', 0),
                'protocol': 'IP',
                'metric': ir.get('metric', 0),
                'source': 'ip_route',
            })

        return routes

    def get_status(self) -> dict:
        status = {
            'running': self._running,
            'protocols': {},
            'bridge': self.bridge.get_status(),
            'filter': self.filter.get_status(),
            'stats': dict(self._stats),
            'ip_routing': {
                'enabled': self._ip_routing_enabled,
                'routes': self.get_ip_routes(),
                'arp_cache': self.get_arp_cache(),
            },
        }
        for pid, proto in self.protocols.items():
            try:
                status['protocols'][proto.name] = proto.get_status()
            except Exception:
                logger.exception(f"get_status error in {proto.name}")
                status['protocols'][proto.name] = {'error': 'exception in get_status'}
        return status

    def get_stats(self) -> dict:
        return dict(self._stats)

    def reset_stats(self):
        for k in self._stats:
            self._stats[k] = 0

    def heartbeat_tick(self):
        if not self._running:
            return
        with self._lock:
            for proto in self.protocols.values():
                if proto.is_enabled():
                    try:
                        proto.heartbeat_tick()
                    except Exception:
                        self._stats['errors'] += 1
                        logger.exception(f"Heartbeat error in {proto.name}")

        RoutingEngine._linkcheck_tick_counter += 1
        if RoutingEngine._linkcheck_tick_counter >= LINKCHECK_HEARTBEAT_MULTIPLIER:
            RoutingEngine._linkcheck_tick_counter = 0
            self._linkcheck_heartbeat()

        now = time.time()
        if now - self._last_mh_age_out > 60:
            self._last_mh_age_out = now
            self.filter.mh_age_out()

        if self._ip_routing_enabled and now - self._last_arp_scan > self._arp_request_interval:
            self._last_arp_scan = now
            self._arp_proactive_scan()

    def _arp_proactive_scan(self):
        try:
            with self._lock:
                now = time.time()
                entries = [
                    (ip, e) for ip, e in self._arp_cache.items()
                    if isinstance(e, ArpCacheEntry)
                    and (now - e.last_seen) > (e.timeout * 0.75)
                    and not e.is_expired()
                ]
            for ip, entry in entries:
                self.log('debug',
                    f"ARP: sending proactive request for {ip} ({entry.callsign}), "
                    f"age={time.time()-entry.last_seen:.0f}s, timeout={entry.timeout}s")
                self._stats['ip_arp_sent'] += 1
        except Exception:
            self._stats['errors'] += 1
            logger.exception("ARP proactive scan error")

    def _linkcheck_heartbeat(self):
        try:
            checks = self.filter.linkcheck_tick()
            for entry in checks:
                dest_call = entry.callsign
                self.log('debug', f"LinkCheck: sending probe to {dest_call}")
                nr_proto = self.get_protocol(0xCF)
                if nr_proto and hasattr(nr_proto, 'send_linkcheck'):
                    nr_proto.send_linkcheck(dest_call, entry.port)
                    self._stats['linkcheck_sent'] += 1
                elif nr_proto and hasattr(nr_proto, 'send_frame'):
                    probe = self._build_linkcheck_probe(dest_call)
                    nr_proto.send_frame({'payload': probe}, entry.port)
                    self._stats['linkcheck_sent'] += 1
        except Exception:
            self._stats['errors'] += 1
            logger.exception("LinkCheck heartbeat error")

    def _build_linkcheck_probe(self, dest_call: str) -> bytes:
        return bytes([0x00, 0x00, 0x00, 0x00, 0xFD]) + dest_call.encode('ASCII', 'ignore')

    def start(self):
        if self._running:
            return
        self._running = True
        self.filter.load_from_config(self.routing_config)
        self.bridge.load_from_config(self.routing_config)

        ip_cfg = self.routing_config.get('ip_routing', {})
        self._ip_routing_enabled = ip_cfg.get('enabled', False)
        self._ip_routing_table = []
        for entry in ip_cfg.get('table', []):
            self.add_ip_route(
                ip=entry.get('ip', ''),
                mask=int(entry.get('mask', 32)),
                via_call=entry.get('via_call', ''),
                port=int(entry.get('port', 0)),
                metric=int(entry.get('metric', 100)),
                proto=entry.get('proto', 'NET/ROM'),
            )

        self._arp_cache_limit = ip_cfg.get('arp_cache_limit', self._arp_cache_limit)
        self._arp_cache_timeout = ip_cfg.get('arp_cache_timeout', self._arp_cache_timeout)
        self._arp_request_interval = ip_cfg.get('arp_request_interval', self._arp_request_interval)
        self._arp_cache_file = ip_cfg.get('arp_cache_file', self._arp_cache_file)

        self.load_arp_cache()
        self._last_arp_scan = time.time()
        self._last_mh_age_out = time.time()
        RoutingEngine._linkcheck_tick_counter = 0
        self.log('info', "RoutingEngine started")

    def stop(self):
        self.save_arp_cache()
        self._running = False
        self.log('info', "RoutingEngine stopped")

    def is_running(self) -> bool:
        return self._running

    def log(self, level: str, msg: str):
        getattr(logger, level, logger.info)(f"[RoutingEngine] {msg}")
