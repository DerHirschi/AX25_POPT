from __future__ import annotations
import threading
import time
from cfg.logger_config import logger


CIRCUIT_STATE_IDLE = 'IDLE'
CIRCUIT_STATE_CONN_PENDING = 'CONN_PENDING'
CIRCUIT_STATE_CONNECTED = 'CONNECTED'
CIRCUIT_STATE_DISC_PENDING = 'DISC_PENDING'
CIRCUIT_STATE_TIMEOUT = 'TIMEOUT'

CIRCUIT_STATE_ORDER = {
    CIRCUIT_STATE_IDLE: 0,
    CIRCUIT_STATE_CONN_PENDING: 1,
    CIRCUIT_STATE_CONNECTED: 2,
    CIRCUIT_STATE_DISC_PENDING: 3,
    CIRCUIT_STATE_TIMEOUT: 4,
}

MAX_CIRCUITS_DEFAULT = 256
HISTORY_SIZE_DEFAULT = 500


class CircuitEntry:
    def __init__(self, circuit_index: int, circuit_id: int, source: str,
                 dest: str, port: int = 0, protocol: str = 'NET/ROM',
                 window_size: int = 4, max_circuits: int = MAX_CIRCUITS_DEFAULT):
        self.circuit_index = circuit_index
        self.circuit_id = circuit_id
        self.source = source.upper()
        self.dest = dest.upper()
        self.port = port
        self.protocol = protocol
        self.state = CIRCUIT_STATE_IDLE
        self.window_size = window_size
        self.tx_seq = 0
        self.rx_seq = 0
        self.created_at = time.time()
        self.last_activity = time.time()
        self.state_changed_at = time.time()
        self.bytes_sent = 0
        self.bytes_received = 0
        self.packets_sent = 0
        self.packets_received = 0
        self.retransmissions = 0
        self.timeout_count = 0
        self.close_reason = ''
        self.max_circuits = max_circuits
        self.lci = circuit_index if protocol == 'ROSE' else 0

    def set_state(self, new_state: str):
        self.state = new_state
        self.state_changed_at = time.time()

    def record_tx(self, size: int):
        self.bytes_sent += size
        self.packets_sent += 1
        self.last_activity = time.time()

    def record_rx(self, size: int):
        self.bytes_received += size
        self.packets_received += 1
        self.last_activity = time.time()

    def to_dict(self) -> dict:
        return {
            'circuit_index': self.circuit_index,
            'circuit_id': self.circuit_id,
            'source': self.source,
            'dest': self.dest,
            'port': self.port,
            'protocol': self.protocol,
            'state': self.state,
            'window_size': self.window_size,
            'tx_seq': self.tx_seq,
            'rx_seq': self.rx_seq,
            'lci': self.lci,
            'created_at': self.created_at,
            'last_activity': self.last_activity,
            'state_changed_at': self.state_changed_at,
            'bytes_sent': self.bytes_sent,
            'bytes_received': self.bytes_received,
            'packets_sent': self.packets_sent,
            'packets_received': self.packets_received,
            'retransmissions': self.retransmissions,
            'timeout_count': self.timeout_count,
            'close_reason': self.close_reason,
            'age_seconds': time.time() - self.created_at,
            'idle_seconds': time.time() - self.last_activity,
        }


class HistoryEntry:
    __slots__ = ('timestamp', 'event_type', 'dest', 'source', 'protocol',
                 'old_metric', 'new_metric', 'detail')

    def __init__(self, event_type: str, dest: str = '', source: str = '',
                 protocol: str = '', old_metric: int = 0,
                 new_metric: int = 0, detail: str = ''):
        self.timestamp = time.time()
        self.event_type = event_type
        self.dest = dest
        self.source = source
        self.protocol = protocol
        self.old_metric = old_metric
        self.new_metric = new_metric
        self.detail = detail

    def to_dict(self) -> dict:
        return {
            'timestamp': self.timestamp,
            'event_type': self.event_type,
            'dest': self.dest,
            'source': self.source,
            'protocol': self.protocol,
            'old_metric': self.old_metric,
            'new_metric': self.new_metric,
            'detail': self.detail,
        }


class CircuitTable:
    def __init__(self, max_circuits: int = MAX_CIRCUITS_DEFAULT):
        self._lock = threading.RLock()
        self._circuits = {}
        self._max_circuits = max_circuits
        self._next_index = 0
        self._next_id = 0

    def create_circuit(self, source: str, dest: str, port: int = 0,
                       protocol: str = 'NET/ROM',
                       window_size: int = 4) -> CircuitEntry:
        with self._lock:
            circuit_index = self._next_index
            self._next_index = (self._next_index + 1) % self._max_circuits
            circuit_id = self._next_id
            self._next_id = (self._next_id + 1) % 256
            key = (circuit_index, circuit_id)
            if key in self._circuits:
                found = False
                for alt_id in range(256):
                    if (circuit_index, alt_id) not in self._circuits:
                        circuit_id = alt_id
                        key = (circuit_index, circuit_id)
                        found = True
                        break
                if not found:
                    for offset in range(1, self._max_circuits):
                        scan_idx = (circuit_index + offset) % self._max_circuits
                        for alt_id in range(256):
                            if (scan_idx, alt_id) not in self._circuits:
                                circuit_index, circuit_id = scan_idx, alt_id
                                key = (circuit_index, circuit_id)
                                found = True
                                break
                        if found:
                            break
            entry = CircuitEntry(
                circuit_index=circuit_index, circuit_id=circuit_id,
                source=source, dest=dest, port=port,
                protocol=protocol, window_size=window_size,
                max_circuits=self._max_circuits,
            )
            entry.set_state(CIRCUIT_STATE_CONN_PENDING)
            self._circuits[key] = entry
            logger.debug(f"[CircuitTable] Created {protocol} circuit "
                         f"{circuit_index}/{circuit_id}: {source}->{dest}")
            return entry

    def get_circuit(self, circuit_index: int, circuit_id: int) -> CircuitEntry:
        with self._lock:
            return self._circuits.get((circuit_index, circuit_id))

    def find_circuit(self, source: str, dest: str, protocol: str = 'NET/ROM',
                     state: str = None) -> list:
        results = []
        with self._lock:
            for entry in self._circuits.values():
                if (entry.source == source.upper()
                        and entry.dest == dest.upper()
                        and entry.protocol == protocol):
                    if state is None or entry.state == state:
                        results.append(entry)
        return results

    def update_state(self, circuit_index: int, circuit_id: int,
                     new_state: str):
        with self._lock:
            entry = self._circuits.get((circuit_index, circuit_id))
            if entry:
                entry.set_state(new_state)

    def record_tx(self, circuit_index: int, circuit_id: int, size: int):
        with self._lock:
            entry = self._circuits.get((circuit_index, circuit_id))
            if entry:
                entry.record_tx(size)

    def record_rx(self, circuit_index: int, circuit_id: int, size: int):
        with self._lock:
            entry = self._circuits.get((circuit_index, circuit_id))
            if entry:
                entry.record_rx(size)

    def close_circuit(self, circuit_index: int, circuit_id: int,
                      reason: str = ''):
        with self._lock:
            key = (circuit_index, circuit_id)
            entry = self._circuits.get(key)
            if entry:
                entry.set_state(CIRCUIT_STATE_DISC_PENDING)
                entry.close_reason = reason
                self._circuits.pop(key)
                logger.debug(f"[CircuitTable] Closed {entry.protocol} circuit "
                             f"{circuit_index}/{circuit_id}: {reason}")

    def close_all_circuits(self, reason: str = 'shutdown'):
        with self._lock:
            for key in list(self._circuits.keys()):
                self.close_circuit(key[0], key[1], reason)

    def get_all_circuits(self) -> list:
        with self._lock:
            return [e.to_dict() for e in self._circuits.values()]

    def get_circuits_by_state(self, state: str) -> list:
        with self._lock:
            return [e.to_dict() for e in self._circuits.values()
                    if e.state == state]

    def get_circuits_by_protocol(self, protocol: str) -> list:
        with self._lock:
            return [e.to_dict() for e in self._circuits.values()
                    if e.protocol == protocol]

    def get_circuit_count(self) -> dict:
        with self._lock:
            counts = {'total': len(self._circuits), 'by_state': {}, 'by_protocol': {}}
            for entry in self._circuits.values():
                counts['by_state'][entry.state] = counts['by_state'].get(entry.state, 0) + 1
                counts['by_protocol'][entry.protocol] = counts['by_protocol'].get(entry.protocol, 0) + 1
            return counts

    def age_out_circuits(self, max_age: float = 300.0):
        now = time.time()
        with self._lock:
            aged = [k for k, e in self._circuits.items()
                    if (now - e.last_activity) > max_age]
            for key in aged:
                self._circuits[key].set_state(CIRCUIT_STATE_TIMEOUT)
                self._circuits.pop(key)
                logger.debug(f"[CircuitTable] Aged out circuit {key}")


class StatisticCollector:
    def __init__(self, history_size: int = HISTORY_SIZE_DEFAULT):
        self._lock = threading.RLock()
        self._history_size = history_size
        self._history = []
        self._protocol_stats = {}
        self._lookup_count = 0
        self._bridge_count = 0
        self._filter_block_count = 0

    def _ensure_protocol(self, proto: str) -> dict:
        if proto not in self._protocol_stats:
            self._protocol_stats[proto] = {
                'frames_rx': 0, 'frames_tx': 0,
                'bytes_rx': 0, 'bytes_tx': 0,
                'circuits_created': 0, 'circuits_closed': 0,
                'errors': 0, 'drops': 0,
                'routes_added': 0, 'routes_removed': 0, 'routes_updated': 0,
                'last_rx_time': 0.0, 'last_tx_time': 0.0,
            }
        return self._protocol_stats[proto]

    def record_rx(self, proto: str, size: int = 0):
        with self._lock:
            s = self._ensure_protocol(proto)
            s['frames_rx'] += 1
            s['bytes_rx'] += size
            s['last_rx_time'] = time.time()

    def record_tx(self, proto: str, size: int = 0):
        with self._lock:
            s = self._ensure_protocol(proto)
            s['frames_tx'] += 1
            s['bytes_tx'] += size
            s['last_tx_time'] = time.time()

    def record_error(self, proto: str):
        with self._lock:
            s = self._ensure_protocol(proto)
            s['errors'] += 1

    def record_drop(self, proto: str):
        with self._lock:
            s = self._ensure_protocol(proto)
            s['drops'] += 1

    def record_circuit_create(self, proto: str):
        with self._lock:
            s = self._ensure_protocol(proto)
            s['circuits_created'] += 1

    def record_circuit_close(self, proto: str):
        with self._lock:
            s = self._ensure_protocol(proto)
            s['circuits_closed'] += 1

    def record_route_add(self, proto: str, dest: str = '', metric: int = 0):
        with self._lock:
            self._add_history('route_add', dest=dest, protocol=proto, new_metric=metric)
            s = self._ensure_protocol(proto)
            s['routes_added'] += 1

    def record_route_remove(self, proto: str, dest: str = '', metric: int = 0):
        with self._lock:
            self._add_history('route_remove', dest=dest, protocol=proto, old_metric=metric)
            s = self._ensure_protocol(proto)
            s['routes_removed'] += 1

    def record_route_update(self, proto: str, dest: str = '',
                            old_metric: int = 0, new_metric: int = 0):
        with self._lock:
            self._add_history('route_update', dest=dest, protocol=proto,
                              old_metric=old_metric, new_metric=new_metric)
            s = self._ensure_protocol(proto)
            s['routes_updated'] += 1

    def record_lookup(self, dest: str = '', source: str = '',
                      result: str = ''):
        with self._lock:
            self._lookup_count += 1
            self._add_history('lookup', dest=dest, source=source, detail=result)

    def record_bridge(self, from_proto: str = '', to_proto: str = '',
                      dest: str = ''):
        with self._lock:
            self._bridge_count += 1
            self._add_history('bridge', dest=dest, protocol=f"{from_proto}->{to_proto}")

    def record_filter_block(self, dest: str = '', reason: str = ''):
        with self._lock:
            self._filter_block_count += 1
            self._add_history('filter_block', dest=dest, detail=reason)

    def _add_history(self, event_type: str, dest: str = '', source: str = '',
                     protocol: str = '', old_metric: int = 0,
                     new_metric: int = 0, detail: str = ''):
        entry = HistoryEntry(event_type, dest, source, protocol,
                             old_metric, new_metric, detail)
        with self._lock:
            self._history.append(entry)
            if len(self._history) > self._history_size:
                self._history.pop(0)

    def get_history(self, limit: int = 50, event_type: str = None) -> list:
        with self._lock:
            entries = self._history
            if event_type:
                entries = [e for e in entries if e.event_type == event_type]
            return [e.to_dict() for e in entries[-limit:]]

    def get_protocol_stats(self, proto: str = None) -> dict:
        with self._lock:
            if proto:
                return dict(self._protocol_stats.get(proto, {}))
            return {k: dict(v) for k, v in self._protocol_stats.items()}

    def get_summary(self) -> dict:
        with self._lock:
            total_rx = sum(s['frames_rx'] for s in self._protocol_stats.values())
            total_tx = sum(s['frames_tx'] for s in self._protocol_stats.values())
            total_err = sum(s['errors'] for s in self._protocol_stats.values())
            return {
                'total_frames_rx': total_rx,
                'total_frames_tx': total_tx,
                'total_errors': total_err,
                'lookups': self._lookup_count,
                'bridges': self._bridge_count,
                'filter_blocks': self._filter_block_count,
                'protocols': self.get_protocol_stats(),
                'history_size': len(self._history),
            }

    def reset(self):
        with self._lock:
            self._protocol_stats.clear()
            self._history.clear()
            self._lookup_count = 0
            self._bridge_count = 0
            self._filter_block_count = 0


DEFAULT_PARAMS = {
    'netrom': {
        'max_circuits': {'value': 256, 'min': 1, 'max': 1024, 'description': 'Max active NET/ROM circuits'},
        'circuit_timeout': {'value': 300, 'min': 10, 'max': 3600, 'description': 'Circuit idle timeout (s)'},
        'window_size': {'value': 4, 'min': 1, 'max': 127, 'description': 'Default window size'},
        't1_retry': {'value': 10, 'min': 1, 'max': 300, 'description': 'T1 retry timer (s)'},
        't2_ack': {'value': 5, 'min': 1, 'max': 60, 'description': 'T2 ack timer (s)'},
        't3_idle': {'value': 60, 'min': 5, 'max': 600, 'description': 'T3 idle timer (s)'},
        't4_heartbeat': {'value': 300, 'min': 10, 'max': 3600, 'description': 'T4 heartbeat (s)'},
        'n2_max_retry': {'value': 5, 'min': 1, 'max': 20, 'description': 'N2 max retransmissions'},
        'max_nodes': {'value': 500, 'min': 10, 'max': 5000, 'description': 'Max routing table entries'},
    },
    'inp': {
        'max_trip_time': {'value': 600, 'min': 10, 'max': 3600, 'description': 'Max trip time (s)'},
        'max_hops': {'value': 30, 'min': 1, 'max': 255, 'description': 'Max hop count'},
        'link_timeout': {'value': 180, 'min': 10, 'max': 3600, 'description': 'Link timeout (s)'},
        'rtt_interval': {'value': 60, 'min': 5, 'max': 600, 'description': 'RTT measurement interval (s)'},
        'poison_reverse': {'value': True, 'type': 'bool', 'description': 'Enable poison reverse'},
        'adaptive_bandwidth': {'value': True, 'type': 'bool', 'description': 'Adaptive bandwidth estimation'},
    },
    'flexnet': {
        'forward_ttl': {'value': 10, 'min': 1, 'max': 255, 'description': 'FlexNet forward TTL'},
        'ssid_routing': {'value': True, 'type': 'bool', 'description': 'Enable SSID-based routing'},
        'heardlist_size': {'value': 200, 'min': 10, 'max': 5000, 'description': 'Max heardlist entries'},
        'heardlist_age': {'value': 30, 'min': 1, 'max': 1440, 'description': 'Heardlist age limit (min)'},
    },
    'rose': {
        'max_circuits': {'value': 64, 'min': 1, 'max': 4096, 'description': 'Max active ROSE circuits'},
        'lci_min': {'value': 1, 'min': 0, 'max': 4095, 'description': 'Minimum LCI value'},
        'lci_max': {'value': 4095, 'min': 1, 'max': 4095, 'description': 'Maximum LCI value'},
        'circuit_timeout': {'value': 600, 'min': 10, 'max': 3600, 'description': 'Circuit timeout (s)'},
        'window_size': {'value': 4, 'min': 1, 'max': 127, 'description': 'Default window size'},
        'packet_size': {'value': 256, 'min': 16, 'max': 4096, 'description': 'Default packet size'},
    },
    'bridge': {
        'auto_bridge': {'value': True, 'type': 'bool', 'description': 'Enable auto-bridging'},
        'max_bridge_routes': {'value': 500, 'min': 10, 'max': 5000, 'description': 'Max bridged routes'},
    },
}


class ParameterControl:
    def __init__(self):
        self._lock = threading.RLock()
        self._defaults = DEFAULT_PARAMS
        self._params = {k: {pk: dict(pv) for pk, pv in v.items()}
                        for k, v in self._defaults.items()}

    def get(self, protocol: str, param: str):
        with self._lock:
            return self._params.get(protocol, {}).get(param)

    def set(self, protocol: str, param: str, value) -> bool:
        with self._lock:
            entry = self._params.get(protocol, {}).get(param)
            if entry is None:
                return False
            param_type = entry.get('type', 'int')
            if param_type == 'bool':
                entry['value'] = bool(value)
            else:
                val = int(value)
                if 'min' in entry and val < entry['min']:
                    return False
                if 'max' in entry and val > entry['max']:
                    return False
                entry['value'] = val
            logger.debug(f"[ParameterControl] {protocol}.{param} = {entry['value']}")
            return True

    def get_all(self, protocol: str = None) -> dict:
        with self._lock:
            if protocol:
                proto = self._params.get(protocol, {})
                return {k: dict(v) for k, v in proto.items()}
            return {k: {pk: dict(pv) for pk, pv in v.items()}
                    for k, v in self._params.items()}

    def reset_to_defaults(self, protocol: str = None):
        with self._lock:
            if protocol:
                self._params[protocol] = {k: dict(v) for k, v in self._defaults.get(protocol, {}).items()}
            else:
                self._params = {k: {pk: dict(pv) for pk, pv in v.items()}
                                for k, v in self._defaults.items()}


class NodeState:
    def __init__(self, callsign: str):
        self.callsign = callsign.upper()
        self.protocols = set()
        self.quality = 0
        self.routes_from = []
        self.routes_to = []
        self.circuits = []
        self.last_heard = 0.0
        self.heard_count = 0
        self.total_bytes_rx = 0
        self.total_bytes_tx = 0

    def update_from_frame(self, proto: str, quality: int = 0,
                          port: int = 0, size: int = 0, direction: str = 'rx'):
        self.protocols.add(proto)
        if quality:
            self.quality = max(self.quality, quality)
        self.last_heard = time.time()
        self.heard_count += 1
        if direction == 'rx':
            self.total_bytes_rx += size
        else:
            self.total_bytes_tx += size

    def add_circuit(self, circuit_index: int, circuit_id: int):
        entry = {'circuit_index': circuit_index, 'circuit_id': circuit_id}
        if entry not in self.circuits:
            self.circuits.append(entry)

    def remove_circuit(self, circuit_index: int, circuit_id: int):
        self.circuits = [c for c in self.circuits
                         if not (c['circuit_index'] == circuit_index
                                 and c['circuit_id'] == circuit_id)]

    def add_route(self, dest: str, via: str = '', metric: int = 0):
        entry = {'dest': dest, 'via': via, 'metric': metric}
        if entry not in self.routes_to:
            self.routes_to.append(entry)

    def remove_route(self, dest: str):
        self.routes_to = [r for r in self.routes_to if r['dest'] != dest]

    def to_dict(self) -> dict:
        return {
            'callsign': self.callsign,
            'protocols': sorted(self.protocols),
            'quality': self.quality,
            'routes_from': self.routes_from,
            'routes_to': self.routes_to,
            'circuits': self.circuits,
            'last_heard': self.last_heard,
            'heard_count': self.heard_count,
            'total_bytes_rx': self.total_bytes_rx,
            'total_bytes_tx': self.total_bytes_tx,
        }
