"""Which router parameter (core/routing/param_doc.py) explains which field of the routing GUI (PRIO 40).

Tk-free: the tabs take the keys from here, tests/test_gui_routing_param_tips.py checks that every
key used here gives a tooltip. The texts live only in param_doc (DEV-NetRom); keys are the path
under 'routing' in the config, '*' stands for a table entry."""
import core.routing.param_doc as param_doc

NODE = dict(enabled='enabled', node_call='node_call', alias='alias')
LINK_FIELDS = ('call', 'alias', 'typ', 'port_id', 'digis', 'hidden', 'enabled', 'axip_ip', 'axip_port', 'info',
               'constatus', 'no_export_via', 'no_transit_with', 'export_self_only', 'transit_self_only',
               'rx_gate', 'rx_timeout_min',     # PRIO 112 3.5: L+ / L- measure only after reception
               'bcast_nodes')                   # K1: N- / N broadcast to NODES
LOCAL_FIELDS = ('call', 'alias', 'typ', 'hidden', 'enabled')
AUTO_VALUES = ('max_km', 'max_links', 'idle_min')
AUTO_SWITCHES = ('enabled', 'unknown', 'lock_export', 'lock_transit')
AUTO_PORT = 'auto.ports.*'
AUTO_HOLD = 'auto.ctext_hold.*'
IP_PORT = dict(ip='ip.ports.*.ip', arp='ip.ports.*.arp')
IP_KERNEL = ('enabled', 'dev', 'ip')
IP_MY = 'ip.my_ip'
IP_NO_IP_LINKS = 'ip.no_ip_links'
BEACON_INTERVAL = 'beacon.status_interval'
BEACON_PORTS = 'beacon.status_ports'
BEACON_METRIC = 'beacon.metric_ports'
DEBUG_KEYS = ('categories', 'frames', 'frame_calls', 'log_mb', 'log_files', 'status_min', 'anonymize')

# table column (SortableTree key) -> parameter key; columns without a parameter have no tip
LINK_COLUMN_KEYS = dict(call='links.*.call', typ='links.*.typ', port='links.*.port_id', digis='links.*.digis',
                        axip='links.*.axip_ip', hidden='links.*.hidden', enabled='links.*.enabled',
                        demand='links.*.constatus', export='links.*.no_export_via',
                        transit='links.*.no_transit_with', info='links.*.info')
# external local stations (local_only links): their own keys where param_doc has them
EXT_COLUMN_KEYS = dict(LINK_COLUMN_KEYS, call='local.*.call', typ='local.*.typ', hidden='local.*.hidden',
                       enabled='local.*.enabled')
LOCAL_COLUMN_KEYS = dict(call='local.*.call', alias='local.*.alias', typ='local.*.typ', hidden='local.*.hidden')
ROUTE_COLUMN_KEYS = dict(dest='ip.routes.*.dest', iface='ip.routes.*.iface', gw='ip.routes.*.gateway',
                         metric='ip.routes.*.metric', dyn='ip.routes.*.dynamic')
ARP_COLUMN_KEYS = dict(ip='ip.arp.*.ip', iface='ip.arp.*.iface', call='ip.arp.*.call', digis='ip.arp.*.digis',
                       mode='ip.arp.*.mode', pub='ip.arp.*.publish')


def param_key(key: str) -> str:
    """'min_quality' of tab_config.PARAMS -> 'params.min_quality'"""
    return f'params.{key}'


def link_key(field: str, local: bool = False) -> str:
    """Field of the link dialog -> parameter key; a local station uses local.* where it exists."""
    if local and field in LOCAL_FIELDS:
        return f'local.*.{field}'
    return f'links.*.{field}'


def bridge_key(src: str, dst: str) -> str:
    return f'bridge.{src}.{dst}'


def check_key(key: str) -> str:
    return f'check.{key}'


def auto_key(key: str) -> str:
    return f'auto.{key}'


def ip_limit_key(key: str) -> str:
    return f'ip.limits.{key}'


def ip_kernel_key(key: str) -> str:
    return f'ip.kernel.{key}'


def debug_key(key: str) -> str:
    return f'debug.{key}'


def tip(key: str, lang) -> str:
    """Tooltip text (short text, then range / default / unit); '' for an unknown key = no tip."""
    return param_doc.tooltip(key, lang) if key else ''


def gui_keys(params=(), check=(), bridge=(), ip_limits=()) -> list:
    """Every parameter key the routing GUI uses; the lists that come from other modules
    (PARAMS, check switches / limits, bridge pairs, IP limits) are passed in by the test."""
    keys = list(NODE.values()) + [param_key(k) for k in params]
    keys += [link_key(f) for f in LINK_FIELDS] + [link_key(f, True) for f in LOCAL_FIELDS]
    keys += [auto_key(k) for k in AUTO_VALUES + AUTO_SWITCHES] + [AUTO_PORT]
    keys += [bridge_key(src, dst) for src, dst in bridge] + [check_key(k) for k in check]
    keys += [BEACON_INTERVAL, BEACON_PORTS]
    keys += [IP_MY, IP_NO_IP_LINKS] + list(IP_PORT.values()) + [ip_kernel_key(k) for k in IP_KERNEL]
    keys += [ip_limit_key(k) for k in ip_limits] + [debug_key(k) for k in DEBUG_KEYS]
    for table in (LINK_COLUMN_KEYS, EXT_COLUMN_KEYS, LOCAL_COLUMN_KEYS, ROUTE_COLUMN_KEYS, ARP_COLUMN_KEYS):
        keys += list(table.values())
    return sorted(set(keys))
