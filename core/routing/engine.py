from threading import RLock

from cfg.logger_config import logger
from core.routing.table import RoutingTable


class RoutingEngine:
    def __init__(self, popt_handler=None):
        self.popt_handler = popt_handler
        self.routing_table = RoutingTable()
        self.protocols: dict[str, object] = {}
        self._lock = RLock()
        self._running = False

    def register_protocol(self, protocol):
        with self._lock:
            self.protocols[protocol.name] = protocol
            protocol.engine = self

    def get_protocol(self, name: str):
        with self._lock:
            return self.protocols.get(str(name or '').lower())

    @property
    def netrom(self):
        return self.get_protocol('netrom')

    def get_config(self) -> dict:
        try:
            from cfg.popt_config import POPT_CFG
            config = POPT_CFG.get_CFG_by_key('routing')
        except Exception as error:
            logger.debug(f'RoutingEngine: config not available ({error})')
            config = None
        return dict(config or {})

    def start(self):
        config = self.get_config()
        with self._lock:
            self._running = True
        for name, protocol in list(self.protocols.items()):
            protocol_cfg = dict(config.get(name, {}) or {})
            if config.get('enabled', True) and protocol_cfg.get('enabled', True):
                protocol.start()
                logger.info(f'RoutingEngine: protocol {name} started')
            else:
                protocol.stop()

    def stop(self):
        with self._lock:
            self._running = False
            protocols = list(self.protocols.values())
        for protocol in protocols:
            protocol.stop()

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def tick(self, timestamp=None):
        if not self.is_running:
            return
        config = self.get_config()
        for protocol in list(self.protocols.values()):
            if not getattr(protocol, 'enabled', False):
                continue
            try:
                protocol.tick(timestamp=timestamp)
            except Exception as error:
                logger.error(f'RoutingEngine: tick error in {protocol.name}: {error}', exc_info=True)
        max_age = int(config.get('max_age', 43200))
        if max_age > 0:
            self.routing_table.expire(max_age, timestamp=timestamp)

    def handle_ui_frame(self, frame_conf: dict) -> bool:
        for protocol in list(self.protocols.values()):
            if not getattr(protocol, 'enabled', False):
                continue
            try:
                if protocol.can_handle_ui(frame_conf) and protocol.handle_ui(frame_conf):
                    return True
            except Exception as error:
                logger.error(f'RoutingEngine: UI handling error in {protocol.name}: {error}')
        return False

    def handle_i_frame(self, connection, frame_conf: dict) -> bool:
        for protocol in list(self.protocols.values()):
            if not getattr(protocol, 'enabled', False):
                continue
            try:
                if protocol.handle_i(connection, frame_conf):
                    return True
            except Exception as error:
                logger.error(f'RoutingEngine: I-frame handling error in {protocol.name}: {error}')
        return False

    def on_connection_open(self, connection):
        for protocol in list(self.protocols.values()):
            if not getattr(protocol, 'enabled', False):
                continue
            try:
                if protocol.on_connection_open(connection):
                    return True
            except Exception as error:
                logger.error(f'RoutingEngine: connection open error in {protocol.name}: {error}')
        return False

    def on_connection_close(self, connection):
        for protocol in list(self.protocols.values()):
            try:
                protocol.on_connection_close(connection)
            except Exception as error:
                logger.error(f'RoutingEngine: connection close error in {protocol.name}: {error}')

    def find_route(self, destination: str, protocol: str | None = None):
        with self._lock:
            protocols = list(self.protocols.values())
        for item in protocols:
            if protocol and item.name != protocol:
                continue
            if not getattr(item, 'enabled', False):
                continue
            route = item.find_route(destination)
            if route:
                return route
        return self.routing_table.best_route(destination, protocol=protocol)

    def get_routing_table(self) -> RoutingTable:
        return self.routing_table
