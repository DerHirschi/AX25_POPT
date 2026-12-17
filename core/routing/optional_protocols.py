from core.routing.base import RoutingProtocol
from core.routing.models import norm_call


class _SkeletonProtocol(RoutingProtocol):
    pid = None

    def can_handle_ui(self, frame_conf: dict) -> bool:
        return False

    def find_route(self, destination: str):
        table = self.routing_table
        if table is None:
            return None
        return table.best_route(norm_call(destination), protocol=self.name)


class InternodeRouter(_SkeletonProtocol):
    name = 'internode'
    pid = 0xCF


class FlexNetRouter(_SkeletonProtocol):
    name = 'flexnet'


class RoseRouter(_SkeletonProtocol):
    name = 'rose'
