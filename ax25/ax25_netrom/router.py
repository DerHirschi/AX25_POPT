import time

from cfg.logger_config import logger, NETROM_TRAFFIC_LOG
from core.routing.base import RoutingProtocol
from core.routing.models import NeighborInfo, NodeInfo, Route, norm_call
from ax25.ax25_netrom.circuit import NetRomCircuitManager
from cfg.popt_config import POPT_CFG
from cfg.constant import CLI_TYP_NO_CLI
from cfg.default_config import getNew_station_cfg
from ax25.ax25_netrom.codec import (
    MAX_NODES_PER_FRAME,
    NETROM_PID,
    decode_ax25call,
    decode_l3,
    decode_nodes_broadcast,
    encode_RIF,
    encode_info,
    encode_nodes_broadcast,
    fragment_buffer,
)

def _nr_log(direction: str, kind: str, **fields):
    try:
        parts = [f'{direction}', f'{kind}']
        for k, v in fields.items():
            if isinstance(v, (bytes, bytearray)):
                b = bytes(v)
                parts.append(f'{k}_len={len(b)}')
                parts.append(f'{k}_hex={b[:512].hex()}')
            else:
                parts.append(f'{k}={v}')
        NETROM_TRAFFIC_LOG.debug(' '.join(parts))
    except Exception:
        pass


class NetRomRouter(RoutingProtocol):
    name = 'netrom'

    def __init__(self, engine=None):
        super().__init__(engine)
        self.circuits = NetRomCircuitManager(self)
        self._next_broadcast = time.time() + 60
        self._next_broadcast_ports: dict[int, float] = {}
        self._connections: dict[int, object] = {}

    @property
    def config(self) -> dict:
        config = self.engine.get_config() if self.engine else {}
        return dict(config.get('netrom', {}) or {})

    def _enabled(self) -> bool:
        config = self.engine.get_config() if self.engine else {}
        return bool(config.get('enabled', True) and self.config.get('enabled', True))

    def start(self):
        super().start()
        interval = self._nodes_interval()
        # send first NODES broadcast soon so neighbors learn our reachable destinations
        self._next_broadcast = time.time() + min(30.0, max(1.0, interval))
        self._next_broadcast_ports = {}
        self._neighbor_retry = {}
        self._inp_state = {}
        self.sync_neighbor_links()
        logger.info('NetRom: router started')

    def stop(self):
        super().stop()
        self.circuits.close_all()
        logger.info('NetRom: router stopped')

    def _get_popt_handler(self):
        return self.engine.popt_handler if self.engine else None

    def _configured_node_call(self) -> str:
        return norm_call(self.config.get('node_call', ''))

    def _own_calls(self, port_id=-1) -> set[str]:
        calls = set()
        configured = self._configured_node_call()
        if configured:
            calls.add(configured)
        handler = self._get_popt_handler()
        if handler:
            try:
                if int(port_id) >= 0:
                    calls.update(norm_call(item) for item in handler.userDB.get_all_calls() if item)
                else:
                    calls.update(norm_call(item) for item in handler.userDB.get_all_calls() if item)
            except Exception:
                pass
            try:
                from cfg.popt_config import POPT_CFG
                if int(port_id) >= 0:
                    station_calls = POPT_CFG.get_stationCalls_fm_port(int(port_id))
                else:
                    station_calls = POPT_CFG.get_all_stationCalls()
                calls.update(norm_call(item) for item in station_calls if item)
            except Exception:
                pass
        return {item for item in calls if item and item != 'INVALID'}

    def own_call(self, port_id=-1) -> str:
        configured = self._configured_node_call()
        if configured:
            return configured
        try:
            from cfg.popt_config import POPT_CFG
            if int(port_id) >= 0:
                calls = POPT_CFG.get_stationCalls_fm_port(int(port_id))
            else:
                calls = POPT_CFG.get_all_stationCalls()
            for call in calls or []:
                if norm_call(call):
                    return norm_call(call)
        except Exception:
            pass
        return ''

    def owns_call(self, call: str) -> bool:
        call = norm_call(call)
        if not call:
            return False
        aliases = {norm_call(self.config.get('alias', '')), norm_call(self.own_call())}
        aliases.discard('')
        return call in self._own_calls() or call in aliases

    def find_route(self, destination: str, exclude: set | None = None):
        excluded = {norm_call(item) for item in (exclude or set())}
        excluded.update(self._own_calls())
        return self.routing_table.best_route(destination, protocol='netrom', exclude=excluded)

    def _find_active_neighbor_connection(self, neighbour: str, port_id=-1):
        neighbour = norm_call(neighbour)
        for conn in list(self._connections.values()):
            try:
                to_call = norm_call(getattr(conn, 'to_call_str', ''))
                conn_port = int(getattr(conn, 'port_id', -1))
                if to_call != neighbour:
                    continue
                if int(port_id) >= 0 and conn_port != int(port_id):
                    continue
                # prefer connected/active ax25 connections
                state = getattr(conn, 'l3_state_id', None)
                if state in (0, 1):
                    continue
                return conn
            except Exception:
                continue
        return None

    def open_neighbor_connection(self, route, port_id=-1):
        handler = self._get_popt_handler()
        connection_manager = getattr(handler, 'connection_manager', None)
        if connection_manager is None:
            return None
        neighbour = norm_call(route.next_hop)
        own_call = str(self._configured_node_call() or '').upper().strip()
        if not own_call:
            logger.warning(f'NetRom: cannot open neighbor connection to {neighbour} - routing.netrom.node_call not configured')
            return None
        if not neighbour:
            return None
        existing = self._find_active_neighbor_connection(
            neighbour,
            int(route.port_id) if int(route.port_id) >= 0 else int(port_id),
        )
        if existing is not None:
            self.attach_connection(existing)
            return existing
        try:
            route_port = int(route.port_id) if int(route.port_id) >= 0 else int(port_id)
            entry = self.get_neighbor_link(neighbour) or {}
            axip_add = self._resolve_axip_for_link(neighbour, route_port, entry)
            via = [norm_call(v) for v in list(entry.get('via', []) or []) if norm_call(v)]
            connection, _ = connection_manager.new_outgoing_connection(
                dest_call=neighbour,
                own_call=own_call,
                via_calls=via,
                port_id=route_port,
                channel=0,          # hidden/service
                is_service=True,
                netrom_neighbor_link=True,
                exclusive=bool(via) or route_port >= 0,
                axip_add=axip_add,
            )
        except Exception as error:
            logger.error(f'NetRom: neighbor connection to {neighbour} failed: {error}')
            return None
        if connection:
            self.attach_connection(connection)
        return connection or None

    def attach_connection(self, connection):
        if not self.enabled:
            return False
        self._connections[id(connection)] = connection
        self.circuits.attach_connection(connection)
        if hasattr(connection, 'set_protocol_handler'):
            connection.set_protocol_handler(self)
        return True

    def on_connection_open(self, connection):
        return self.attach_connection(connection)

    def on_connection_close(self, connection):
        self._connections.pop(id(connection), None)
        self.circuits.close_for_connection(connection)

    def _create_incoming_session(self, connection, circuit, user_call: str, origin_node: str, destination: str):
        handler = self._get_popt_handler()
        if not handler or not hasattr(handler, 'connection_manager'):
            return None
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        own_call = norm_call(destination) or norm_call(self.own_call(getattr(connection, 'port_id', -1)))
        remote = norm_call(user_call) or norm_call(origin_node)
        session = NetRomL4Session(
            handler,
            dest_call=remote,
            own_call=own_call,
            port_id=int(getattr(connection, 'port_id', -1) or -1),
            circuit=circuit,
        )
        # Use a real user-facing CLI for incoming NetRom user sessions.
        try:
            user_db = getattr(handler, 'userDB', None)
            user_ent = user_db.get_entry(remote) if user_db and hasattr(user_db, 'get_entry') else None
            if user_ent is not None:
                session.user_db_ent = user_ent
                session.last_connect = getattr(user_ent, 'last_conn', None)
            # Prefer destination station config (node call), fallback to base call, then default.
            session._stat_cfg = dict(
                POPT_CFG.get_stat_CFG_fm_call(own_call)
                or POPT_CFG.get_stat_CFG_fm_call(str(own_call).split('-')[0])
                or getNew_station_cfg()
            )
            # NetRom-L4 user session uses destination station's configured CLI.
            # NETROM is reserved for node<>node INP/link service sessions.
            cli_key = str(session._stat_cfg.get('stat_parm_cli', '') or '').upper()
            if cli_key in ('NETROM', '', 'NONE'):
                fallback = str((getNew_station_cfg() or {}).get('stat_parm_cli', CLI_TYP_NO_CLI) or CLI_TYP_NO_CLI).upper()
                if fallback in ('NETROM', '', 'NONE'):
                    fallback = 'NODE'
                session._stat_cfg['stat_parm_cli'] = fallback
            session._init_cli()
        except Exception:
            pass
        session._incoming_conn = True
        setattr(circuit, 'session', session)
        cm = handler.connection_manager
        cm.netrom_connections[session.uid] = session
        # User-facing NetRom-L4 session: assign normal channel (>=1), not monitor channel 0 / not service channel.
        cm.insert_new_connection_PH(new_conn=session, ind=1, is_service=False)
        cm.accept_new_connection(session)
        session.send_sys_Msg_to_gui(f'\r*** NET/ROM connect from {user_call or origin_node}\r')
        _nr_log('INFO', 'L4_INCOMING_SESSION', uid=session.uid, ch=session.ch_index, fm=remote, to=own_call, port=session.port_id, cli=session.cli_type)
        try:
            session.start_cli()
        except Exception as e:
            logger.error(f'NetRom: incoming session start_cli failed: {e}')
        return session

    def _neighbor_entries(self) -> list[dict]:
        return self._neighbor_links()

    def _neighbor_links(self) -> list[dict]:
        links = list((self.config.get('neighbors', []) or []))
        out = []
        for entry in links:
            if not isinstance(entry, dict):
                continue
            call = norm_call(entry.get('call', ''))
            if not call:
                continue
            out.append(dict(
                call=call,
                alias=str(entry.get('alias', '') or '').upper().strip(),
                port_id=int(entry.get('port_id', -1) or -1),
                via=[norm_call(v) for v in list(entry.get('via', []) or []) if norm_call(v)],
                quality=max(0, min(255, int(entry.get('quality', self.config.get('path_quality', 255) or 255) or 0))),
                obsolescence=int(entry.get('obsolescence', self.config.get('obsolescence', 6) or 6)),
                enabled=bool(entry.get('enabled', True)),
                auto_connect=bool(entry.get('auto_connect', self.config.get('auto_connect_neighbors', True))),
                connect_mode=str(entry.get('connect_mode', 'ax25') or 'ax25').lower(),
                axip_ip=str(entry.get('axip_ip', '') or '').strip(),
                axip_port=int(entry.get('axip_port', 0) or 0),
            ))
        return out

    def get_neighbor_link(self, call: str, port_id: int | None = None) -> dict | None:
        call = norm_call(call)
        for entry in self._neighbor_links():
            if entry.get('call') != call:
                continue
            entry_port = int(entry.get('port_id', -1) or -1)
            if port_id is not None and entry_port >= 0:
                try:
                    if entry_port != int(port_id):
                        continue
                except Exception:
                    continue
            return entry
        return None

    def is_neighbor_link_call(self, call: str, port_id: int | None = None) -> bool:
        entry = self.get_neighbor_link(call, port_id=port_id)
        return bool(entry and entry.get('enabled', True))

    def is_neighbor_incoming_link(self, remote_call: str, local_call: str, port_id: int | None = None) -> bool:
        """Incoming links are service links only when addressed to the configured node call."""
        if not self._enabled():
            return False
        node_call = self._configured_node_call()
        if not node_call or norm_call(local_call) != node_call:
            return False
        return self.is_neighbor_link_call(remote_call, port_id=port_id)

    def sync_neighbor_links(self):
        if not self._enabled():
            return
        self._neighbor_retry = getattr(self, '_neighbor_retry', {})
        now = time.time()
        for entry in self._neighbor_links():
            call = entry['call']
            port_id = int(entry.get('port_id', -1) or -1)
            if not entry.get('enabled', True):
                continue
            self.routing_table.add_neighbor(NeighborInfo(
                call=call,
                port_id=port_id,
                quality=int(entry.get('quality', 255) or 255),
                protocol='netrom',
                last_seen=now,
            ))
            self.routing_table.add_node(NodeInfo(
                call=call,
                alias=str(entry.get('alias', '') or ''),
                protocol='netrom',
                port_id=port_id,
                quality=int(entry.get('quality', 255) or 255),
                info='local_link',
                source='local_link',
                last_seen=now,
            ))
            self.routing_table.add_route(Route(
                destination=call,
                next_hop=call,
                port_id=port_id,
                protocol='netrom',
                quality=int(entry.get('quality', 255) or 255),
                hop_count=1,
                alias=str(entry.get('alias', '') or ''),
                source='local_link',
                last_seen=now,
            ))
        # remove stale local links from table
        configured = {e['call'] for e in self._neighbor_links() if e.get('enabled', True)}
        try:
            for node in list(self.routing_table.get_nodes(protocol='netrom')):
                if getattr(node, 'source', '') == 'local_link' and norm_call(node.call) not in configured:
                    with self.routing_table._lock:
                        self.routing_table._nodes.pop((norm_call(node.call), 'netrom'), None)
            for route in list(self.routing_table.get_routes(protocol='netrom')):
                if getattr(route, 'source', '') == 'local_link' and norm_call(route.destination) not in configured:
                    with self.routing_table._lock:
                        self.routing_table._routes.pop(route.key, None)
        except Exception as error:
            logger.debug(f'NetRom: local-link table cleanup skipped: {error}')
        self.ensure_neighbor_links(force=False)

    def ensure_neighbor_links(self, force=False):
        if not self._enabled():
            return
        now = time.time()
        retry = getattr(self, '_neighbor_retry', {})
        # keep local links alive in routing table
        for entry in self._neighbor_links():
            if not entry.get('enabled', True):
                continue
            call = entry['call']
            port_id = int(entry.get('port_id', -1) or -1)
            self.routing_table.add_neighbor(NeighborInfo(
                call=call, port_id=port_id, quality=int(entry.get('quality', 255) or 255),
                protocol='netrom', last_seen=now,
            ))
            self.routing_table.add_node(NodeInfo(
                call=call, alias=str(entry.get('alias', '') or ''), protocol='netrom', port_id=port_id,
                quality=int(entry.get('quality', 255) or 255), info='local_link', source='local_link', last_seen=now,
            ))
            self.routing_table.add_route(Route(
                destination=call, next_hop=call, port_id=port_id, protocol='netrom',
                quality=int(entry.get('quality', 255) or 255), hop_count=1,
                alias=str(entry.get('alias', '') or ''), source='local_link', last_seen=now,
            ))
        for entry in self._neighbor_links():
            if not entry.get('enabled', True) or not entry.get('auto_connect', True):
                continue
            call = entry['call']
            key = f"{call}|{int(entry.get('port_id', -1))}|{entry.get('connect_mode', 'ax25')}"
            last = float(retry.get(key, 0) or 0)
            if not force and now - last < 30:
                continue
            if self._neighbor_link_is_active(entry):
                continue
            retry[key] = now
            self.connect_neighbor_link(entry)
        self._neighbor_retry = retry

    def _neighbor_link_is_active(self, entry: dict) -> bool:
        call = norm_call(entry.get('call', ''))
        port_id = int(entry.get('port_id', -1) or -1)
        mode = str(entry.get('connect_mode', 'ax25') or 'ax25').lower()
        active_conn = self._find_active_neighbor_connection(call, port_id)
        if mode == 'ax25':
            return active_conn is not None
        # netrom_l4: require active circuit to dest
        for circuit in list(self.circuits.get_circuits()):
            if norm_call(getattr(circuit, 'dest_node', '')) == call and getattr(circuit, 'state', '') not in ('closed',):
                return True
        return False

    def _resolve_axip_for_link(self, call: str, port_id: int, entry: dict):
        call = norm_call(call)
        axip_ip = str((entry or {}).get('axip_ip', '') or '').strip()
        try:
            axip_port = int((entry or {}).get('axip_port', 0) or 0)
        except Exception:
            axip_port = 0
        if axip_ip and axip_port:
            return (axip_ip, axip_port)
        handler = self._get_popt_handler()
        # Resolve from MH / UserDB when AXIP port is used
        try:
            port = handler.get_port_by_index(int(port_id)) if handler and int(port_id) >= 0 else None
        except Exception:
            port = None
        is_axip = bool(port and getattr(port, 'port_typ', '') == 'AXIP')
        if not is_axip and int(port_id) >= 0:
            return ('', 0)
        try:
            mh = handler.get_MH if handler else None
            if mh and hasattr(mh, 'get_AXIP_fm_DB_MH'):
                mh_ent = mh.get_AXIP_fm_DB_MH(call, port_id if int(port_id) >= 0 else 0)
                if mh_ent and mh_ent[0] and mh_ent[1]:
                    return (str(mh_ent[0]), int(mh_ent[1]))
        except Exception:
            pass
        try:
            from UserDB.UserDBmain import USER_DB
            db_ent = USER_DB.get_entry(call, add_new=False)
            if db_ent and getattr(db_ent, 'AXIP', None):
                ip, prt = db_ent.AXIP
                if ip and prt:
                    return (str(ip), int(prt))
        except Exception:
            pass
        return ('', 0)

    def connect_neighbor_link(self, entry: dict):
        if not self._enabled() or not entry:
            return None
        call = norm_call(entry.get('call', ''))
        if not call or self.owns_call(call):
            return None
        port_id = int(entry.get('port_id', -1) or -1)
        mode = str(entry.get('connect_mode', 'ax25') or 'ax25').lower()
        via = [norm_call(v) for v in list(entry.get('via', []) or []) if norm_call(v)]
        handler = self._get_popt_handler()
        connection_manager = getattr(handler, 'connection_manager', None)
        if connection_manager is None:
            return None
        own_call = str(self._configured_node_call() or '').upper().strip()
        if not own_call:
            logger.warning(f'NetRom: cannot connect neighbor {call} - routing.netrom.node_call not configured')
            return None
        axip_add = self._resolve_axip_for_link(call, port_id, entry)
        try:
            conn, _ = connection_manager.new_outgoing_connection(
                dest_call=call,
                own_call=own_call,
                via_calls=via,
                port_id=port_id,
                channel=0,          # service/hidden link channel
                is_service=True,
                netrom_neighbor_link=True,
                exclusive=bool(via) or port_id >= 0,
                axip_add=axip_add,
            )
        except Exception as error:
            logger.error(f'NetRom: neighbor AX25 connect {call} failed: {error}')
            conn = None
        if conn:
            self.attach_connection(conn)
            logger.info(f'NetRom: neighbor AX25 link {call} started (mode={mode}, hidden/service)')
        if mode == 'netrom_l4':
            try:
                circuit = self.circuits.start_circuit(
                    destination=call,
                    user_call=own_call,
                    initial_data=b'',
                    port_id=port_id,
                )
                if circuit:
                    logger.info(f'NetRom: neighbor L4 circuit {call} started')
                    return circuit
            except Exception as error:
                logger.error(f'NetRom: neighbor L4 connect {call} failed: {error}')
        return conn

    def _ensure_neighbor_connection(self, neighbour: str, port_id: int):
        """Auto-connect only explicitly configured neighbor links (TNN-style).
        Never auto-connect arbitrary NODES senders."""
        if not self._enabled():
            return None
        if not bool(self.config.get('auto_connect_neighbors', True)):
            return None
        # Global/manual disconnect should suppress immediate auto-reconnect.
        try:
            cm = getattr(self._get_popt_handler(), 'connection_manager', None)
            if cm and float(getattr(cm, 'suppress_autoconnect_until', 0) or 0) > time.time():
                return None
        except Exception:
            pass
        neighbour = norm_call(neighbour)
        if not neighbour or self.owns_call(neighbour):
            return None
        entry = self.get_neighbor_link(neighbour)
        if not entry:
            logger.debug(f'NetRom: no local neighbor-link config for {neighbour} (skip autoconnect)')
            return None
        if not entry.get('enabled', True):
            logger.debug(f'NetRom: neighbor {neighbour} disabled (skip autoconnect)')
            return None
        if not entry.get('auto_connect', True):
            logger.debug(f'NetRom: neighbor {neighbour} auto_connect disabled')
            return None
        if self._neighbor_link_is_active(entry):
            return self._find_active_neighbor_connection(neighbour, int(entry.get('port_id', port_id)))
        self._neighbor_retry = getattr(self, '_neighbor_retry', {})
        key = f"{neighbour}|{int(entry.get('port_id', port_id))}|{entry.get('connect_mode', 'ax25')}"
        now = time.time()
        last = float(self._neighbor_retry.get(key, 0) or 0)
        if now - last < 30:
            return None
        self._neighbor_retry[key] = now
        logger.info(f'NetRom: auto-connect configured neighbor {neighbour} port={entry.get("port_id", port_id)} mode={entry.get("connect_mode","ax25")}')
        return self.connect_neighbor_link(entry)

    def can_handle_ui(self, frame_conf: dict) -> bool:
        if not self._enabled():
            return False
        pid = str(frame_conf.get('pid_hex', '')).lower()
        if pid not in ('0xcf', hex(NETROM_PID)):
            return False
        payload = bytes(frame_conf.get('payload', b'') or b'')
        ok = bool(payload and payload[0] == 0xFF)
        if not ok:
            logger.debug(f'NetRom: UI PID CF ignored (not NODES signature) from={frame_conf.get("from_call_str")} to={frame_conf.get("to_call_str")} len={len(payload)} first={(payload[:1].hex() if payload else "")}')
        return ok

    def handle_ui(self, frame_conf: dict) -> bool:
        if not self._enabled():
            return False
        payload = bytes(frame_conf.get('payload', b'') or b'')
        sender = norm_call(frame_conf.get('from_call_str', ''))
        logger.debug(f'NetRom: NODES UI RX from={sender} to={frame_conf.get("to_call_str")} port={frame_conf.get("port_id")} len={len(payload)}')
        _nr_log('RX', 'UI', port=frame_conf.get('port_id'), fm=sender, to=frame_conf.get('to_call_str'), pid=frame_conf.get('pid_hex'), payload=payload)
        config = dict(frame_conf.get('netrom_cfg', {}) or {})
        if not config:
            try:
                config = decode_nodes_broadcast(frame_conf.get('payload', b''), frame_conf.get('from_call_str', ''))
            except Exception as error:
                logger.warning(f'NetRom: invalid NODES frame from={sender}: {error}')
                _nr_log('RX', 'UI_DECODE_ERR', fm=sender, err=error, payload=payload)
                return False
            frame_conf = dict(frame_conf)
            frame_conf['netrom_cfg'] = config
        logger.info(f'NetRom: NODES from {sender} alias={config.get("node_id","")} entries={len((config.get("node_nb_list") or {}))} port={frame_conf.get("port_id")}')
        _nr_log('RX', 'NODES', fm=sender, alias=config.get('node_id',''), entries=len((config.get('node_nb_list') or {})), port=frame_conf.get('port_id'))
        self.routing_table.update(frame_conf)
        self._update_nodes(config, int(frame_conf.get('port_id', -1)))
        # Debug: show current configured links / active state
        try:
            links = [f"{e.get('call')}@{e.get('port_id')}" for e in self._neighbor_links() if e.get('enabled', True)]
            logger.debug(f'NetRom: configured neighbor links={links}')
        except Exception:
            pass
        return True

    def _update_nodes(self, config: dict, port_id: int):
        sender = norm_call(config.get('node_call'))
        if not sender or sender in self._own_calls(port_id) or self.owns_call(sender):
            return
        alias = str(config.get('node_id', '') or '')
        entries = dict(config.get('node_nb_list', {}) or {})
        min_quality = int(self.config.get('min_quality', 1) or 0)
        path_quality = int(self.config.get('path_quality', 255) or 255)
        neighbor = self.routing_table.get_neighbor(sender, port_id, 'netrom')
        if neighbor:
            path_quality = neighbor.quality
        self_entry = entries.get(sender) or entries.get(alias)
        if self_entry and norm_call(self_entry.get('best_neighbor_call')) == sender:
            path_quality = max(1, int(self_entry.get('qual', path_quality) or path_quality))
        self.routing_table.add_neighbor(NeighborInfo(
            call=sender,
            port_id=port_id,
            quality=path_quality,
            protocol='netrom',
            last_seen=time.time(),
        ))
        # Only auto-connect explicitly configured neighbor links (TNN-style link list).
        # Do NOT auto-connect arbitrary NODES senders.
        self._ensure_neighbor_connection(sender, port_id)
        self.routing_table.add_node(NodeInfo(
            call=sender,
            alias=alias,
            protocol='netrom',
            port_id=port_id,
            quality=path_quality,
            info=alias,
            source='nodes',
            last_seen=time.time(),
        ))
        self.routing_table.add_route(Route(
            destination=sender,
            next_hop=sender,
            port_id=port_id,
            protocol='netrom',
            quality=path_quality,
            hop_count=1,
            alias=alias,
            source='nodes',
            last_seen=time.time(),
        ))
        for destination, entry in entries.items():
            destination = norm_call(destination)
            if not destination or destination in self._own_calls(port_id) or self.owns_call(destination):
                continue
            advertised = int(entry.get('qual', 0) or 0)
            quality = (advertised * path_quality + 128) // 256
            best_neighbor = norm_call(entry.get('best_neighbor_call'))
            if best_neighbor in self._own_calls(port_id):
                quality = 0
            if quality < min_quality:
                continue
            self.routing_table.add_node(NodeInfo(
                call=destination,
                alias=str(entry.get('dest_id', '') or ''),
                protocol='netrom',
                port_id=port_id,
                quality=quality,
                info=str(entry.get('dest_id', '') or ''),
                source=sender,
                last_seen=time.time(),
            ))
            self.routing_table.add_route(Route(
                destination=destination,
                next_hop=sender,
                port_id=port_id,
                protocol='netrom',
                quality=quality,
                hop_count=2,
                alias=str(entry.get('dest_id', '') or ''),
                source=sender,
                last_seen=time.time(),
            ))

    def _inp_neighbor_quality(self, neighbor: str, port_id: int) -> int:
        for protocol in ('netrom', 'inp'):
            entry = self.routing_table.get_neighbor(neighbor, port_id, protocol)
            if entry:
                return max(1, int(entry.quality))
        return 255

    def _send_inp_l3rtt(self, connection, inp_capable: bool):
        sender = norm_call(getattr(connection, 'to_call_str', '') or '')
        own = norm_call(getattr(connection, 'my_call_str', '') or self.own_call(getattr(connection, 'port_id', -1)))
        if not sender or not own:
            return False
        state = self._inp_state.setdefault(sender, {})
        tnow = int(time.time() * 1000) & 0xFFFFFFFF
        state['rtt_start'] = tnow
        info = f"L3RTT: {tnow} 0 0 0 {self.config.get('alias', '')[:6] or 'POPT'} LEVEL3_V2.1 POPT"
        if inp_capable:
            info += " $N"
        info = info.encode('latin-1', 'ignore')
        pkt = encode_info(own, 'L3RTT', int(self.config.get('ttl', 7) or 7), 0, 0, 0, 0, info)
        try:
            connection.send_protocol_data(pkt)
            _nr_log('TX', 'INP_L3RTT', to=sender, inp_capable=inp_capable, payload=pkt)
            state['inp_capable'] = bool(inp_capable)
            state['last_sent'] = time.time()
            return True
        except Exception as error:
            logger.error(f'NetRom: INP L3RTT send failed to {sender}: {error}')
            return False

    def _send_inp_rif(self, connection):
        sender = norm_call(getattr(connection, 'to_call_str', '') or '')
        own = norm_call(getattr(connection, 'my_call_str', '') or self.own_call(getattr(connection, 'port_id', -1)))
        if not sender or not own:
            return False
        alias = str(self.config.get('alias', '') or own[:6] or 'POPT')
        rifs = []
        # Advertise our own node (TNN expects RIF records: call, hop_count, transport_time).
        rifs.append(dict(call=own, hop_count=1, transport_time=0, alias=alias))
        for node in self.routing_table.get_nodes('netrom'):
            if self.owns_call(node.call):
                continue
            route = self.routing_table.best_route(node.call, protocol='netrom')
            if not route:
                continue
            hops = max(1, min(6, int(getattr(route, 'hop_count', 1) or 1)))
            qual = max(1, min(255, int(getattr(route, 'quality', 1) or 1)))
            rifs.append(dict(
                call=node.call,
                hop_count=hops,
                transport_time=max(0, 255 - qual),
                alias=str(getattr(node, 'alias', '') or ''),
            ))
            if len(rifs) >= 10:
                break
        pkt = encode_RIF(rifs)
        try:
            connection.send_protocol_data(pkt)
            _nr_log('TX', 'INP_RIF', to=sender, entries=len(rifs), payload=pkt)
            return True
        except Exception as error:
            logger.error(f'NetRom: INP RIF send failed to {sender}: {error}')
            return False

    def _update_inp_rif(self, connection, rifs: list, port_id: int) -> bool:
        sender = norm_call(getattr(connection, 'to_call_str', '') or '')
        if not sender:
            return False
        quality = self._inp_neighbor_quality(sender, port_id)
        self.routing_table.add_neighbor(NeighborInfo(
            call=sender,
            port_id=port_id,
            quality=quality,
            protocol='inp',
            last_seen=time.time(),
        ))
        count = 0
        for item in list(rifs or []):
            rip = dict(item.get('rif_data', {}) or {})
            destination = norm_call(rip.get('call'))
            if not destination or destination in self._own_calls(port_id) or self.owns_call(destination):
                continue
            hop_count = max(1, int(rip.get('hop_count', 1) or 1))
            route_quality = quality if hop_count == 1 else max(1, quality // hop_count)
            alias = norm_call(rip.get('alias', ''))
            address = str(rip.get('ip', '') or '')
            self.routing_table.add_node(NodeInfo(
                call=destination,
                alias=alias,
                protocol='inp',
                port_id=port_id,
                quality=route_quality,
                info=address or alias,
                address=address,
                source=sender,
                last_seen=time.time(),
            ))
            self.routing_table.add_route(Route(
                destination=destination,
                next_hop=sender,
                port_id=port_id,
                protocol='inp',
                quality=route_quality,
                hop_count=hop_count,
                alias=alias,
                source=sender,
                rtt=int(rip.get('transport_time', 0) or 0) * 10,
                last_seen=time.time(),
            ))
            count += 1
        logger.info(f'NetRom: INP RIF from {sender} entries={count}')
        _nr_log('RX', 'INP_RIF', fm=sender, port=port_id, entries=count)
        return True

    def _update_inp_l3rtt(self, connection, packet: dict, raw: bytes, port_id: int) -> bool:
        sender = norm_call(getattr(connection, 'to_call_str', '') or '')
        if not sender:
            return False
        source = norm_call(packet.get('call_from', ''))
        quality = self._inp_neighbor_quality(sender, port_id)
        self.routing_table.add_neighbor(NeighborInfo(
            call=sender,
            port_id=port_id,
            quality=quality,
            protocol='inp',
            last_seen=time.time(),
        ))
        inp_capable = bool(packet.get('inp_capable')) or 'N' in list(packet.get('flags', []) or [])
        state = self._inp_state.setdefault(sender, {})
        prev_capable = bool(state.get('inp_capable', False))
        state['inp_capable'] = inp_capable or prev_capable
        logger.info(f'NetRom: INP L3RTT from {sender} inp_capable={inp_capable}')
        _nr_log('RX', 'INP_L3RTT', fm=sender, port=port_id, inp_capable=inp_capable, payload=raw)

        if source in self._own_calls(port_id):
            # our own reflected frame: no further action
            return True

        # Reflect frame back to sender (TNN-style RTT measurement)
        try:
            connection.send_protocol_data(bytes(raw))
            _nr_log('TX', 'INP_L3RTT_REFLECT', to=sender, payload=raw)
        except Exception as error:
            logger.error(f'NetRom: INP L3RTT reflect failed for {sender}: {error}')

        # If peer advertises INP ($N), respond once with our own INP L3RTT + RIF so TNN can promote link to I.
        if inp_capable and not prev_capable:
            self._send_inp_l3rtt(connection, inp_capable=True)
            self._send_inp_rif(connection)
        return True

    def handle_i(self, connection, frame_conf: dict) -> bool:
        if not self._enabled():
            return False
        pid = str(frame_conf.get('pid_hex', '')).lower()
        if pid not in ('0xcf', hex(NETROM_PID)):
            return False
        payload = bytes(frame_conf.get('payload', b'') or b'')
        raw_port = getattr(connection, 'port_id', frame_conf.get('port_id', -1))
        try:
            port_id = int(raw_port)
        except (TypeError, ValueError):
            port_id = -1
        _nr_log('RX', 'I', uid=getattr(connection,'uid',''), fm=getattr(connection,'to_call_str',''), to=getattr(connection,'my_call_str',''), port=port_id, pid=frame_conf.get('pid_hex'), payload=payload)
        is_rif_frame = (
            len(payload) >= 12
            and payload[0] == 0xFF
            and decode_ax25call(payload[1:8])[0] != 'INVALID'
        )
        if payload[:1] == b'\xff' and not is_rif_frame:
            conf = dict(frame_conf)
            conf['port_id'] = port_id
            conf['from_call_str'] = str(getattr(connection, 'to_call_str', conf.get('from_call_str', '')) or '')
            conf['to_call_str'] = str(getattr(connection, 'my_call_str', conf.get('to_call_str', '')) or '')
            try:
                return bool(self.handle_ui(conf))
            except Exception as error:
                _nr_log('RX', 'I_NODES_ERR', err=error, payload=payload)
                return True
        try:
            packet = decode_l3(payload, str(getattr(connection, 'to_call_str', '') or ''), defragment=False)
        except Exception as error:
            _nr_log('RX', 'L3_DECODE_ERR', err=error, port=port_id, payload=payload)
            return True
        if packet.get('is_rif'):
            return self._update_inp_rif(connection, packet.get('rif_data', []), port_id)
        if norm_call(packet.get('call_to', '')).startswith('L3RTT'):
            return self._update_inp_l3rtt(connection, packet, payload, port_id)
        return self.handle_conn_data(connection, payload)


    def handle_conn_data(self, connection, payload: bytes) -> bool:
        self.attach_connection(connection)
        return self.circuits.handle_conn_data(connection, payload)

    def send_user_data(self, circuit, data: bytes) -> bool:
        return self.circuits.send_user_data(circuit, data)

    def start_circuit(self, destination: str, user_call: str = '', initial_data: bytes = b'', port_id=-1):
        return self.circuits.start_circuit(destination, user_call, initial_data, port_id=port_id)

    def _nodes_interval(self) -> float:
        cfg = self.config
        # Prefer explicit nodes_interval; fall back to legacy broadcast_interval.
        val = cfg.get('nodes_interval', None)
        if val is None:
            val = cfg.get('broadcast_interval', 3600)
        try:
            return max(1.0, float(val or 3600))
        except Exception:
            return 3600.0

    def _local_station_entries(self) -> list[dict]:
        """Optional local station announcements (TNN-style local/hidden links).
        Config:
          advertise_local_stations: bool  # share local PoPT station calls as local links
          local_station_hidden: [calls]   # secret/local-hidden (not shared)
          local_stations: [{call, alias, quality, hidden}]  # explicit overrides
        Hidden entries are kept local (not broadcast to neighbors).
        """
        cfg = self.config
        out = []
        hidden_raw = cfg.get('local_station_hidden', cfg.get('local_stations_hidden', []) or [])
        if isinstance(hidden_raw, str):
            hidden_raw = hidden_raw.split(',')
        elif isinstance(hidden_raw, bool):
            hidden_raw = []
        hidden = {norm_call(str(x).strip()) for x in (hidden_raw or []) if str(x).strip()}

        # Explicit configured local stations
        items = cfg.get('local_stations', []) or []
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                call = norm_call(item.get('call', ''))
                if not call:
                    continue
                out.append(dict(
                    call=call,
                    alias=str(item.get('alias', '') or '').upper()[:6],
                    quality=max(1, min(255, int(item.get('quality', 255) or 255))),
                    hidden=bool(item.get('hidden', False)) or call in hidden,
                ))

        # Auto-include local PoPT station calls (same config) if enabled
        if bool(cfg.get('advertise_local_stations', False)):
            try:
                for call in (POPT_CFG.get_all_stationCalls() or []):
                    c = norm_call(call)
                    if not c or c == self._configured_node_call():
                        continue
                    scfg = POPT_CFG.get_stat_CFG_fm_call(c) or {}
                    out.append(dict(
                        call=c,
                        alias=str(scfg.get('stat_parm_alias', '') or '').upper()[:6],
                        quality=max(1, min(255, int(cfg.get('default_quality', 255) or 255))),
                        hidden=(c in hidden),
                    ))
            except Exception:
                pass

        # Secret local links are local-only entries (never shared). They are still announced
        # internally by adding them as local nodes/routes in future use; for now keep them out
        # of broadcast and available in config model.
        for c in hidden:
            if not c or c == self._configured_node_call():
                continue
            if any(norm_call(x.get('call')) == c for x in out):
                continue
            scfg = {}
            try:
                scfg = POPT_CFG.get_stat_CFG_fm_call(c) or {}
            except Exception:
                scfg = {}
            out.append(dict(
                call=c,
                alias=str(scfg.get('stat_parm_alias', '') or '').upper()[:6],
                quality=max(1, min(255, int(cfg.get('default_quality', 255) or 255))),
                hidden=True,
            ))

        # Dedup (prefer explicit hidden flag if any entry marks hidden)
        dedup = {}
        for item in out:
            c = norm_call(item.get('call'))
            if not c:
                continue
            prev = dedup.get(c)
            if not prev:
                dedup[c] = item
                continue
            merged = dict(prev)
            merged['hidden'] = bool(prev.get('hidden')) or bool(item.get('hidden'))
            if not merged.get('alias') and item.get('alias'):
                merged['alias'] = item.get('alias')
            dedup[c] = merged
        return list(dedup.values())

    def _port_cfg_map(self) -> dict:
        ports = self.config.get('ports', {}) or {}
        return ports if isinstance(ports, dict) else {}

    def _port_nodes_interval(self, port_id: int) -> float:
        entry = self._port_cfg_map().get(str(port_id), self._port_cfg_map().get(port_id, {}))
        if isinstance(entry, dict) and entry.get('nodes_interval') is not None:
            try:
                return max(1.0, float(entry.get('nodes_interval') or self._nodes_interval()))
            except Exception:
                pass
        return self._nodes_interval()

    def _nodes_broadcast_ports(self) -> list[int] | None:
        configured_ports = self.config.get('broadcast_ports', None)
        if isinstance(configured_ports, (list, tuple, set)) and configured_ports:
            result = []
            for item in configured_ports:
                try:
                    result.append(int(item))
                except (TypeError, ValueError):
                    continue
            if result:
                return result
        configured_port = int(self.config.get('port_id', -1) or -1)
        if configured_port >= 0:
            return [configured_port]
        port_cfg = self._port_cfg_map()
        if not port_cfg:
            return None
        enabled = []
        for key, entry in port_cfg.items():
            try:
                port_id = int(key)
            except (TypeError, ValueError):
                continue
            if isinstance(entry, dict) and not entry.get('enabled', True):
                continue
            enabled.append(port_id)
        return enabled

    def tick(self, timestamp=None):
        if not self.enabled:
            return
        timestamp = float(timestamp or time.time())
        fragment_buffer.expire(timestamp)
        self.circuits.tick(timestamp)
        self.ensure_neighbor_links(force=False)
        handler = self._get_popt_handler()
        if not handler:
            return
        try:
            ports = dict(handler.get_all_ports() or {})
        except Exception:
            ports = {}
        selected = self._nodes_broadcast_ports()
        broadcast_ids = []
        for port_id, port in list(ports.items()):
            if port is None:
                continue
            try:
                port_id = int(port_id)
            except (TypeError, ValueError):
                continue
            if selected is not None and port_id not in selected:
                continue
            next_at = self._next_broadcast_ports.get(port_id)
            if next_at is None:
                next_at = timestamp + min(30.0, max(1.0, self._port_nodes_interval(port_id)))
                self._next_broadcast_ports[port_id] = next_at
            if timestamp >= float(next_at):
                self._next_broadcast_ports[port_id] = timestamp + self._port_nodes_interval(port_id)
                broadcast_ids.append(port_id)
        if not broadcast_ids:
            return
        if self._next_broadcast_ports:
            try:
                self._next_broadcast = min(float(v) for v in self._next_broadcast_ports.values())
            except Exception:
                self._next_broadcast = timestamp + self._nodes_interval()
        else:
            self._next_broadcast = timestamp + self._nodes_interval()
        self.routing_table.decay_obsolescence()
        try:
            self._broadcast_nodes(timestamp, ports=broadcast_ids)
        except Exception as error:
            logger.error(f'NetRom: NODES broadcast failed: {error}')

    def _broadcast_nodes(self, timestamp: float, ports=None):
        handler = self._get_popt_handler()
        if not handler:
            return
        all_ports = dict(handler.get_all_ports() or {})
        if ports is None:
            selected = self._nodes_broadcast_ports()
            broadcast_ids = []
            for pid in all_ports:
                try:
                    port_id = int(pid)
                except (TypeError, ValueError):
                    continue
                if selected is None or port_id in selected:
                    broadcast_ids.append(port_id)
        elif isinstance(ports, (list, tuple, set)):
            broadcast_ids = []
            for pid in ports:
                try:
                    broadcast_ids.append(int(pid))
                except (TypeError, ValueError):
                    continue
        else:
            try:
                broadcast_ids = [int(ports)]
            except (TypeError, ValueError):
                broadcast_ids = []
        alias = str(self.config.get('alias', '') or self.own_call() or 'NODES')
        for port_id in broadcast_ids:
            port = all_ports.get(port_id)
            if port is None:
                continue
            own_call = self.own_call(port_id)
            if not own_call:
                continue
            entries = [dict(dest_call=own_call, dest_alias=alias, best_neighbor_call=own_call, quality=255)]
            seen = {own_call}
            # Optional local station calls from PoPT station config / explicit list.
            for local in self._local_station_entries():
                if local.get('hidden'):
                    continue
                c = norm_call(local.get('call'))
                if not c or c in seen:
                    continue
                seen.add(c)
                entries.append(dict(
                    dest_call=c,
                    dest_alias=local.get('alias', ''),
                    best_neighbor_call=own_call,
                    quality=local.get('quality', 255),
                ))
            # Configured neighbors should be visible as direct destinations.
            for nb in self._neighbor_entries():
                c = norm_call(nb.get('call'))
                if not c or c in seen:
                    continue
                nb_port = int(nb.get('port_id', -1))
                # If neighbor is tied to a different port, don't advertise it on this port.
                if nb_port >= 0 and nb_port != port_id:
                    continue
                seen.add(c)
                entries.append(dict(
                    dest_call=c,
                    dest_alias=str(nb.get('alias', '') or '').upper()[:6],
                    best_neighbor_call=c,
                    quality=max(1, min(255, int(nb.get('quality', self.config.get('default_quality', 255)) or 255))),
                ))
            for node in self.routing_table.get_nodes('netrom'):
                if self.owns_call(node.call):
                    continue
                route = self.routing_table.best_route(node.call, protocol='netrom')
                if not route:
                    continue
                c = norm_call(node.call)
                if not c or c in seen:
                    continue
                seen.add(c)
                entries.append(dict(
                    dest_call=c,
                    dest_alias=node.alias,
                    best_neighbor_call=route.next_hop,
                    quality=max(1, min(255, int(route.quality or 1))),
                ))
            for index in range(0, len(entries), MAX_NODES_PER_FRAME):
                chunk = entries[index:index + MAX_NODES_PER_FRAME]
                payload = encode_nodes_broadcast(alias, chunk)
                port.send_UI_frame(own_call, 'NODES', payload, pid=NETROM_PID)
                _nr_log('TX', 'UI_NODES', port=port_id, fm=own_call, to='NODES', entries=len(chunk), payload=payload)
        logger.debug(f'NetRom: NODES broadcast at {timestamp} ports={broadcast_ids}')
