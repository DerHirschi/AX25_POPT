from __future__ import annotations
from cfg.logger_config import logger


def get_default_routing_config() -> dict:
    return {
        'enabled': False,
        'bridges': [
            {'from_proto': 'netrom', 'to_proto': 'inp', 'enabled': False,
             'prefix_filter': None, 'metric_offset': 0},
            {'from_proto': 'inp', 'to_proto': 'netrom', 'enabled': False,
             'prefix_filter': None, 'metric_offset': 0},
            {'from_proto': 'rose', 'to_proto': 'netrom', 'enabled': False,
             'prefix_filter': None, 'metric_offset': 20},
            {'from_proto': 'flexnet', 'to_proto': 'netrom', 'enabled': False,
             'prefix_filter': None, 'metric_offset': 10},
        ],
        'filter': {
            'whitelist_enabled': False,
            'whitelist': [],
            'exclude_routes': [],
            'static_routes': [],
        },
        'autorouting': {
            'enabled': True,
            'per_node': {},
        },
        'linkcheck': {
            'enabled': False,
            'interval': 10,
            'stations': [],
        },
        'local_links': [],
        'mh_list': {
            'autolink': True,
            'max_entries': 50,
            'age_limit': 60,
            'min_heard_count': 1,
            'min_heard_window': 0,
            'allow_prefixes': [],
            'deny_prefixes': [],
        },
        'ip_routing': {
            'enabled': False,
            'table': [],
            'encapsulation_pid': '0xCF',
            'arp_cache_timeout': 300,
            'arp_cache_limit': 100,
            'arp_cache_file': 'data/arp_cache.json',
            'arp_request_interval': 60,
        },
        'netrom': {
            'enabled': False,
            'ports': [],
            'node_call': '',
            'node_alias': '',
            'default_quality': 200,
            'min_quality': 50,
            'obsolescence_initial': 3,
            'obsolescence_min': 1,
            'broadcast_interval': 60,
            'max_nodes': 500,
            'ttl_default': 30,
            'circuit_timeout': 300,
            't1': 10,
            't2': 5,
            't3': 60,
            't4': 300,
            'n2': 5,
            'autorouting': True,
        },
        'inp': {
            'enabled': False,
            'ports': [],
            'rtt_interval': 60,
            'max_trip_time': 600,
            'max_hops': 30,
            'link_timeout': 180,
            'poison_reverse': True,
            'adaptive_bandwidth': True,
            'broadcast_interval': 120,
            'max_routes': 500,
        },
        'flexnet': {
            'enabled': False,
            'ports': [],
            'heardlist_size': 200,
            'heardlist_age': 30,
            'destination_table': [],
            'link_table': [],
            'forward_ttl': 10,
            'ssid_routing': True,
        },
        'rose': {
            'enabled': False,
            'ports': [],
            'x121_address': '',
            'routing_table': [],
            'lci_min': 1,
            'lci_max': 4095,
            'circuit_timeout': 600,
            'window_size': 4,
            'packet_size': 256,
        },
    }


CONFIG_DESCRIPTIONS = {
    'routing.enabled': 'Routing overall enable/disable',
    'routing.bridges': 'List of bridge rules between protocols',
    'routing.bridges[].from_proto': 'Source protocol (netrom, inp, flexnet, rose)',
    'routing.bridges[].to_proto': 'Target protocol for bridged routes',
    'routing.bridges[].enabled': 'Enable/disable this bridge rule',
    'routing.bridges[].prefix_filter': 'Optional callsign prefix filter',
    'routing.bridges[].metric_offset': 'Metric adjustment when bridging',
    'routing.filter.whitelist_enabled': 'Enable whitelist mode (only listed calls)',
    'routing.filter.whitelist': 'List of allowed callsigns (whitelist)',
    'routing.filter.exclude_routes': 'List of {dest, reason} to exclude',
    'routing.filter.static_routes': 'List of static routes {dest, via, port, proto, metric}',
    'routing.netrom.enabled': 'NET/ROM routing enable/disable',
    'routing.netrom.ports': 'List of ports for NET/ROM routing',
    'routing.netrom.node_call': 'Own NET/ROM node callsign',
    'routing.netrom.node_alias': 'NET/ROM node alias (6 chars)',
    'routing.netrom.default_quality': 'Default quality for new routes (0-255)',
    'routing.netrom.min_quality': 'Minimum quality to accept routes',
    'routing.netrom.obsolescence_initial': 'Initial obsolescence count',
    'routing.netrom.broadcast_interval': 'Broadcast interval in minutes',
    'routing.netrom.max_nodes': 'Maximum nodes in routing table',
    'routing.netrom.ttl_default': 'Default TTL for NET/ROM frames',
    'routing.netrom.circuit_timeout': 'Circuit idle timeout in seconds',
    'routing.netrom.autorouting': 'TNN AutoRouting: create local links from received broadcasts',
    'routing.inp.enabled': 'INP routing enable/disable',
    'routing.inp.ports': 'List of ports for INP routing',
    'routing.inp.rtt_interval': 'RTT measurement interval in seconds',
    'routing.inp.max_trip_time': 'Maximum trip time in seconds',
    'routing.inp.max_hops': 'Maximum hop count',
    'routing.inp.link_timeout': 'Link timeout in seconds (no response)',
    'routing.inp.poison_reverse': 'Enable poison reverse',
    'routing.flexnet.enabled': 'FlexNet routing enable/disable',
    'routing.flexnet.ports': 'List of ports for FlexNet routing',
    'routing.flexnet.heardlist_size': 'Maximum heardlist entries per port',
    'routing.flexnet.heardlist_age': 'Heardlist entry age limit in minutes',
    'routing.rose.enabled': 'ROSE routing enable/disable',
    'routing.rose.ports': 'List of ports for ROSE routing',
    'routing.rose.x121_address': 'Own ROSE X.121 address (10 digits)',
    'routing.rose.lci_min': 'Minimum LCI value',
    'routing.rose.lci_max': 'Maximum LCI value',
    'routing.rose.circuit_timeout': 'Circuit idle timeout in seconds',
    'routing.rose.window_size': 'Default window size',
    'routing.rose.packet_size': 'Default packet size',
    'routing.autorouting.enabled': 'AutoRouting global enable/disable',
    'routing.autorouting.per_node': 'Per-callsign AutoRouting override {callsign: true/false}',
    'routing.linkcheck.enabled': 'LinkCheck global enable/disable',
    'routing.linkcheck.interval': 'Default LinkCheck interval in minutes',
    'routing.linkcheck.stations': 'List of stations to check {callsign, port, interval, timeout, proto}',
    'routing.local_links': 'List of local links {callsign, via, port, quality, broadcast, autolink, mh_source}',
    'routing.mh_list.autolink': 'Auto-create local links from MH-List entries (PoPT MH-Autolink)',
    'routing.mh_list.max_entries': 'Maximum MH-List entries',
    'routing.mh_list.age_limit': 'MH-List entry age limit in minutes',
    'routing.mh_list.min_heard_count': 'MH-Autolink: min times heard before creating local link',
    'routing.mh_list.min_heard_window': 'MH-Autolink: time window in minutes (0=unlimited)',
    'routing.mh_list.allow_prefixes': 'MH-Autolink: only these callsign prefixes get autolinks',
    'routing.mh_list.deny_prefixes': 'MH-Autolink: deny autolinks for these callsign prefixes',
    'routing.ip_routing.enabled': 'NET/ROM IP Routing enable/disable',
    'routing.ip_routing.table': 'IP routing table {ip, mask, via_call, port}',
    'routing.ip_routing.encapsulation_pid': 'PID for IP encapsulation (default 0xCF)',
    'routing.ip_routing.arp_cache_timeout': 'ARP cache timeout in seconds',
    'routing.ip_routing.arp_cache_limit': 'Maximum ARP cache entries',
    'routing.ip_routing.arp_cache_file': 'JSON file path for ARP cache persistence',
    'routing.ip_routing.arp_request_interval': 'Proactive ARP request interval in seconds',
}


class RoutingConfig:
    def __init__(self, config_dict: dict = None):
        self._data = config_dict or get_default_routing_config()

    def get(self, key: str, default=None):
        parts = key.split('.')
        d = self._data
        try:
            for p in parts:
                if p.isdigit():
                    d = d[int(p)]
                elif isinstance(d, dict):
                    d = d[p]
                elif isinstance(d, list):
                    idx = int(p)
                    d = d[idx]
                else:
                    return default
            return d
        except (KeyError, IndexError, ValueError, TypeError):
            return default

    def set(self, key: str, value):
        parts = key.split('.')
        d = self._data
        for p in parts[:-1]:
            if p.isdigit():
                d = d[int(p)]
            elif isinstance(d, dict):
                if p not in d:
                    d[p] = {}
                d = d[p]
            elif isinstance(d, list):
                idx = int(p)
                while len(d) <= idx:
                    d.append({})
                d = d[idx]
        last = parts[-1]
        if last.isdigit():
            d[int(last)] = value
        elif isinstance(d, dict):
            d[last] = value
        elif isinstance(d, list):
            d[int(last)] = value

    def get_protocol_config(self, proto: str) -> dict:
        return dict(self._data.get(proto.lower(), {}))

    def get_bridge_rules(self) -> list:
        return list(self._data.get('bridges', []))

    def get_filter_config(self) -> dict:
        return dict(self._data.get('filter', {}))

    def to_dict(self) -> dict:
        return dict(self._data)

    def get_description(self, key: str) -> str:
        return CONFIG_DESCRIPTIONS.get(key, '')

    @classmethod
    def from_dict(cls, d: dict) -> "RoutingConfig":
        merged = get_default_routing_config()
        _deep_merge(merged, d)
        return cls(merged)

    def validate(self) -> list:
        errors = []
        errors.extend(self._validate_protocol('netrom', ['node_call', 'node_alias']))
        errors.extend(self._validate_protocol('inp', []))
        errors.extend(self._validate_protocol('flexnet', []))
        errors.extend(self._validate_protocol('rose', ['x121_address']))

        for i, bridge in enumerate(self._data.get('bridges', [])):
            if bridge.get('from_proto') not in ('netrom', 'inp', 'flexnet', 'rose'):
                errors.append(f"bridges[{i}].from_proto: Invalid protocol")
            if bridge.get('to_proto') not in ('netrom', 'inp', 'flexnet', 'rose'):
                errors.append(f"bridges[{i}].to_proto: Invalid protocol")

        for i, link in enumerate(self._data.get('local_links', [])):
            if not link.get('callsign'):
                errors.append(f"local_links[{i}].callsign: Required")

        for i, station in enumerate(self._data.get('linkcheck', {}).get('stations', [])):
            if not station.get('callsign'):
                errors.append(f"linkcheck.stations[{i}].callsign: Required")
            interval = station.get('interval', 0)
            if interval < 1:
                errors.append(f"linkcheck.stations[{i}].interval: Must be >= 1 minute")

        ip_table = self._data.get('ip_routing', {}).get('table', [])
        for i, entry in enumerate(ip_table):
            if not entry.get('ip') or not entry.get('mask'):
                errors.append(f"ip_routing.table[{i}]: ip and mask required")
            if not entry.get('via_call'):
                errors.append(f"ip_routing.table[{i}]: via_call required")

        return errors

    def _validate_protocol(self, name: str, required: list) -> list:
        errors = []
        cfg = self._data.get(name, {})
        if cfg.get('enabled'):
            for field in required:
                if not cfg.get(field):
                    errors.append(f"routing.{name}.{field}: Required when enabled")
        return errors


def _deep_merge(base: dict, override: dict):
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
