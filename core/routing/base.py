from abc import ABC, abstractmethod


class RoutingProtocol(ABC):
    name = 'base'

    def __init__(self, engine=None):
        self.engine = engine
        self.enabled = False

    @property
    def routing_table(self):
        return self.engine.routing_table if self.engine else None

    def start(self):
        self.enabled = True

    def stop(self):
        self.enabled = False

    def tick(self, timestamp=None):
        return None

    @abstractmethod
    def can_handle_ui(self, frame_conf: dict) -> bool:
        return False

    def handle_ui(self, frame_conf: dict) -> bool:
        return False

    def handle_i(self, connection, frame_conf: dict) -> bool:
        return False

    def on_connection_open(self, connection):
        return False

    def on_connection_close(self, connection):
        return False

    def find_route(self, destination: str):
        return None
