from __future__ import annotations
import time
import threading
from cfg.logger_config import logger
from ax25.ax25_routing import RoutingProtocol
from ax25.ax25_routing.ax25CircuitMonitor import (
    NodeState, StatisticCollector, CircuitTable, ParameterControl,
    CIRCUIT_STATE_CONNECTED, CIRCUIT_STATE_CONN_PENDING,
    CIRCUIT_STATE_DISC_PENDING, CIRCUIT_STATE_IDLE, CIRCUIT_STATE_TIMEOUT,
)
from ax25.ax25_rose.ax25RoseFrame import (
    encode_rose_call_req, encode_rose_call_acc, encode_rose_clear_req,
    encode_rose_clear_conf, encode_rose_data, encode_rose_rr, encode_rose_rnr,
    decode_rose_frame, PACKET_TYPES,
)

LCI_RESERVED = 0
LCI_MAX = 4095
LCI_MIN = 1


class LciPool:
    def __init__(self, lci_min=LCI_MIN, lci_max=LCI_MAX):
        self._lock = threading.Lock()
        self._lci_min = lci_min
        self._lci_max = lci_max
        self._allocated = set()
        self._freed_count = 0

    def allocate(self) -> int:
        with self._lock:
            for lci in range(self._lci_min, self._lci_max + 1):
                if lci not in self._allocated:
                    self._allocated.add(lci)
                    return lci
            return 0

    def free(self, lci: int):
        with self._lock:
            if lci in self._allocated:
                self._allocated.remove(lci)
                self._freed_count += 1

    def is_allocated(self, lci: int) -> bool:
        return lci in self._allocated

    def used_count(self) -> int:
        return len(self._allocated)

    def free_count(self) -> int:
        return (self._lci_max - self._lci_min + 1) - len(self._allocated)

    def status(self) -> dict:
        return {
            'lci_min': self._lci_min,
            'lci_max': self._lci_max,
            'used': self.used_count(),
            'free': self.free_count(),
            'freed_total': self._freed_count,
        }


class RoseProtocol(RoutingProtocol):
    pid = 0x01
    name = "ROSE"
    version = "0.1"

    def __init__(self, engine, config):
        super().__init__(engine, config)
        self._lci_pool = LciPool(
            config.get('lci_min', LCI_MIN),
            config.get('lci_max', LCI_MAX),
        )
        self._circuits = {}
        self._circuits_lock = threading.Lock()
        self._routing_table = {}
        self._circuit_table = None
        self._stats = None
        self._params = None
        self._filter = None
        self._x121_address = config.get('x121_address', '')
        self._circuit_timeout = config.get('circuit_timeout', 600)
        self._window_size = config.get('window_size', 4)
        self._packet_size = config.get('packet_size', 256)
        self._heartbeat_divider = 0

        for entry in config.get('routing_table', []):
            prefix = entry.get('prefix', '')
            self._routing_table[prefix] = entry

    def _wire(self, circuit_table=None, stats=None, params=None, route_filter=None):
        if circuit_table is not None:
            self._circuit_table = circuit_table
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

        if len(raw_payload) < 3:
            return False

        decoded = decode_rose_frame(raw_payload)
        if not decoded or 'packet_type' not in decoded:
            return False

        ptype = decoded['packet_type']
        lci = decoded['lci']

        if ptype == 'CALL_REQ':
            self._handle_call_req(decoded, port)
        elif ptype == 'CALL_ACC':
            self._handle_call_acc(decoded, port)
        elif ptype == 'CLEAR_REQ':
            self._handle_clear_req(decoded, port)
        elif ptype == 'CLEAR_CONF':
            self._handle_clear_conf(decoded, port)
        elif ptype == 'DATA':
            self._handle_data(decoded, port, lci)
        elif ptype in ('RR', 'RNR'):
            self._handle_supervisory(decoded, port, lci)
        else:
            return False

        return True

    def _handle_call_req(self, decoded, port):
        called_addr = decoded.get('called_addr', '')
        calling_addr = decoded.get('calling_addr', '')
        facilities = decoded.get('facilities', b'')

        if not called_addr:
            return

        lci = self._lci_pool.allocate()
        if lci == 0:
            logger.warning("[ROSE] No free LCI for CALL_REQ")
            return

        local_lci = decoded.get('lci', 0)
        with self._circuits_lock:
            self._circuits[lci] = {
                'state': CIRCUIT_STATE_CONN_PENDING,
                'lci': lci,
                'remote_lci': local_lci,
                'called_addr': called_addr,
                'calling_addr': calling_addr,
                'port': port,
                'facilities': facilities,
                'created': time.time(),
                'last_activity': time.time(),
                'pr': 0,
                'ps': 0,
                'window_size': self._window_size,
                'retransmissions': 0,
            }

        if self.engine and hasattr(self.engine, 'handle_tx_frame'):
            confirm = encode_rose_call_acc(lci, self._x121_address, facilities)
            self.engine.handle_tx_frame({
                'payload': confirm,
                'pid': 0x01,
            }, port, self.name)

        if self._stats:
            self._stats.record_route_add(
                proto='rose', dest=called_addr,
                metric=_metric_rose(called_addr))
        logger.info(f"[ROSE] CALL_REQ {calling_addr}->{called_addr} LCI={lci}")

    def _handle_call_acc(self, decoded, port):
        calling_addr = decoded.get('calling_addr', '')
        local_lci = decoded.get('lci', 0)

        with self._circuits_lock:
            for lci, info in self._circuits.items():
                if (info.get('calling_addr') == calling_addr
                        and info['state'] == CIRCUIT_STATE_CONN_PENDING):
                    info['state'] = CIRCUIT_STATE_CONNECTED
                    info['last_activity'] = time.time()
                    info['remote_lci'] = local_lci
                    if self._stats:
                        self._stats.record_lookup(
                            dest=calling_addr, source=info.get('called_addr', ''),
                            result='call_acc')
                    logger.info(f"[ROSE] CALL_ACC {calling_addr} LCI={lci}")
                    return

        logger.info(f"[ROSE] CALL_ACC no matching circuit for {calling_addr}")

    def _handle_clear_req(self, decoded, port):
        lci = decoded.get('lci', 0)
        cause = decoded.get('cause', 0)
        diag = decoded.get('diagnostic', 0)

        with self._circuits_lock:
            for my_lci, info in list(self._circuits.items()):
                if info['lci'] == lci or info.get('remote_lci') == lci:
                    info['state'] = CIRCUIT_STATE_DISC_PENDING
                    info['last_activity'] = time.time()
                    self._lci_pool.free(my_lci)
                    del self._circuits[my_lci]

                    if self.engine and hasattr(self.engine, 'handle_tx_frame'):
                        conf = encode_rose_clear_conf(lci)
                        self.engine.handle_tx_frame({
                            'payload': conf,
                            'pid': 0x01,
                        }, port, self.name)

                    if self._stats:
                        self._stats.record_lookup(
                            dest=info.get('called_addr', ''),
                            source=info.get('calling_addr', ''),
                            result='clear_req')
                    logger.info(f"[ROSE] CLEAR_REQ LCI={my_lci} cause={cause}")
                    return

    def _handle_clear_conf(self, decoded, port):
        lci = decoded.get('lci', 0)
        with self._circuits_lock:
            for my_lci, info in list(self._circuits.items()):
                if info['lci'] == lci or info.get('remote_lci') == lci:
                    self._lci_pool.free(my_lci)
                    del self._circuits[my_lci]
                    logger.debug(f"[ROSE] CLEAR_CONF LCI={my_lci}")
                    return

    def _handle_data(self, decoded, port, lci):
        payload = decoded.get('payload', b'')
        pr = decoded.get('pr', 0)
        ps = decoded.get('ps', 0)
        m_bit = decoded.get('m_bit', 0)

        with self._circuits_lock:
            for my_lci, info in self._circuits.items():
                if info['lci'] == lci or info.get('remote_lci') == lci:
                    info['pr'] = pr
                    info['last_activity'] = time.time()
                    if self._stats:
                        self._stats.record_lookup(
                            dest=info.get('called_addr', ''),
                            source=info.get('calling_addr', ''),
                            result='data')
                    if payload:
                        info.setdefault('rx_payloads', []).append(payload)
                        info.setdefault('bytes_received', 0)
                        info['bytes_received'] += len(payload)

                    rr = encode_rose_rr(my_lci, (ps + 1) % 8)
                    if self.engine and hasattr(self.engine, 'handle_tx_frame'):
                        self.engine.handle_tx_frame({
                            'payload': rr,
                            'pid': 0x01,
                        }, info['port'], self.name)
                    return

    def _handle_supervisory(self, decoded, port, lci):
        pr = decoded.get('pr', 0)
        ptype = decoded['packet_type']

        with self._circuits_lock:
            for my_lci, info in self._circuits.items():
                if info['lci'] == lci or info.get('remote_lci') == lci:
                    info['pr'] = pr
                    info['last_activity'] = time.time()
                    if self._stats:
                        self._stats.record_lookup(
                            dest=info.get('called_addr', ''),
                            source=info.get('calling_addr', ''),
                            result=ptype.lower())
                    return

    def heartbeat_tick(self):
        if not self._enabled:
            return
        self._heartbeat_divider += 1
        now = time.time()

        with self._circuits_lock:
            expired = []
            for lci, info in self._circuits.items():
                age = now - info.get('last_activity', now)
                if age > self._circuit_timeout:
                    expired.append(lci)
                    self._lci_pool.free(lci)
            if expired:
                logger.info(f"[ROSE] {len(expired)} circuits timed out")
            for lci in expired:
                del self._circuits[lci]
                logger.debug(f"[ROSE] Circuit LCI={lci} timed out")
                if self._stats:
                    self._stats.record_lookup(
                        dest='', source='', result='circuit_timeout')

    def get_best_route(self, dest: str, proto: str = None) -> dict:
        if proto and proto.lower() != 'rose':
            return None
        if self._filter and not self._filter.is_allowed({'from_call_str': dest}):
            return None

        best = None
        best_len = 0
        for prefix, entry in self._routing_table.items():
            if dest.startswith(prefix) and len(prefix) > best_len:
                best = entry
                best_len = len(prefix)

        if best:
            return {
                'dest': dest,
                'via': best.get('neighbour', ''),
                'port': best.get('port', 0),
                'quality': 200,
                'metric': _metric_rose(dest),
                'protocol': self.name,
                'source': 'static',
                'age_seconds': 0,
            }
        return None

    def get_routes(self) -> list:
        routes = []
        for prefix, entry in self._routing_table.items():
            routes.append({
                'dest': prefix,
                'via': entry.get('neighbour', ''),
                'port': entry.get('port', 0),
                'quality': 200,
                'metric': _metric_rose(prefix),
                'protocol': self.name,
                'source': 'static',
                'age_seconds': 0,
            })
        with self._circuits_lock:
            for lci, info in self._circuits.items():
                routes.append({
                    'dest': info.get('called_addr', ''),
                    'via': info.get('calling_addr', ''),
                    'port': info.get('port', 0),
                    'quality': 128,
                    'metric': _metric_rose(info.get('called_addr', '')),
                    'protocol': self.name,
                    'source': 'circuit',
                    'age_seconds': time.time() - info.get('created', time.time()),
                    'lci': lci,
                    'state': info.get('state', ''),
                })
        return routes

    def get_status(self) -> dict:
        with self._circuits_lock:
            circuit_count = len(self._circuits)
        return {
            'name': self.name,
            'version': self.version,
            'enabled': self._enabled,
            'x121_address': self._x121_address,
            'circuits': circuit_count,
            'routing_table': len(self._routing_table),
            'lci_pool': self._lci_pool.status(),
            'config': {
                'ports': self.config.get('ports', []),
                'circuit_timeout': self._circuit_timeout,
                'window_size': self._window_size,
                'packet_size': self._packet_size,
            },
        }

    def find_circuit_by_lci(self, lci: int) -> dict:
        with self._circuits_lock:
            for info in self._circuits.values():
                if info['lci'] == lci or info.get('remote_lci') == lci:
                    return info
        return None


def _metric_rose(dest: str) -> int:
    if not dest:
        return 255
    return max(1, 255 - min(254, len(dest) * 10))
