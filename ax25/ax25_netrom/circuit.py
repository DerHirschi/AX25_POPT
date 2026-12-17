import time
from threading import RLock

from cfg.logger_config import logger, NETROM_TRAFFIC_LOG
from ax25.ax25_netrom.codec import (
    OP_CONNECT_ACK,
    OP_CONNECT_REQUEST,
    OP_DISCONNECT_ACK,
    OP_DISCONNECT_REQUEST,
    OP_INFO,
    OP_INFO_ACK,
    encode_connect_ack,
    encode_connect_request,
    encode_disconnect,
    encode_info,
    encode_info_ack,
    decode_l3,
    fragment_buffer,
    build_info_fragments,
)


class NetRomCircuit:
    def __init__(self, idx: int, circuit_id: int, role: str, window: int,
                 origin_node: str = '', dest_node: str = '', user: str = ''):
        self.local_idx = int(idx) & 0xFF
        self.local_id = int(circuit_id) & 0xFF
        self.role = role
        self.window = max(1, min(127, int(window)))
        self.origin_node = str(origin_node or '').upper()
        self.dest_node = str(dest_node or '').upper()
        self.user = str(user or '').upper()
        self.state = 'connecting'
        self.remote_idx = 0
        self.remote_id = 0
        self.tx_seq = 0
        self.rx_seq = 0
        self.upstream_conn = None
        self.downstream_conn = None
        self.pairs: dict[int, tuple[int, int]] = {}
        self.unacked: list[dict] = []
        self.queued: list[bytes] = []
        self.last_activity = time.time()
        self.transit_info: dict[tuple, bytes] = {}

    @property
    def local_pair(self) -> tuple[int, int]:
        return (self.local_idx, self.local_id)

    @property
    def remote_pair(self) -> tuple[int, int]:
        return (self.remote_idx, self.remote_id)

    def touch(self):
        self.last_activity = time.time()

    def to_dict(self) -> dict:
        return dict(
            local_idx=self.local_idx,
            local_id=self.local_id,
            remote_idx=self.remote_idx,
            remote_id=self.remote_id,
            role=self.role,
            state=self.state,
            origin_node=self.origin_node,
            dest_node=self.dest_node,
            user=self.user,
            window=self.window,
            tx_seq=self.tx_seq,
            rx_seq=self.rx_seq,
            last_activity=self.last_activity,
        )


class NetRomCircuitManager:
    def __init__(self, router):
        self.router = router
        self._lock = RLock()
        self._circuits: dict[tuple[int, int], NetRomCircuit] = {}
        self._by_connection: dict[int, list[NetRomCircuit]] = {}
        self._upstream: dict[tuple, NetRomCircuit] = {}
        self._next_id = 1

    @property
    def config(self) -> dict:
        return self.router.config if self.router else {}

    def attach_connection(self, connection):
        with self._lock:
            self._by_connection.setdefault(id(connection), [])

    def _allocate(self, role: str, window: int, origin_node='', dest_node='', user='') -> NetRomCircuit:
        with self._lock:
            index = next(
                (item for item in range(256) if (item, self._next_id) not in self._circuits),
                None,
            )
            if index is None:
                raise RuntimeError('NetRom: no free circuit index')
            circuit = NetRomCircuit(index, self._next_id, role, window, origin_node, dest_node, user)
            self._next_id = self._next_id % 255 + 1
            self._circuits[circuit.local_pair] = circuit
            return circuit

    def _register_connection(self, circuit: NetRomCircuit, connection, pair: tuple[int, int] | None = None):
        if connection is None:
            return
        with self._lock:
            circuit.pairs[id(connection)] = tuple(pair or (0, 0))
            circuits = self._by_connection.setdefault(id(connection), [])
            if circuit not in circuits:
                circuits.append(circuit)

    def _get_circuit(self, pair: tuple[int, int]) -> NetRomCircuit | None:
        with self._lock:
            return self._circuits.get((int(pair[0]) & 0xFF, int(pair[1]) & 0xFF))

    def get_circuits(self) -> list[NetRomCircuit]:
        with self._lock:
            return list(self._circuits.values())

    def handle_conn_data(self, connection, payload: bytes) -> bool:
        raw = bytes(payload or b'')
        try:
            NETROM_TRAFFIC_LOG.debug(f'RX CIRCUIT_RAW uid={getattr(connection,"uid","")} fm={getattr(connection,"to_call_str","")} to={getattr(connection,"my_call_str","")} len={len(raw)} hex={raw.hex()}')
        except Exception:
            pass
        try:
            packet = decode_l3(payload, defragment=False)
        except Exception as error:
            logger.error(f'NetRom: circuit decode error: {error}')
            try:
                NETROM_TRAFFIC_LOG.debug(f'RX CIRCUIT_DECODE_ERR uid={getattr(connection,"uid","")} err={error} hex={raw.hex()}')
            except Exception:
                pass
            return True
        if not packet:
            try:
                NETROM_TRAFFIC_LOG.debug(f'RX CIRCUIT_EMPTY uid={getattr(connection,"uid","")} hex={raw.hex()}')
            except Exception:
                pass
            return True
        packet['raw'] = raw
        try:
            NETROM_TRAFFIC_LOG.debug(
                f'RX CIRCUIT op={packet.get("dec_opt",{}).get("Opcode-Value")} name={packet.get("dec_opt",{}).get("Opcode-Name")} '
                f'fm={packet.get("call_from")} to={packet.get("call_to")} idx={packet.get("cir_index")} id={packet.get("cir_ID")} '
                f'yidx={packet.get("your_cir_index")} yid={packet.get("your_cir_ID")} tx={packet.get("tx_seq")} rx={packet.get("rx_seq")} ttl={packet.get("time_to_live")}'
            )
        except Exception:
            pass
        return self.handle_packet(connection, packet)

    def handle_packet(self, connection, packet: dict) -> bool:
        if not packet or 'op_code' not in packet:
            return True
        ttl = int(packet.get('time_to_live', 0))
        if ttl <= 0:
            logger.debug('NetRom: dropped packet with expired/zero TTL')
            return True
        opcode = int(packet.get('dec_opt', {}).get('Opcode-Value', 0))
        try:
            pair = (
                int(packet.get('your_cir_index', packet.get('cir_index', 0))) & 0xFF,
                int(packet.get('your_cir_ID', packet.get('cir_ID', 0))) & 0xFF,
            )
        except (TypeError, ValueError):
            logger.debug('NetRom: dropped packet with invalid circuit pair')
            return True
        circuit = self._get_circuit(pair)
        if opcode == OP_CONNECT_REQUEST:
            logger.info(f'NetRom: RX connect request from={packet.get("call_from")} to={packet.get("call_to")} user={packet.get("user_callsign")} pair={pair} ttl={ttl}')
            return self._handle_connect_request(connection, packet)
        if circuit is None:
            logger.debug(f'NetRom: no circuit for {pair} opcode {opcode} from={packet.get("call_from")} to={packet.get("call_to")} (likely L3RTT/unsolicited/other node)')
            try:
                NETROM_TRAFFIC_LOG.debug(f'RX NO_CIRCUIT op={opcode} fm={packet.get("call_from")} to={packet.get("call_to")} pair={pair} hex={bytes(packet.get("raw",b"")).hex()}')
            except Exception:
                pass
            return True
        circuit.touch()
        if opcode == OP_CONNECT_ACK:
            return self._handle_connect_ack(circuit, connection, packet)
        if opcode in (OP_DISCONNECT_REQUEST, OP_DISCONNECT_ACK):
            return self._handle_disconnect(circuit, connection, packet, opcode)
        if opcode == OP_INFO:
            return self._handle_info(circuit, connection, packet)
        if opcode == OP_INFO_ACK:
            return self._handle_info_ack(circuit, connection, packet)
        logger.debug(f'NetRom: dropped unsupported opcode {opcode} on circuit {circuit.local_pair}')
        return True

    def _decrement_ttl(self, raw: bytearray | bytes) -> bytes:
        data = bytearray(raw)
        if len(data) > 14 and data[14] > 0:
            data[14] -= 1
        return bytes(data)

    def _forward_raw(self, circuit: NetRomCircuit, connection, packet: dict):
        raw = self._decrement_ttl(packet.get('raw', b''))
        if not raw:
            return False
        other = self._other_connection(circuit, connection)
        if other is None:
            return False
        try:
            NETROM_TRAFFIC_LOG.debug(f'TX FORWARD uid={getattr(other,"uid","")} to={getattr(other,"to_call_str","")} len={len(raw)} hex={raw.hex()}')
        except Exception:
            pass
        other.send_protocol_data(raw)
        circuit.touch()
        return True

    def _other_connection(self, circuit: NetRomCircuit, connection):
        if connection is circuit.upstream_conn and circuit.downstream_conn is not None:
            return circuit.downstream_conn
        if connection is circuit.downstream_conn and circuit.upstream_conn is not None:
            return circuit.upstream_conn
        return None

    def _handle_connect_request(self, connection, packet: dict) -> bool:
        destination = str(packet.get('call_to', '')).upper()
        if not self.router.owns_call(destination):
            return self._transit_connect(connection, packet)
        user = str(packet.get('user_callsign', ''))
        user_call, _, origin_node = user.partition('@')
        origin_node = origin_node or str(packet.get('call_from', '')).upper()
        window = min(int(self.config.get('window', 2) or 2), int(packet.get('window_size', 2) or 2))
        circuit = self._allocate('answer', window, origin_node, destination, user_call)
        circuit.state = 'connected'
        circuit.remote_idx = int(packet.get('cir_index', 0))
        circuit.remote_id = int(packet.get('cir_ID', 0))
        circuit.rx_seq = 0
        circuit.tx_seq = 0
        circuit.upstream_conn = connection
        self._register_connection(circuit, connection, circuit.remote_pair)
        ack = encode_connect_ack(
            self.router.own_call(destination),
            origin_node,
            int(self.config.get('ttl', 2) or 2),
            circuit.remote_idx,
            circuit.remote_id,
            circuit.local_idx,
            circuit.local_id,
            circuit.window,
        )
        try:
            NETROM_TRAFFIC_LOG.debug(f'TX CONN_ACK to={getattr(connection,"to_call_str","")} uid={getattr(connection,"uid","")} len={len(ack)} hex={ack.hex()}')
        except Exception:
            pass
        connection.send_protocol_data(ack)
        # Create a dedicated NetRom L4 session for the incoming user connect.
        # Do NOT attach to the neighbor node-link connection, otherwise the remote
        # user ends up in the node-link NETROM CLI.
        try:
            self.router._create_incoming_session(
                connection=connection,
                circuit=circuit,
                user_call=user_call or origin_node,
                origin_node=origin_node,
                destination=destination,
            )
        except Exception as error:
            logger.error(f'NetRom: failed to create incoming L4 session: {error}')
            try:
                connection.send_sys_Msg_to_gui(f'\r*** NET/ROM session setup failed: {error}\r')
            except Exception:
                pass
        logger.info(f'NetRom: connect from {user or origin_node} on circuit {circuit.local_pair}')
        return True

    def _transit_connect(self, connection, packet: dict) -> bool:
        destination = str(packet.get('call_to', '')).upper()
        origin = str(packet.get('call_from', '')).upper()
        neighbor = str(getattr(connection, 'to_call_str', '') or '').upper()
        route = self.router.find_route(destination, exclude={neighbor, origin})
        if not route:
            logger.info(f'NetRom: no route for transit connect to {destination}')
            return False
        other = self.router.open_neighbor_connection(route)
        if not other:
            return False
        user = str(packet.get('user_callsign', ''))
        user_call, _, origin_node = user.partition('@')
        origin_node = origin_node or origin
        circuit = self._allocate('transit', int(packet.get('window_size', 2) or 2), origin_node, destination, user_call)
        circuit.upstream_conn = connection
        circuit.downstream_conn = other
        self._register_connection(circuit, connection, (packet.get('cir_index', 0), packet.get('cir_ID', 0)))
        self._register_connection(circuit, other)
        self._upstream[(origin, destination, circuit.pairs[id(connection)])] = circuit
        request = encode_connect_request(
            origin,
            destination,
            max(0, int(packet.get('time_to_live', 2)) - 1),
            circuit.local_idx,
            circuit.local_id,
            circuit.window,
            user_call,
            origin_node,
            packet.get('uplink_node', ''),
            packet.get('via_list', []),
            packet.get('timeout', 0),
        )
        other.send_protocol_data(request)
        return True

    def _handle_connect_ack(self, circuit: NetRomCircuit, connection, packet: dict) -> bool:
        if circuit.role == 'transit':
            upstream = circuit.upstream_conn
            if upstream is None:
                return False
            upstream_pair = circuit.pairs.get(id(upstream), (0, 0))
            window = int(packet.get('window_size', circuit.window) or circuit.window)
            ack = encode_connect_ack(
                self.router.own_call(),
                circuit.origin_node,
                int(self.config.get('ttl', 2) or 2),
                upstream_pair[0],
                upstream_pair[1],
                circuit.local_idx,
                circuit.local_id,
                window,
                bool(packet.get('choke', 0)),
            )
            upstream.send_protocol_data(ack)
            circuit.state = 'connected' if not packet.get('choke') else 'closed'
            return True
        if circuit.role == 'origin' and not packet.get('choke'):
            circuit.remote_idx = int(packet.get('my_cir_index', 0))
            circuit.remote_id = int(packet.get('my_cir_ID', 0))
            circuit.window = max(1, min(circuit.window, int(packet.get('window_size', circuit.window) or circuit.window)))
            circuit.state = 'connected'
            self._register_connection(circuit, connection, circuit.remote_pair)
            queued = list(circuit.queued)
            circuit.queued.clear()
            for data in queued:
                self.send_user_data(circuit, data)
        else:
            circuit.state = 'closed'
        return True

    def _remote_call(self, circuit: NetRomCircuit) -> str:
        if circuit.role == 'answer':
            return circuit.origin_node or getattr(circuit.upstream_conn, 'to_call_str', '') or circuit.dest_node
        return circuit.dest_node or circuit.origin_node

    def _local_call(self, circuit: NetRomCircuit) -> str:
        return self.router.own_call(circuit.dest_node or circuit.origin_node)

    def _handle_disconnect(self, circuit: NetRomCircuit, connection, packet: dict, opcode: int) -> bool:
        if circuit.role == 'transit':
            return self._forward_raw(circuit, connection, packet)
        if opcode == OP_DISCONNECT_REQUEST:
            pair = circuit.pairs.get(id(connection), circuit.remote_pair)
            ack = encode_disconnect(
                self._local_call(circuit),
                self._remote_call(circuit),
                int(self.config.get('ttl', 2) or 2),
                pair[0],
                pair[1],
                acknowledge=True,
            )
            connection.send_protocol_data(ack)
        self._close_circuit(circuit, notify=True)
        return True

    def _handle_info(self, circuit: NetRomCircuit, connection, packet: dict) -> bool:
        if circuit.role == 'transit':
            return self._forward_raw(circuit, connection, packet)
        expected = circuit.rx_seq
        tx_seq = int(packet.get('tx_seq', 0))
        pair = circuit.pairs.get(id(connection), circuit.remote_pair)
        if tx_seq != expected:
            ack = encode_info_ack(
                self._local_call(circuit),
                self._remote_call(circuit),
                int(self.config.get('ttl', 2) or 2),
                pair[0],
                pair[1],
                expected,
                nak=True,
            )
            connection.send_protocol_data(ack)
            return True
        source = str(packet.get('call_from', '')).upper()
        destination = str(packet.get('call_to', '')).upper()
        more = bool(packet.get('dec_opt', {}).get('More-Follows', 0))
        key = (source, destination, pair[0], pair[1], tx_seq)
        information = bytes(packet.get('information', b''))
        complete = fragment_buffer.add_fragment(key, information, more)
        if not more or complete:
            data = complete or information
            if data and str(destination).upper() != 'L3RTT':
                session = getattr(circuit, 'session', None)
                if session is not None and hasattr(session, 'receive_netrom_data'):
                    session.receive_netrom_data(data)
                elif hasattr(connection, 'exec_cli'):
                    connection.exec_cli(data)
        circuit.rx_seq = (circuit.rx_seq + 1) % 256
        ack = encode_info_ack(
            self._local_call(circuit),
            self._remote_call(circuit),
            int(self.config.get('ttl', 2) or 2),
            pair[0],
            pair[1],
            circuit.rx_seq,
        )
        connection.send_protocol_data(ack)
        return True

    def _handle_info_ack(self, circuit: NetRomCircuit, connection, packet: dict) -> bool:
        if circuit.role == 'transit':
            return self._forward_raw(circuit, connection, packet)
        rx_seq = int(packet.get('rx_seq', 0))
        with self._lock:
            circuit.unacked = [item for item in circuit.unacked if item['seq'] >= rx_seq]
            if packet.get('dec_opt', {}).get('NAK'):
                for item in circuit.unacked:
                    if item['seq'] == rx_seq:
                        connection.send_protocol_data(item['frame'])
                        item['time'] = time.time()
        return True

    def start_circuit(self, destination: str, user_call: str = '', initial_data: bytes = b'', port_id=-1):
        destination = str(destination or '').strip().upper()
        route = self.router.find_route(destination)
        if not route:
            return None
        own_call = self.router.own_call(route.port_id)
        connection = self.router.open_neighbor_connection(route, port_id=port_id)
        if not connection:
            return None
        window = int(self.config.get('window', 2) or 2)
        circuit = self._allocate('origin', window, own_call, destination, user_call)
        circuit.downstream_conn = connection
        self._register_connection(circuit, connection)
        request = encode_connect_request(
            own_call,
            destination,
            int(self.config.get('ttl', 2) or 2),
            circuit.local_idx,
            circuit.local_id,
            circuit.window,
            user_call or own_call,
            own_call,
        )
        connection.send_protocol_data(request)
        if initial_data:
            circuit.queued.append(initial_data)
        return circuit

    def close_circuit(self, circuit: NetRomCircuit):
        if circuit is None:
            return
        if circuit.state not in ('closed',):
            connection = circuit.downstream_conn or circuit.upstream_conn
            if connection:
                pair = circuit.pairs.get(id(connection), circuit.remote_pair)
                try:
                    connection.send_protocol_data(encode_disconnect(
                        self._local_call(circuit),
                        self._remote_call(circuit),
                        int(self.config.get('ttl', 2) or 2),
                        pair[0],
                        pair[1],
                    ))
                except Exception:
                    pass
        self._close_circuit(circuit, notify=False)

    def send_user_data(self, circuit: NetRomCircuit, data: bytes) -> bool:
        if circuit.state != 'connected' or circuit.role == 'transit':
            if circuit.state == 'connecting':
                circuit.queued.append(bytes(data or b''))
                return True
            return False
        connection = circuit.downstream_conn or circuit.upstream_conn
        if connection is None:
            return False
        pair = circuit.pairs.get(id(connection), circuit.remote_pair)
        ttl = int(self.config.get('ttl', 2) or 2)
        frames = build_info_fragments(
            self._local_call(circuit),
            self._remote_call(circuit),
            ttl,
            pair[0],
            pair[1],
            circuit.tx_seq,
            circuit.rx_seq,
            bytes(data or b''),
        )
        with self._lock:
            for frame in frames:
                seq = circuit.tx_seq
                circuit.unacked.append(dict(seq=seq, frame=frame, time=time.time()))
                connection.send_protocol_data(frame)
                circuit.tx_seq = (circuit.tx_seq + 1) % 256
            circuit.touch()
        return True

    def _close_circuit(self, circuit: NetRomCircuit, notify=False):
        with self._lock:
            circuit.state = 'closed'
            self._circuits.pop(circuit.local_pair, None)
            for key, item in list(self._upstream.items()):
                if item is circuit:
                    del self._upstream[key]
            for circuit_list in self._by_connection.values():
                if circuit in circuit_list:
                    circuit_list.remove(circuit)
        session = getattr(circuit, 'session', None)
        if session is not None and hasattr(session, 'on_netrom_disconnect'):
            try:
                session.on_netrom_disconnect()
            except Exception:
                pass
        if notify:
            connection = circuit.downstream_conn or circuit.upstream_conn
            if connection and hasattr(connection, 'send_sys_Msg_to_gui'):
                connection.send_sys_Msg_to_gui('\r*** NET/ROM circuit closed\r')

    def close_for_connection(self, connection):
        with self._lock:
            circuits = list(self._by_connection.pop(id(connection), []))
        for circuit in circuits:
            self._close_circuit(circuit)

    def tick(self, timestamp=None):
        timestamp = float(timestamp or time.time())
        timeout = float(self.config.get('circuit_timeout', 180) or 180)
        retry = float(self.config.get('retry_interval', 10) or 10)
        max_tries = int(self.config.get('max_tries', 8) or 8)
        for circuit in self.get_circuits():
            try:
                if timestamp - float(getattr(circuit, 'last_activity', timestamp)) > timeout:
                    connection = circuit.downstream_conn or circuit.upstream_conn
                    if connection and circuit.state != 'closed':
                        pair = circuit.pairs.get(id(connection), circuit.remote_pair) or (0, 0)
                        try:
                            connection.send_protocol_data(encode_disconnect(
                                self.router.own_call(),
                                circuit.dest_node or circuit.origin_node,
                                int(self.config.get('ttl', 2) or 2),
                                int(pair[0]) & 0xFF,
                                int(pair[1]) & 0xFF,
                            ))
                        except Exception:
                            pass
                    self._close_circuit(circuit)
                    continue
                if circuit.state != 'connected':
                    continue
                for item in list(getattr(circuit, 'unacked', []) or []):
                    if timestamp - float(item.get('time', timestamp)) < retry:
                        continue
                    if int(item.get('tries', 0) or 0) >= max_tries:
                        self._close_circuit(circuit)
                        break
                    connection = circuit.downstream_conn or circuit.upstream_conn
                    if connection:
                        try:
                            connection.send_protocol_data(item.get('frame', b''))
                        except Exception:
                            self._close_circuit(circuit)
                            break
                    item['time'] = timestamp
                    item['tries'] = int(item.get('tries', 0) or 0) + 1
            except Exception as error:
                logger.error(f'NetRom: circuit tick error for {getattr(circuit, "local_pair", "?")}: {error}')

    def close_all(self):
        for circuit in self.get_circuits():
            self._close_circuit(circuit)
        self._by_connection.clear()
        self._upstream.clear()
