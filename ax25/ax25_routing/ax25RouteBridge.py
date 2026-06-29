from __future__ import annotations
import threading
from cfg.logger_config import logger


PROTOCOL_NAMES = {
    'netrom': 0xCF,
    'inp': 0xCF,
    'flexnet': 0xCE,
    'rose': 0x01,
}


def translate_netrom_to_inp(route: dict) -> dict:
    translated = dict(route)
    translated['protocol'] = 'INP'
    if 'quality' in translated:
        translated['trip_time'] = max(1, 100 - translated['quality'])
    if 'obsolescence' in translated:
        translated['hop_count'] = translated['obsolescence']
    return translated


def translate_inp_to_netrom(route: dict) -> dict:
    translated = dict(route)
    translated['protocol'] = 'NET/ROM'
    if 'trip_time' in translated:
        translated['quality'] = max(1, 100 - translated['trip_time'])
    return translated


def translate_flexnet_to_netrom(route: dict) -> dict:
    translated = dict(route)
    translated['protocol'] = 'NET/ROM'
    if 'quality' not in translated:
        translated['quality'] = 100
    return translated


def translate_netrom_to_flexnet(route: dict) -> dict:
    translated = dict(route)
    translated['protocol'] = 'FLEXNET'
    if 'quality' in translated:
        translated['flexnet_quality'] = min(255, translated['quality'] * 2)
    return translated


def translate_rose_to_netrom(route: dict) -> dict:
    translated = dict(route)
    translated['protocol'] = 'NET/ROM'
    translated['quality'] = translated.get('quality', 50)
    if 'lci' in translated:
        translated['via_lci'] = translated['lci']
    return translated


def translate_netrom_to_rose(route: dict) -> dict:
    translated = dict(route)
    translated['protocol'] = 'ROSE'
    if 'quality' in translated:
        translated['rose_cost'] = max(1, 255 - translated['quality'])
    return translated


ROUTE_TRANSLATORS = {
    ('NET/ROM', 'INP'): translate_netrom_to_inp,
    ('INP', 'NET/ROM'): translate_inp_to_netrom,
    ('FLEXNET', 'NET/ROM'): translate_flexnet_to_netrom,
    ('NET/ROM', 'FLEXNET'): translate_netrom_to_flexnet,
    ('ROSE', 'NET/ROM'): translate_rose_to_netrom,
    ('NET/ROM', 'ROSE'): translate_netrom_to_rose,
    ('INP', 'FLEXNET'): translate_inp_to_netrom,
    ('FLEXNET', 'INP'): translate_flexnet_to_netrom,
    ('INP', 'ROSE'): translate_inp_to_netrom,
    ('ROSE', 'INP'): translate_rose_to_netrom,
    ('FLEXNET', 'ROSE'): translate_flexnet_to_netrom,
    ('ROSE', 'FLEXNET'): translate_rose_to_netrom,
}


class BridgeRule:
    def __init__(self, from_proto: str, to_proto: str, enabled: bool = True,
                 prefix_filter: str = None, metric_offset: int = 0,
                 destinations: list = None, exclude_destinations: list = None):
        self.from_proto = from_proto.lower()
        self.to_proto = to_proto.lower()
        self.enabled = enabled
        self.prefix_filter = prefix_filter
        self.metric_offset = metric_offset
        self.destinations = [d.upper() for d in (destinations or [])]
        self.exclude_destinations = [d.upper() for d in (exclude_destinations or [])]
        self._lock = threading.Lock()

    def matches(self, from_proto: str, dest: str = None) -> bool:
        if not self.enabled:
            return False
        if self.from_proto.lower() != from_proto.lower():
            return False
        if self.prefix_filter and dest:
            if not dest.upper().startswith(self.prefix_filter.upper()):
                return False
        if self.destinations and dest:
            if not any(dest.upper().startswith(d) for d in self.destinations):
                return False
        if self.exclude_destinations and dest:
            if any(dest.upper().startswith(d) for d in self.exclude_destinations):
                return False
        return True

    def translate(self, route: dict) -> dict:
        key = (self.from_proto.upper(), self.to_proto.upper())
        translator = ROUTE_TRANSLATORS.get(key)
        if translator:
            result = translator(route)
        else:
            result = dict(route)
            result['protocol'] = self.to_proto.upper()
        if self.metric_offset:
            result['metric'] = result.get('metric', 0) + self.metric_offset
        result['bridged_from'] = self.from_proto.upper()
        result['bridged'] = True
        return result

    def to_dict(self) -> dict:
        return {
            'from_proto': self.from_proto,
            'to_proto': self.to_proto,
            'enabled': self.enabled,
            'prefix_filter': self.prefix_filter,
            'metric_offset': self.metric_offset,
            'destinations': list(self.destinations),
            'exclude_destinations': list(self.exclude_destinations),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "BridgeRule":
        return cls(
            from_proto=d.get('from_proto', ''),
            to_proto=d.get('to_proto', ''),
            enabled=d.get('enabled', True),
            prefix_filter=d.get('prefix_filter'),
            metric_offset=d.get('metric_offset', 0),
            destinations=d.get('destinations'),
            exclude_destinations=d.get('exclude_destinations'),
        )


class RouteBridge:
    def __init__(self):
        self._rules = []
        self._lock = threading.Lock()

    def add_rule(self, rule: BridgeRule):
        with self._lock:
            self._rules.append(rule)

    def remove_rule(self, from_proto: str, to_proto: str):
        with self._lock:
            self._rules = [r for r in self._rules
                           if not (r.from_proto == from_proto.lower()
                                   and r.to_proto == to_proto.lower())]

    def get_rules(self) -> list:
        with self._lock:
            return [r.to_dict() for r in self._rules]

    def set_rule_enabled(self, from_proto: str, to_proto: str, enabled: bool):
        with self._lock:
            for r in self._rules:
                if r.from_proto == from_proto.lower() and r.to_proto == to_proto.lower():
                    r.enabled = enabled

    def process_incoming(self, frame: dict, port: int, engine) -> bool:
        pid = int(frame.get('pid_hex', '0x00'), 16)
        proto_name = None
        for name, pid_val in PROTOCOL_NAMES.items():
            if pid_val == pid:
                proto_name = name
                break
        if not proto_name:
            return False

        netrom_cfg = frame.get('netrom_cfg', {})
        flexnet_cfg = frame.get('flexnet_cfg', {})
        rose_cfg = frame.get('rose_cfg', {})
        dest = netrom_cfg.get('call_to', '')
        if not dest:
            dest = flexnet_cfg.get('dest_call', '')
        if not dest:
            dest = rose_cfg.get('called_addr', '')
        if not dest:
            dest = frame.get('to_call_str', '')

        bridged = False
        with self._lock:
            active_rules = [r for r in self._rules if r.matches(proto_name, dest)]

        for rule in active_rules:
            quality = netrom_cfg.get('qual', 0)
            if not quality:
                quality = flexnet_cfg.get('quality', 0)
            if not quality:
                quality = rose_cfg.get('cost', 50)
            route = {
                'protocol': proto_name.upper(),
                'dest': dest,
                'source': frame.get('from_call_str', ''),
                'port': port,
                'quality': quality,
                'lci': rose_cfg.get('lci', 0),
            }
            translated = rule.translate(route)
            logger.debug(f"[RouteBridge] Bridged {rule.from_proto} -> {rule.to_proto}: {dest}")
            _notify_bridge_listeners(engine, rule, translated)
            bridged = True

        return bridged

    def load_from_config(self, routing_config):
        rules_data = routing_config.get('bridges', [])
        with self._lock:
            self._rules = [BridgeRule.from_dict(r) for r in rules_data]
        logger.info(f"[RouteBridge] Loaded {len(self._rules)} bridge rules")

    def get_status(self) -> dict:
        return {
            'rules': self.get_rules(),
            'active_count': sum(1 for r in self._rules if r.enabled),
        }


def _notify_bridge_listeners(engine, rule, route):
    target_proto = engine.get_protocol_by_name(rule.to_proto)
    if target_proto and hasattr(target_proto, 'on_bridged_route'):
        try:
            target_proto.on_bridged_route(route)
        except Exception:
            logger.exception("[RouteBridge] Listener error")
