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
from ax25.ax25_netrom.ax25NetRomEnc import (
    encode_netrom_ui, encode_opcode, decode_netrom_ui_payload,
)


OPCODE_CONN_REQ = 0x01
OPCODE_CONN_ACK = 0x02
OPCODE_DIS_REQ = 0x03
OPCODE_DIS_ACK = 0x04
OPCODE_INFO = 0x05
OPCODE_INFO_ACK = 0x06
OPCODE_PID_CHG = 0x07


class NetRomProtocol(RoutingProtocol):
    pid = 0xCF
    name = "NET/ROM"
    version = "2.0"

    def __init__(self, engine, config):
        super().__init__(engine, config)
        self._nodes = {}
        self._nodes_lock = threading.Lock()
        self._broadcast_timer = 0
        self._circuit_table = None
        self._stats = None
        self._params = None
        self._filter = None
        self._my_alias = config.get('node_alias', 'NODE').upper()
        self._default_quality = config.get('default_quality', 200)
        self._min_quality = config.get('min_quality', 50)
        self._obsolescence_initial = config.get('obsolescence_initial', 3)
        self._broadcast_interval = config.get('broadcast_interval', 60)
        self._ttl_default = config.get('ttl_default', 30)
        self._max_nodes = config.get('max_nodes', 500)
        self._circuit_timeout = config.get('circuit_timeout', 300)
        self._t1 = config.get('t1', 10)
        self._t2 = config.get('t2', 5)
        self._t3 = config.get('t3', 60)
        self._t4 = config.get('t4', 300)
        self._n2 = config.get('n2', 5)
        self._autorouting_enabled = config.get('autorouting', True)
        self._heartbeat_divider = 0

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
        netrom_cfg = frame.get('netrom_cfg', {})
        raw_opcode = netrom_cfg.get('opcode', 0)
        source_call = frame.get('from_call_str', '').upper()
        if not source_call:
            source_call = netrom_cfg.get('src_call', '').upper()

        if raw_opcode == 0 and not netrom_cfg.get('circuit_index'):
            self._handle_ui_frame(frame, port, source_call, netrom_cfg)
            return True

        is_connect = raw_opcode in (OPCODE_CONN_REQ, OPCODE_CONN_ACK,
                                    OPCODE_DIS_REQ, OPCODE_DIS_ACK,
                                    OPCODE_INFO, OPCODE_INFO_ACK,
                                    OPCODE_PID_CHG)
        if is_connect:
            self._handle_transport_frame(frame, port, source_call, netrom_cfg)
            return True

        if raw_opcode == 0:
            self._handle_ui_frame(frame, port, source_call, netrom_cfg)

        return True

    def _handle_ui_frame(self, frame, port, source_call, netrom_cfg):
        raw = netrom_cfg.get('payload', frame.get('payload', b''))
        if isinstance(raw, str):
            raw = raw.encode('latin-1')

        if len(raw) >= 7 and raw[0] == 0xFF:
            decoded = decode_netrom_ui_payload(raw)
            alias = decoded['alias']
            nb_count = len(decoded['neighbors'])
            logger.info(f"[NET/ROM] UI broadcast from {source_call} alias={alias} "
                        f"{nb_count} nodes port={port}")
            self._update_node(source_call, alias, port, quality=0, source='dyn')
            for nb in decoded['neighbors']:
                nb_call = nb['callsign']
                if nb_call:
                    quality = nb.get('quality', self._default_quality)
                    self._update_node(nb_call, nb.get('alias', ''),
                                      port, quality, nb_call,
                                      source='dyn')

            # TNN AutoRouting: create local link for broadcasting node
            if self._autorouting_enabled and self._filter and source_call:
                self._filter.add_local_link(
                    callsign=source_call, port=port, quality=1,
                    broadcast=True, autolink=True, mh_source=False,
                )

            if self._filter:
                self._filter.linkcheck_rx(source_call)

    def _update_node(self, callsign, alias, port, quality=0,
                     best_neighbor='', source='dyn'):
        callsign = callsign.upper()
        with self._nodes_lock:
            now = time.time()
            existing = self._nodes.get(callsign)
            if existing:
                if quality > existing.get('quality', 0):
                    existing['quality'] = quality
                if alias and not existing.get('alias'):
                    existing['alias'] = alias
                if best_neighbor and not existing.get('best_neighbor'):
                    existing['best_neighbor'] = best_neighbor
                existing['port'] = port
                existing['timestamp'] = now
                existing['obsolescence'] = self._obsolescence_initial
            else:
                if len(self._nodes) >= self._max_nodes:
                    return
                self._nodes[callsign] = {
                    'callsign': callsign,
                    'alias': alias,
                    'quality': quality or self._default_quality,
                    'best_neighbor': best_neighbor,
                    'port': port,
                    'timestamp': now,
                    'obsolescence': self._obsolescence_initial,
                    'source': source,
                }
                logger.info(f"[NET/ROM] New node {callsign} alias={alias} "
                            f"q={quality or self._default_quality} port={port} source={source}")
        if self._stats:
            self._stats.record_route_add(proto='netrom', dest=callsign,
                                         metric=_metric_from_quality(quality))

    def _handle_transport_frame(self, frame, port, source_call, netrom_cfg):
        ci = netrom_cfg.get('circuit_index', 0)
        cid = netrom_cfg.get('circuit_id', 0)
        opcode = netrom_cfg.get('opcode', 0)
        dest_call = netrom_cfg.get('dst_call', frame.get('to_call_str', '')).upper()
        source_call = netrom_cfg.get('src_call', source_call)

        entry = None
        if self._circuit_table:
            entry = self._circuit_table.get_circuit(ci, cid)

        if opcode == OPCODE_CONN_REQ and not entry and self._circuit_table:
            window = netrom_cfg.get('window_size', 4)
            new_entry = self._circuit_table.create_circuit(
                source_call, dest_call, port, protocol='NET/ROM', window_size=window)
            new_entry.set_state(CIRCUIT_STATE_CONN_PENDING)
            if self._stats:
                self._stats.record_lookup(dest=dest_call, source=source_call, result='conn_req')
            logger.info(f"[NET/ROM] CONN_REQ {source_call}->{dest_call} ci={ci} cid={cid}")

        elif opcode == OPCODE_CONN_ACK and entry:
            entry.set_state(CIRCUIT_STATE_CONNECTED)
            if self._stats:
                self._stats.record_lookup(dest=dest_call, source=source_call, result='conn_ack')

        elif opcode == OPCODE_DIS_REQ and entry:
            entry.set_state(CIRCUIT_STATE_DISC_PENDING)
            entry.close_reason = 'remote_disconnect'

        elif opcode == OPCODE_DIS_ACK and entry:
            entry.set_state(CIRCUIT_STATE_IDLE)
            if self._circuit_table:
                self._circuit_table._circuits.pop((ci, cid), None)

        elif opcode == OPCODE_INFO and entry:
            entry.record_rx(len(netrom_cfg.get('payload', b'')))
            if entry.state != CIRCUIT_STATE_CONNECTED:
                entry.set_state(CIRCUIT_STATE_CONNECTED)

        elif opcode == OPCODE_INFO_ACK and entry:
            if self._stats:
                self._stats.record_lookup(dest=dest_call, source=source_call, result='info_ack')

    def heartbeat_tick(self):
        if not self._enabled:
            return
        self._heartbeat_divider += 1
        now = time.time()

        with self._nodes_lock:
            expired = []
            for call, info in self._nodes.items():
                info['obsolescence'] = info.get('obsolescence', self._obsolescence_initial) - 1
                if info['obsolescence'] <= 0:
                    expired.append(call)
            for call in expired:
                del self._nodes[call]
                logger.info(f"[NET/ROM] Node {call} expired")
                if self._stats:
                    self._stats.record_route_remove(proto='netrom', dest=call)

        if self._circuit_table:
            for entry in list(self._circuit_table._circuits.values()):
                proto = getattr(entry, 'protocol', '')
                if proto.upper() != 'NET/ROM':
                    continue
                age = now - entry.last_activity
                if entry.state == CIRCUIT_STATE_CONNECTED and age > self._t4:
                    entry.set_state(CIRCUIT_STATE_TIMEOUT)
                    if self._stats:
                        self._stats.record_lookup(dest=entry.dest, source=entry.source,
                                                  result='circuit_timeout')
                elif entry.state in (CIRCUIT_STATE_CONN_PENDING,
                                     CIRCUIT_STATE_DISC_PENDING) and age > self._t1:
                    entry.retransmissions += 1
                    if entry.retransmissions >= self._n2:
                        entry.set_state(CIRCUIT_STATE_TIMEOUT)
                        if self._stats:
                            self._stats.record_lookup(dest=entry.dest, source=entry.source,
                                                      result='circuit_timeout')

        if self._heartbeat_divider >= self._broadcast_interval * 10:
            self._heartbeat_divider = 0
            self._send_node_broadcast()

    def _send_node_broadcast(self):
        my_call = self.config.get('node_call', 'N0CALL')
        neighbors = []
        with self._nodes_lock:
            for call, info in list(self._nodes.items())[:self._max_nodes]:
                if info.get('quality', 0) >= self._min_quality:
                    neighbors.append({
                        'callsign': call,
                        'alias': info.get('alias', ''),
                        'best_neighbor': info.get('best_neighbor', ''),
                        'quality': info.get('quality', 0),
                    })
        if not neighbors:
            return
        payload = encode_netrom_ui(self._my_alias, neighbors)
        if self.engine and hasattr(self.engine, 'handle_tx_frame'):
            for port in self.config.get('ports', [0]):
                self.engine.handle_tx_frame({
                    'payload': payload,
                    'pid': 0xCF,
                    'netrom_cfg': {'opcode': 0},
                }, port, self.name)
        logger.info(f"[NET/ROM] Broadcast {len(neighbors)} nodes from {my_call}")

    def get_best_route(self, dest: str, proto: str = None) -> dict:
        if proto and proto.lower() != 'netrom':
            return None
        dest = dest.upper()
        with self._nodes_lock:
            info = self._nodes.get(dest)
            if not info:
                return None
            if self._filter:
                if not self._filter.is_allowed({'from_call_str': dest}):
                    return None
            return {
                'dest': dest,
                'via': info.get('best_neighbor', ''),
                'port': info.get('port', 0),
                'quality': info.get('quality', 0),
                'metric': _metric_from_quality(info.get('quality', 0)),
                'protocol': self.name,
                'source': 'dyn',
                'age_seconds': time.time() - info.get('timestamp', 0),
            }

    def get_routes(self) -> list:
        routes = []
        with self._nodes_lock:
            for call, info in self._nodes.items():
                routes.append({
                    'dest': call,
                    'alias': info.get('alias', ''),
                    'via': info.get('best_neighbor', ''),
                    'port': info.get('port', 0),
                    'quality': info.get('quality', 0),
                    'metric': _metric_from_quality(info.get('quality', 0)),
                    'protocol': self.name,
                    'source': info.get('source', 'dyn'),
                    'age_seconds': time.time() - info.get('timestamp', 0),
                })
        return routes

    def get_status(self) -> dict:
        return {
            'name': self.name,
            'version': self.version,
            'enabled': self._enabled,
            'nodes': len(self._nodes),
            'max_nodes': self._max_nodes,
            'default_quality': self._default_quality,
            'broadcast_interval': self._broadcast_interval,
            'circuits': len(self._circuit_table._circuits) if self._circuit_table else 0,
            'config': {
                'node_alias': self._my_alias,
                'ports': self.config.get('ports', []),
                't1': self._t1,
                't2': self._t2,
                't3': self._t3,
                't4': self._t4,
                'n2': self._n2,
            },
        }


def _metric_from_quality(quality: int) -> int:
    if quality <= 0:
        return 255
    return max(1, 255 - quality)
