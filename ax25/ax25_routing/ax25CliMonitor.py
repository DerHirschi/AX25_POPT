from __future__ import annotations
import time
from cfg.logger_config import logger

PROTOCOL_LABELS = {
    'netrom': 'NR',
    'net/rom': 'NR',
    'inp': 'INP',
    'flexnet': 'FN',
    'rose': 'ROSE',
    'local': 'LOC',
    'static': 'STATIC',
}

PIDs = {
    0xCF: 'NET/ROM',
    0xCE: 'FlexNet',
    0x01: 'ROSE',
}


def _age_str(ts: float) -> str:
    if not ts:
        return '-'
    delta = time.time() - ts
    if delta < 60:
        return f"{int(delta)}s"
    if delta < 3600:
        return f"{int(delta // 60)}m"
    if delta < 86400:
        return f"{int(delta // 3600)}h"
    return f"{int(delta // 86400)}d"


def _time_str(ts: float) -> str:
    if not ts:
        return '-'
    return time.strftime('%H:%M:%S', time.localtime(ts))


def _proto_label(proto: str) -> str:
    return PROTOCOL_LABELS.get(proto.lower(), proto.upper()[:6])


def _metric_str(metric: float) -> str:
    if metric == float('inf') or metric is None:
        return '-'
    if metric >= 1e9:
        return '(heard)'
    return str(int(metric))


DASH = '-' * 78

STATE_ABBREV = {
    'IDLE': 'IDLE',
    'CONN_PENDING': 'CONN_PEND',
    'CONNECTED': 'CONNECTED',
    'DISC_PENDING': 'DISC_PEND',
    'TIMEOUT': 'TIMEOUT',
}

def _abbrev_state(state: str) -> str:
    return STATE_ABBREV.get(state, state[:10])


class CliMonitor:
    def __init__(self, circuit_table=None, stats=None, params=None,
                 nodes=None, route_filter=None, bridge=None,
                 engine=None, routing_config=None):
        self.circuit_table = circuit_table
        self.stats = stats
        self.params = params
        self.nodes = nodes
        self.route_filter = route_filter
        self.bridge = bridge
        self.engine = engine
        self.routing_config = routing_config

    # -----------------------------------------------------------------
    # 6.1.1 /nodes
    # -----------------------------------------------------------------
    def show_nodes(self) -> str:
        lines = []
        if self.nodes:
            lines.append(f"Nodes known: {len(self.nodes)}  "
                         f"(last update: {_time_str(time.time())})")
            lines.append('')
            hdr = f"{'Call':<12} {'Alias':<8} {'Proto':<6} {'Metric':<12} {'Hops':<5} {'Port':<5} {'Neighbour':<14} {'Age':<7} {'Source':<8}"
            lines.append(hdr)
            lines.append(DASH)
            for ns in sorted(self.nodes.values(), key=lambda n: n.callsign):
                routes = getattr(ns, 'routes_to', []) or []
                if not routes:
                    lines.append(self._node_line(ns, None))
                for r in routes:
                    lines.append(self._node_line(ns, r))
        else:
            lines.append("Nodes known: 0")
        return '\n'.join(lines)

    def _node_line(self, ns, route) -> str:
        call = ns.callsign.ljust(12)[:12]
        alias = (route.get('alias', '') if route else '').ljust(8)[:8]
        proto_label = _proto_label(route.get('protocol', '') if route else '')
        if not proto_label and ns.protocols:
            proto_label = _proto_label(sorted(ns.protocols)[0])
        proto = proto_label.ljust(6)[:6]
        metric = _metric_str(route.get('metric', 0) if route else 0).ljust(12)[:12]
        hops = str(route.get('hops', 0) if route else 0).ljust(5)[:5]
        port = str(route.get('port', 0) if route else 0).ljust(5)[:5]
        via = (route.get('via', '(direct)') if route else '(direct)').ljust(14)[:14]
        age = _age_str(ns.last_heard).ljust(7)[:7]
        source = (route.get('source', 'dyn') if route else 'dyn').ljust(8)[:8]
        return f"{call} {alias} {proto} {metric} {hops} {port} {via} {age} {source}"

    # -----------------------------------------------------------------
    # 6.1.2 /local_links
    # -----------------------------------------------------------------
    def show_local_links(self) -> str:
        lines = []
        links = []
        if self.route_filter:
            links = self.route_filter.get_local_links()

        bcast_count = sum(1 for l in links if l.get('broadcast', False))
        secret_count = sum(1 for l in links if l.get('secret', False))
        silent_count = len(links) - bcast_count - secret_count
        lines.append(f"Local Links: {len(links)}  ({bcast_count} broadcast, {silent_count} silent, {secret_count} secret)")
        lines.append('')
        hdr = f"{'Call':<12} {'Via':<13} {'Port':<5} {'Qual':<5} {'Broadcast':<10} {'Autolink':<9} {'Secret':<7} {'MH-Src':<8} {'Last Seen':<9}"
        lines.append(hdr)
        lines.append(DASH)
        for link in links:
            call = link.get('callsign', '').ljust(12)[:12]
            via = link.get('via', '(direct)').ljust(13)[:13]
            port = str(link.get('port', 0)).ljust(5)[:5]
            qual = str(link.get('quality', 0)).ljust(5)[:5]
            bcast = 'Yes' if link.get('broadcast', False) else 'No'
            bcast = bcast.ljust(10)[:10]
            autolink = 'Yes' if link.get('autolink', False) else 'No'
            autolink = autolink.ljust(9)[:9]
            secret = '**' if link.get('secret', False) else 'No'
            secret = secret.ljust(7)[:7]
            mh_src = 'Yes' if link.get('mh_source', False) else 'No'
            mh_src = mh_src.ljust(8)[:8]
            last_seen = _time_str(link.get('last_seen', 0)).ljust(9)[:9]
            lines.append(f"{call} {via} {port} {qual} {bcast} {autolink} {secret} {mh_src} {last_seen}")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.1.3 /autorouting
    # -----------------------------------------------------------------
    def show_autorouting(self) -> str:
        lines = []
        global_on = True
        per_node = {}
        if self.route_filter:
            global_on = self.route_filter.autorouting_enabled
            per_node = getattr(self.route_filter, 'autorouting_per_node', {})
        lines.append(f"AutoRouting: {'ON' if global_on else 'OFF'} (global)")
        lines.append('')
        hdr = f"{'Node':<12} {'Status':<10}"
        lines.append(hdr)
        lines.append('-' * 22)
        shown_nodes = set()
        for call, override in per_node.items():
            shown_nodes.add(call.upper())
            lines.append(f"{call.upper().ljust(12)[:12]} {'ON' if override else 'OFF'} (per-node override)")
        if self.nodes:
            for call in self.nodes:
                if call.upper() not in shown_nodes:
                    lines.append(f"{call.upper().ljust(12)[:12]} {'ON' if global_on else 'OFF'} (global default)")
        if not shown_nodes and (not self.nodes or not global_on):
            lines.append(f"{'(all others)'.ljust(12)[:12]} {'ON' if global_on else 'OFF'} (global default)")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.1.4 /linkcheck
    # -----------------------------------------------------------------
    def show_linkcheck(self) -> str:
        lines = []
        enabled = False
        entries = []
        if self.route_filter:
            enabled = self.route_filter.linkcheck_enabled
            interval = getattr(self.route_filter, 'linkcheck_interval', 10)
            entries = []
            if hasattr(self.route_filter, 'get_linkcheck_entries'):
                entries = self.route_filter.get_linkcheck_entries()
            elif hasattr(self.route_filter, '_linkcheck_entries'):
                lc = getattr(self.route_filter, '_linkcheck_entries')
                if isinstance(lc, dict):
                    entries = list(lc.values())
                else:
                    entries = lc
        lines.append(f"LinkCheck: {'ENABLED' if enabled else 'DISABLED'}  (interval: {getattr(self.route_filter, 'linkcheck_interval', 10)} min)")
        lines.append('')
        hdr = f"{'Call':<12} {'Port':<5} {'Interval':<9} {'Timeout':<8} {'Status':<7} {'Missed':<7} {'Last RTT':<10} {'Last Check':<10}"
        lines.append(hdr)
        lines.append(DASH)
        if not entries:
            lines.append("(no entries)")
        for entry in entries:
            is_dict = isinstance(entry, dict)
            call = (entry.get('callsign', '') if is_dict else getattr(entry, 'callsign', '')).ljust(12)[:12]
            port = str(entry.get('port', 0) if is_dict else getattr(entry, 'port', 0)).ljust(5)[:5]
            interval = str(entry.get('interval', 10) if is_dict else getattr(entry, 'interval', 10)).ljust(9)[:9]
            timeout = str(entry.get('timeout', 3) if is_dict else getattr(entry, 'timeout', 3)).ljust(8)[:8]
            status = (entry.get('status', 'ALIVE') if is_dict else getattr(entry, 'status', 'ALIVE')).ljust(7)[:7]
            missed = str(entry.get('missed_count', 0) if is_dict else getattr(entry, 'missed_count', 0)).ljust(7)[:7]
            rtt = entry.get('last_rtt', 0.0) if is_dict else getattr(entry, 'last_rtt', 0.0)
            rtt_str = f"{rtt:.2f}s" if rtt else '0.00s'
            rtt_str = rtt_str.ljust(10)[:10]
            last_check = _time_str(getattr(entry, 'last_check', entry.get('last_check', 0))).ljust(10)[:10]
            lines.append(f"{call} {port} {interval} {timeout} {status} {missed} {rtt_str} {last_check}")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.1.5 /mh_list
    # -----------------------------------------------------------------
    def show_mh_list(self) -> str:
        lines = []
        mh_entries = []
        autolink = False
        max_entries = 50
        age_limit = 60
        min_heard = 1
        min_window = 0
        allow = []
        deny = []
        if self.route_filter:
            mh_entries = self.route_filter.get_mh_entries() if hasattr(self.route_filter, 'get_mh_entries') else []
            autolink = self.route_filter.autolink_enabled if hasattr(self.route_filter, 'autolink_enabled') else False
            max_entries = getattr(self.route_filter, 'mh_max_entries', 50)
            age_limit = getattr(self.route_filter, 'mh_age_limit', 60)
            min_heard = getattr(self.route_filter, 'mh_min_heard_count', 1)
            min_window = getattr(self.route_filter, 'mh_min_heard_window', 0)
            allow = getattr(self.route_filter, 'mh_allow_prefixes', [])
            deny = getattr(self.route_filter, 'mh_deny_prefixes', [])
        lines.append(f"MH-List: {len(mh_entries)} entries  (autolink: {'ON' if autolink else 'OFF'}, max: {max_entries}, age: {age_limit} min)")
        if autolink:
            conds = []
            if min_heard > 1:
                conds.append(f"min_heard={min_heard}")
            if min_window:
                conds.append(f"window={min_window}min")
            if allow:
                conds.append(f"allow={','.join(allow)}")
            if deny:
                conds.append(f"deny={','.join(deny)}")
            if conds:
                lines.append(f"  Conditions: {', '.join(conds)}")
        lines.append('')
        hdr = f"{'Call':<12} {'Alias':<6} {'Port':<5} {'Qual':<5} {'Heard Via':<13} {'First':<14} {'Last':<14} {'Count':<6}"
        lines.append(hdr)
        lines.append(DASH)
        if not mh_entries:
            lines.append("(no entries)")
        for entry in mh_entries:
            is_dict = isinstance(entry, dict)
            call = (entry.get('callsign', '') if is_dict else getattr(entry, 'callsign', '')).ljust(12)[:12]
            alias = (entry.get('alias', '') if is_dict else getattr(entry, 'alias', '')).ljust(6)[:6]
            port = str(entry.get('port', 0) if is_dict else getattr(entry, 'port', 0)).ljust(5)[:5]
            qual = str(entry.get('quality', 0) if is_dict else getattr(entry, 'quality', 0)).ljust(5)[:5]
            heard_via = (entry.get('via', '(direct)') if is_dict else getattr(entry, 'via', '(direct)')).ljust(13)[:13]
            first = _time_str(entry.get('first_heard', 0) if is_dict else getattr(entry, 'first_heard', 0)).ljust(14)[:14]
            last = _time_str(entry.get('last_heard', 0) if is_dict else getattr(entry, 'last_heard', 0)).ljust(14)[:14]
            count = str(entry.get('heard_count', 0) if is_dict else getattr(entry, 'heard_count', 0)).ljust(6)[:6]
            lines.append(f"{call} {alias} {port} {qual} {heard_via} {first} {last} {count}")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.1.6 /ip route
    # -----------------------------------------------------------------
    def show_ip_routes(self) -> str:
        lines = []
        ip_enabled = False
        ip_routes = []
        arp_cache = []
        if self.engine:
            ip_enabled = getattr(self.engine, '_ip_routing_enabled', False)
            ip_routes = self.engine.get_ip_routes() if hasattr(self.engine, 'get_ip_routes') else []
            arp_cache = self.engine.get_arp_cache() if hasattr(self.engine, 'get_arp_cache') else []
        lines.append(f"IP Routing: {'ENABLED' if ip_enabled else 'DISABLED'}")
        lines.append('')
        lines.append(f"{'Network':<16} {'Via Call':<14} {'Port':<5} {'Metric':<7} {'Packets':<8} {'Last Used':<10}")
        lines.append(DASH)
        if not ip_routes:
            lines.append("(no routes)")
        for route in ip_routes:
            net = route.get('network', '').ljust(16)[:16]
            via = route.get('via', '').ljust(14)[:14]
            port = str(route.get('port', 0)).ljust(5)[:5]
            metric = str(route.get('metric', 0)).ljust(7)[:7]
            pkts = str(route.get('packets', 0)).ljust(8)[:8]
            last = _time_str(route.get('last_used', 0)).ljust(10)[:10]
            lines.append(f"{net} {via} {port} {metric} {pkts} {last}")
        lines.append('')
        lines.append("ARP Cache:")
        lines.append(f"{'IP':<15} {'Callsign':<13} {'Port':<5} {'Last Seen':<18} {'Expired':<8}")
        lines.append(DASH)
        if not arp_cache:
            lines.append("(no entries)")
        for entry in arp_cache:
            ip = entry.get('ip', '').ljust(15)[:15]
            call = entry.get('callsign', '').ljust(13)[:13]
            port = str(entry.get('port', 0)).ljust(5)[:5]
            last_seen = _time_str(entry.get('last_seen', 0)).ljust(18)[:18]
            expired = 'Yes' if entry.get('expired', False) else 'No'
            expired = expired.ljust(8)[:8]
            lines.append(f"{ip} {call} {port} {last_seen} {expired}")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.1.6a /ip arp
    # -----------------------------------------------------------------
    def show_ip_arp(self) -> str:
        lines = []
        arp_cache = []
        arp_timeout = 300
        arp_limit = 100
        if self.engine:
            arp_cache = self.engine.get_arp_cache() if hasattr(self.engine, 'get_arp_cache') else []
            arp_timeout = getattr(self.engine, '_arp_cache_timeout', 300)
            arp_limit = getattr(self.engine, '_arp_cache_limit', 100)
        lines.append(f"ARP Cache: {len(arp_cache)} entries  (timeout: {arp_timeout}s, limit: {arp_limit})")
        lines.append('')
        lines.append(f"{'Commands:':<10} /ip arp add <ip> <call> [port] | /ip arp del <ip> | /ip arp timeout <s> | /ip arp limit <n>")
        lines.append('')
        lines.append(f"{'IP':<15} {'Callsign':<13} {'Port':<5} {'Last Seen':<18} {'Expired':<8}")
        lines.append(DASH)
        if not arp_cache:
            lines.append("(no entries)")
        for entry in arp_cache:
            ip = entry.get('ip', '').ljust(15)[:15]
            call = entry.get('callsign', '').ljust(13)[:13]
            port = str(entry.get('port', 0)).ljust(5)[:5]
            last_seen = _time_str(entry.get('last_seen', 0)).ljust(18)[:18]
            expired = 'Yes' if entry.get('expired', False) else 'No'
            expired = expired.ljust(8)[:8]
            lines.append(f"{ip} {call} {port} {last_seen} {expired}")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.1.6b /ip stats
    # -----------------------------------------------------------------
    def show_ip_stats(self) -> str:
        lines = []
        ip_stats = {}
        if self.engine:
            if hasattr(self.engine, 'get_ip_stats'):
                ip_stats = self.engine.get_ip_stats()
            else:
                all_stats = getattr(self.engine, '_stats', {})
                for k, v in all_stats.items():
                    if k.startswith('ip_'):
                        ip_stats[k] = v
        lines.append("IP Statistics:")
        lines.append(DASH)
        lines.append(f"  IP packets received:  {ip_stats.get('ip_rx', 0)}")
        lines.append(f"  IP packets forwarded: {ip_stats.get('ip_forwarded', 0)}")
        lines.append(f"  IP packets sent:      {ip_stats.get('ip_tx', 0)}")
        lines.append(f"  IP packets dropped:   {ip_stats.get('ip_dropped', 0)}")
        lines.append(f"  ARP requests received:{ip_stats.get('ip_arp_rx', 0)}")
        lines.append(f"  ARP replies sent:     {ip_stats.get('ip_arp_sent', 0)}")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.1.2 /circuits
    # -----------------------------------------------------------------
    def show_circuits(self) -> str:
        lines = []
        circuits = []
        if self.circuit_table:
            circuits = list(getattr(self.circuit_table, '_circuits', {}).values())
        hdr = f"{'Circuit':<8} {'Proto':<6} {'State':<10} {'Src':<13} {'Dest':<13} {'T1':<4} {'T2':<4} {'Window':<7} {'Pending':<8}"
        lines.append(hdr)
        lines.append(DASH)
        if not circuits:
            lines.append("(no circuits)")
        for entry in circuits:
            ci = getattr(entry, 'circuit_index', 0)
            cid = getattr(entry, 'circuit_id', 0)
            circ = f"{ci}:{cid}".ljust(8)[:8]
            proto = getattr(entry, 'protocol', 'NR')[:6].ljust(6)[:6]
            raw_state = getattr(entry, 'state', 'IDLE')
            state = _abbrev_state(raw_state).ljust(10)[:10]
            src = getattr(entry, 'source', '').ljust(13)[:13]
            dst = getattr(entry, 'dest', '').ljust(13)[:13]
            tx = str(getattr(entry, 'tx_seq', 0)).ljust(4)[:4]
            rx = str(getattr(entry, 'rx_seq', 0)).ljust(4)[:4]
            win = str(getattr(entry, 'window_size', 4)).ljust(7)[:7]
            pend = str(getattr(entry, 'retransmissions', 0)).ljust(8)[:8]
            lines.append(f"{circ} {proto} {state} {src} {dst} {tx} {rx} {win} {pend}")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.1.3 /heard
    # -----------------------------------------------------------------
    def show_heard(self) -> str:
        lines = []
        nodes_list = list(self.nodes.values()) if self.nodes else []
        if not nodes_list:
            return "Heard: 0 stations\n"
        nodes_list.sort(key=lambda n: n.last_heard, reverse=True)
        lines.append(f"Heard: {len(nodes_list)} stations")
        lines.append('')
        hdr = f"{'Call':<12} {'Port':<5} {'First':<18} {'Last':<18} {'Count':<6} {'Proto':<10}"
        lines.append(hdr)
        lines.append(DASH)
        for ns in nodes_list:
            call = ns.callsign.ljust(12)[:12]
            port = '0'  # NodeState doesn't track port directly
            port = port.ljust(5)[:5]
            first = _time_str(0).ljust(18)[:18]
            last = _time_str(ns.last_heard).ljust(18)[:18]
            count = str(ns.heard_count).ljust(6)[:6]
            proto = ', '.join(sorted(ns.protocols))[:10].ljust(10)[:10] if ns.protocols else '-'
            lines.append(f"{call} {port} {first} {last} {count} {proto}")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.2.1 /routing status
    # -----------------------------------------------------------------
    def show_routing_status(self) -> str:
        lines = []
        running = False
        ports = {}
        stats = {}
        if self.engine:
            running = getattr(self.engine, '_running', False)
            stats = getattr(self.engine, '_stats', {})
            ports = getattr(self.engine, '_port_config', {})
        lines.append(f"Routing Engine: {'RUNNING' if running else 'STOPPED'}")
        lines.append('')
        lines.append(f"{'Port':<5} {'NetRom':<7} {'INP':<5} {'FlexNet':<8} {'ROSE':<6} {'Heard':<6} {'Broadcast':<10}")
        lines.append(DASH)
        if not ports:
            lines.append("0     ON      ON    OFF      OFF    0     -")
        else:
            for port, cfg in sorted(ports.items()):
                nr = 'ON' if cfg.get('netrom', False) else 'OFF'
                inp = 'ON' if cfg.get('inp', False) else 'OFF'
                fn = 'ON' if cfg.get('flexnet', False) else 'OFF'
                rose = 'ON' if cfg.get('rose', False) else 'OFF'
                heard = str(cfg.get('heard_count', 0))
                bcast = str(cfg.get('broadcast_interval', '-')) + ' min'
                lines.append(f"{str(port).ljust(5)[:5]} {nr.ljust(7)[:7]} {inp.ljust(5)[:5]} {fn.ljust(8)[:8]} {rose.ljust(6)[:6]} {heard.ljust(6)[:6]} {bcast.ljust(10)[:10]}")
        lines.append('')
        rx = stats.get('frames_rx', 0)
        tx = stats.get('frames_tx', 0)
        dropped = stats.get('frames_dropped', 0)
        bridged = stats.get('routes_bridged', 0)
        filtered = stats.get('routes_filtered', 0)
        ip_fwd = stats.get('ip_forwarded', 0)
        ip_rx = stats.get('ip_rx', 0)
        lc_sent = stats.get('linkcheck_sent', 0)
        lc_to = stats.get('linkcheck_timeout', 0)
        lines.append(f"Stats: {rx} frames RX, {tx} TX, {dropped} dropped, {bridged} bridged, {filtered} filtered")
        lines.append(f"       IP: {ip_rx} rx, {ip_fwd} fwd, LinkCheck: {lc_sent} sent, {lc_to} timeout")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.2.2 /routing filter
    # -----------------------------------------------------------------
    def show_routing_filter(self) -> str:
        lines = []
        blacklist = []
        whitelist = []
        whitelist_enabled = False
        static_routes = []
        if self.route_filter:
            blacklist = self.route_filter.get_blacklist() if hasattr(self.route_filter, 'get_blacklist') else []
            whitelist = self.route_filter.get_whitelist() if hasattr(self.route_filter, 'get_whitelist') else []
            whitelist_enabled = self.route_filter.whitelist_enabled if hasattr(self.route_filter, 'whitelist_enabled') else False
            static_routes = self.route_filter.get_static_routes() if hasattr(self.route_filter, 'get_static_routes') else []
        lines.append(f"Blacklist ({len(blacklist)} entries):")
        if not blacklist:
            lines.append("  (empty)")
        for entry in blacklist:
            call = getattr(entry, 'callsign', entry.get('callsign', ''))
            reason = getattr(entry, 'reason', entry.get('reason', ''))
            lines.append(f"  {call:<12} - \"{reason}\"")
        lines.append('')
        lines.append(f"Whitelist: {'ENABLED' if whitelist_enabled else 'DISABLED'} ({len(whitelist)} entries)")
        if whitelist:
            lines.append("  " + ", ".join(getattr(e, 'callsign', e.get('callsign', '')) for e in whitelist))
        lines.append('')
        lines.append(f"Static Routes ({len(static_routes)} entries):")
        if not static_routes:
            lines.append("  (empty)")
        for sr in static_routes:
            dest = sr.get('dest', sr.get('callsign', ''))
            via = sr.get('via', '')
            port = sr.get('port', 0)
            proto = sr.get('protocol', 'NET/ROM')
            metric = sr.get('metric', 100)
            lines.append(f"  {dest} -> via {via} (port {port}) [{proto}, metric {metric}]")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.2.3 /routing bridge
    # -----------------------------------------------------------------
    def show_routing_bridge(self) -> str:
        lines = []
        rules = []
        if self.bridge:
            rules = self.bridge.get_rules() if hasattr(self.bridge, 'get_rules') else []
        active = sum(1 for r in rules if r.get('enabled', False))
        lines.append(f"Bridge Rules ({len(rules)} defined, {active} active):")
        if not rules:
            lines.append("  (no rules)")
        for rule in rules:
            frm = rule.get('from_proto', '').upper()
            to = rule.get('to_proto', '').upper()
            en = 'ON' if rule.get('enabled', False) else 'OFF'
            prefix = rule.get('prefix_filter', '-')
            offset = rule.get('metric_offset', 0)
            dests = rule.get('destinations', [])
            excl = rule.get('exclude_destinations', [])
            dest_str = ','.join(dests) if dests else '*'
            excl_str = ','.join(excl) if excl else '-'
            lines.append(f"  {frm:<12} -> {to:<12}: {en:<4} (prefix: {prefix}, offset: {offset}, dest: {dest_str}, excl: {excl_str})")
        return '\n'.join(lines)

    # -----------------------------------------------------------------
    # 6.2.4 /routing config
    # -----------------------------------------------------------------
    def show_routing_config(self) -> str:
        if self.routing_config:
            import json
            return json.dumps(self.routing_config, indent=2, default=str)
        if self.params:
            lines = []
            lines.append("Routing Parameters:")
            all_params = self.params.get_all()
            for proto, params in all_params.items():
                lines.append(f"  {proto.upper()}:")
                for k, v in params.items():
                    lines.append(f"    {k} = {v}")
            return '\n'.join(lines)
        return "(no config)"

    # -----------------------------------------------------------------
    # 6.6.1 /info
    # -----------------------------------------------------------------
    def show_info(self) -> str:
        lines = []
        callsign = 'N0CALL'
        alias = 'NODE'
        uptime = 0
        node_count = 0
        static_count = 0
        local_count = 0
        dyn_count = 0
        ip_count = 0
        mh_count = 0
        lc_count = 0
        lc_alive = 0
        lc_down = 0
        heard_count = 0
        bcast_interval = 60
        auto_on = True

        if self.nodes:
            node_count = len(self.nodes)
        if self.route_filter:
            static_count = len(self.route_filter.get_static_routes()) if hasattr(self.route_filter, 'get_static_routes') else 0
            local_count = len(self.route_filter.get_local_links()) if hasattr(self.route_filter, 'get_local_links') else 0
            secret_count = len(self.route_filter.get_secret_links()) if hasattr(self.route_filter, 'get_secret_links') else 0
            auto_on = self.route_filter.autorouting_enabled if hasattr(self.route_filter, 'autorouting_enabled') else True
            mh_entries = self.route_filter.get_mh_entries() if hasattr(self.route_filter, 'get_mh_entries') else []
            mh_count = len(mh_entries)

        if self.engine:
            ip_count = len(self.engine.get_ip_routes()) if hasattr(self.engine, 'get_ip_routes') else 0
            uptime = getattr(self.engine, '_uptime', 0)

        dyn_count = max(0, node_count - static_count - local_count)

        lines.append(f"Node: {callsign}   Alias: {alias}   Uptime: 0d 00:00")
        lines.append(f"Protocols: NET/ROM v2.0, INP v1.0, FlexNet, ROSE")
        lines.append('')
        lines.append(f"Routes known: {node_count}   ({static_count} static, {local_count} local ({secret_count} secret), {dyn_count} dynamic)")
        lines.append(f"IP Routes:     {ip_count}")
        lines.append(f"MH-List:       {mh_count} entries")
        lines.append(f"LinkCheck:     {lc_count} stations  ({lc_alive} alive, {lc_down} down)")
        lines.append('')
        if self.nodes:
            heard_count = len(self.nodes)
        lines.append(f"Heard on port 0: {heard_count} stations in last 60 min")
        lines.append(f"Broadcast: every {bcast_interval} min")
        lines.append(f"AutoRouting: {'ON' if auto_on else 'OFF'}")
        return '\n'.join(lines)
