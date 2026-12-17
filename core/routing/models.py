from dataclasses import dataclass, field
import time
from typing import Any


def norm_call(value: Any) -> str:
    return str(value or '').strip().upper()


def now_ts() -> float:
    return time.time()


def to_ts(value: Any) -> float:
    if value is None:
        return now_ts()
    if hasattr(value, 'timestamp'):
        try:
            return float(value.timestamp())
        except Exception:
            pass
    try:
        return float(value)
    except Exception:
        return now_ts()


@dataclass
class Route:
    destination: str
    next_hop: str
    port_id: int = -1
    protocol: str = 'netrom'
    quality: int = 0
    hop_count: int = 1
    alias: str = ''
    via: list[str] = field(default_factory=list)
    source: str = ''
    metric: int = 0
    rtt: int = 0
    obsolescence: int = 0
    locked: bool = False
    last_seen: float = field(default_factory=now_ts)

    def __post_init__(self):
        self.destination = norm_call(self.destination)
        self.next_hop = norm_call(self.next_hop)
        self.protocol = str(self.protocol or 'netrom').lower()
        self.alias = norm_call(self.alias)
        self.quality = max(0, min(255, int(self.quality)))
        self.hop_count = max(1, int(self.hop_count))
        self.port_id = int(self.port_id)
        self.metric = max(0, int(self.metric))
        self.rtt = max(0, int(self.rtt))
        self.obsolescence = max(0, int(self.obsolescence))
        self.last_seen = to_ts(self.last_seen)

    @property
    def key(self) -> tuple[str, str, int, str]:
        return (self.destination, self.next_hop, self.port_id, self.protocol)

    def touch(self, timestamp: float | None = None):
        self.last_seen = float(timestamp or now_ts())

    def to_dict(self) -> dict:
        return dict(
            destination=self.destination,
            next_hop=self.next_hop,
            port_id=self.port_id,
            protocol=self.protocol,
            quality=self.quality,
            hop_count=self.hop_count,
            alias=self.alias,
            via=list(self.via),
            source=self.source,
            metric=self.metric,
            rtt=self.rtt,
            obsolescence=self.obsolescence,
            locked=self.locked,
            last_seen=self.last_seen,
        )

    @classmethod
    def from_dict(cls, data: dict) -> 'Route':
        return cls(**{key: value for key, value in dict(data or {}).items() if key in cls.__dataclass_fields__})


@dataclass
class NodeInfo:
    call: str
    alias: str = ''
    protocol: str = 'netrom'
    port_id: int = -1
    quality: int = 0
    info: str = ''
    address: str = ''
    source: str = ''
    last_seen: float = field(default_factory=now_ts)
    info_history: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.call = norm_call(self.call)
        self.alias = norm_call(self.alias)
        self.protocol = str(self.protocol or 'netrom').lower()
        self.port_id = int(self.port_id)
        self.quality = max(0, min(255, int(self.quality)))
        self.last_seen = to_ts(self.last_seen)

    @property
    def key(self) -> tuple[str, str]:
        return (self.call, self.protocol)

    def merge(self, other: 'NodeInfo', max_history: int = 8):
        if other.alias:
            self.alias = other.alias
        if other.info:
            self.info = other.info
            if other.info not in self.info_history:
                self.info_history.insert(0, other.info)
                del self.info_history[max(0, max_history):]
        if other.address:
            self.address = other.address
        if other.source:
            self.source = other.source
        self.quality = max(self.quality, other.quality)
        self.last_seen = max(self.last_seen, other.last_seen)

    def to_dict(self) -> dict:
        return dict(
            call=self.call,
            alias=self.alias,
            protocol=self.protocol,
            port_id=self.port_id,
            quality=self.quality,
            info=self.info,
            address=self.address,
            source=self.source,
            last_seen=self.last_seen,
            info_history=list(self.info_history),
        )


@dataclass
class NeighborInfo:
    call: str
    port_id: int = -1
    quality: int = 0
    protocol: str = 'netrom'
    via: list[str] = field(default_factory=list)
    last_seen: float = field(default_factory=now_ts)

    def __post_init__(self):
        self.call = norm_call(self.call)
        self.port_id = int(self.port_id)
        self.quality = max(0, min(255, int(self.quality)))
        self.protocol = str(self.protocol or 'netrom').lower()
        self.last_seen = to_ts(self.last_seen)

    @property
    def key(self) -> tuple[str, int, str]:
        return (self.call, self.port_id, self.protocol)

    def to_dict(self) -> dict:
        return dict(
            call=self.call,
            port_id=self.port_id,
            quality=self.quality,
            protocol=self.protocol,
            via=list(self.via),
            last_seen=self.last_seen,
        )
