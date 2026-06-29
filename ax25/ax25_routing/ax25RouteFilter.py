from __future__ import annotations
import threading
import time
from cfg.logger_config import logger


class LocalLink:
    def __init__(self, callsign: str, via: str = '', port: int = 0,
                 quality: int = 200, broadcast: bool = False,
                 autolink: bool = False, mh_source: bool = False,
                 secret: bool = False):
        self.callsign = callsign.upper()
        self.via = via.upper() if via else ''
        self.port = port
        self.quality = quality
        self.broadcast = broadcast
        self.autolink = autolink
        self.mh_source = mh_source
        self.secret = secret
        self.last_seen = 0.0
        self.first_seen = 0.0
        self.check_count = 0
        self.check_fail = 0

    def to_dict(self) -> dict:
        return {
            'callsign': self.callsign,
            'via': self.via,
            'port': self.port,
            'quality': self.quality,
            'broadcast': self.broadcast,
            'autolink': self.autolink,
            'mh_source': self.mh_source,
            'secret': self.secret,
            'last_seen': self.last_seen,
            'first_seen': self.first_seen,
            'check_count': self.check_count,
            'check_fail': self.check_fail,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "LocalLink":
        link = cls(
            callsign=d.get('callsign', ''),
            via=d.get('via', ''),
            port=d.get('port', 0),
            quality=d.get('quality', 200),
            broadcast=d.get('broadcast', False),
            autolink=d.get('autolink', False),
            mh_source=d.get('mh_source', False),
            secret=d.get('secret', False),
        )
        link.last_seen = d.get('last_seen', 0.0)
        link.first_seen = d.get('first_seen', 0.0)
        link.check_count = d.get('check_count', 0)
        link.check_fail = d.get('check_fail', 0)
        return link


class LinkCheckEntry:
    def __init__(self, callsign: str, port: int = 0, interval: int = 10,
                 timeout: int = 3, proto: str = 'NET/ROM'):
        self.callsign = callsign.upper()
        self.port = port
        self.interval = interval
        self.timeout = timeout
        self.proto = proto
        self.last_check = 0.0
        self.missed = 0
        self.alive = True
        self.last_rtt = 0.0

    def to_dict(self) -> dict:
        return {
            'callsign': self.callsign,
            'port': self.port,
            'interval': self.interval,
            'timeout': self.timeout,
            'proto': self.proto,
            'last_check': self.last_check,
            'missed': self.missed,
            'alive': self.alive,
            'last_rtt': self.last_rtt,
        }


class MhListEntry:
    def __init__(self, callsign: str, alias: str = '', port: int = 0,
                 quality: int = 100, heard_via: str = ''):
        self.callsign = callsign.upper()
        self.alias = alias.upper()[:6] if alias else ''
        self.port = port
        self.quality = quality
        self.heard_via = heard_via.upper() if heard_via else ''
        self.first_heard = time.time()
        self.last_heard = time.time()
        self.heard_count = 1

    def to_dict(self) -> dict:
        return {
            'callsign': self.callsign,
            'alias': self.alias,
            'port': self.port,
            'quality': self.quality,
            'heard_via': self.heard_via,
            'first_heard': self.first_heard,
            'last_heard': self.last_heard,
            'heard_count': self.heard_count,
        }


class RouteFilter:
    def __init__(self):
        self._lock = threading.RLock()
        self._blacklist = []
        self._whitelist = []
        self._whitelist_enabled = False
        self._static_routes = []

        self._local_links = {}
        self._autorouting_global = True
        self._autorouting_nodes = {}
        self._linkcheck_enabled = False
        self._linkcheck_interval = 10
        self._linkcheck_entries = {}
        self._mh_list = {}
        self._mh_autolink_enabled = True
        self._mh_max_entries = 50
        self._mh_age_limit = 60
        self._mh_min_heard_count = 1
        self._mh_min_heard_window = 0
        self._mh_allow_prefixes = []
        self._mh_deny_prefixes = []

    # -- Eigenschaften für CLI-Kompatibilität (hasattr-Zugriffe) --------
    @property
    def autorouting_enabled(self):
        with self._lock:
            return self._autorouting_global

    @autorouting_enabled.setter
    def autorouting_enabled(self, value):
        with self._lock:
            self._autorouting_global = bool(value)

    @property
    def autorouting_per_node(self):
        with self._lock:
            return dict(self._autorouting_nodes)

    @property
    def autolink_enabled(self):
        with self._lock:
            return self._mh_autolink_enabled

    @autolink_enabled.setter
    def autolink_enabled(self, value):
        with self._lock:
            self._mh_autolink_enabled = bool(value)

    @property
    def mh_max_entries(self):
        with self._lock:
            return self._mh_max_entries

    @property
    def mh_age_limit(self):
        with self._lock:
            return self._mh_age_limit

    @property
    def mh_min_heard_count(self):
        with self._lock:
            return self._mh_min_heard_count

    @property
    def mh_min_heard_window(self):
        with self._lock:
            return self._mh_min_heard_window

    @property
    def mh_allow_prefixes(self):
        with self._lock:
            return list(self._mh_allow_prefixes)

    @property
    def mh_deny_prefixes(self):
        with self._lock:
            return list(self._mh_deny_prefixes)

    def get_mh_entries(self):
        return self.get_mh_list()

    def add_local_link(self, callsign: str, via: str = '', port: int = 0,
                       quality: int = 200, broadcast: bool = False,
                       autolink: bool = False, mh_source: bool = False,
                       secret: bool = False):
        with self._lock:
            c = callsign.upper()
            if c in self._local_links:
                existing = self._local_links[c]
                existing.via = via.upper() if via else existing.via
                existing.port = port if port else existing.port
                existing.quality = quality
                existing.broadcast = broadcast
                existing.autolink = autolink
                existing.mh_source = mh_source
                existing.secret = secret
            else:
                self._local_links[c] = LocalLink(
                    callsign, via, port, quality, broadcast, autolink, mh_source, secret,
                )

    def remove_local_link(self, callsign: str):
        with self._lock:
            self._local_links.pop(callsign.upper(), None)

    def get_local_links(self) -> list:
        with self._lock:
            return [link.to_dict() for link in self._local_links.values()]

    def get_local_link(self, callsign: str) -> dict:
        with self._lock:
            link = self._local_links.get(callsign.upper())
            return link.to_dict() if link else None

    def is_local_node(self, callsign: str) -> bool:
        with self._lock:
            return callsign.upper() in self._local_links

    def get_broadcastable_links(self) -> list:
        with self._lock:
            return [link.to_dict() for link in self._local_links.values()
                    if link.broadcast and not link.secret]

    def get_non_secret_links(self) -> list:
        with self._lock:
            return [link.to_dict() for link in self._local_links.values()
                    if not link.secret]

    def get_secret_links(self) -> list:
        with self._lock:
            return [link.to_dict() for link in self._local_links.values()
                    if link.secret]

    def set_autorouting(self, enabled: bool, callsign: str = None):
        with self._lock:
            if callsign:
                self._autorouting_nodes[callsign.upper()] = enabled
            else:
                self._autorouting_global = enabled

    def get_autorouting(self, callsign: str = None) -> bool:
        with self._lock:
            if callsign:
                c = callsign.upper()
                if c in self._autorouting_nodes:
                    return self._autorouting_nodes[c]
            return self._autorouting_global

    def get_autorouting_status(self) -> dict:
        with self._lock:
            return {
                'global': self._autorouting_global,
                'per_node': dict(self._autorouting_nodes),
            }

    def add_linkcheck(self, callsign: str, port: int = 0, interval: int = 10,
                      timeout: int = 3, proto: str = 'NET/ROM'):
        with self._lock:
            c = callsign.upper()
            if c in self._linkcheck_entries:
                entry = self._linkcheck_entries[c]
                entry.port = port
                entry.interval = interval
                entry.timeout = timeout
                entry.proto = proto
            else:
                self._linkcheck_entries[c] = LinkCheckEntry(
                    callsign, port, interval, timeout, proto,
                )

    def remove_linkcheck(self, callsign: str):
        with self._lock:
            self._linkcheck_entries.pop(callsign.upper(), None)

    def get_linkcheck_entries(self) -> list:
        with self._lock:
            return [e.to_dict() for e in self._linkcheck_entries.values()]

    def set_linkcheck_enabled(self, enabled: bool):
        with self._lock:
            self._linkcheck_enabled = enabled

    def get_linkcheck_status(self) -> dict:
        with self._lock:
            return {
                'enabled': self._linkcheck_enabled,
                'interval': self._linkcheck_interval,
                'entries': [e.to_dict() for e in self._linkcheck_entries.values()],
            }

    def linkcheck_tick(self) -> list:
        now = time.time()
        checks = []
        with self._lock:
            if not self._linkcheck_enabled:
                return checks
            for entry in self._linkcheck_entries.values():
                elapsed = now - entry.last_check
                if elapsed >= entry.interval * 60:
                    checks.append(entry)
                    entry.last_check = now
                    entry.missed += 1
                    if entry.missed >= entry.timeout:
                        entry.alive = False
        return checks

    def linkcheck_rx(self, callsign: str):
        with self._lock:
            c = callsign.upper()
            entry = self._linkcheck_entries.get(c)
            if entry:
                entry.missed = 0
                entry.alive = True
                entry.last_rtt = time.time() - entry.last_check

    def mh_add(self, callsign: str, alias: str = '', port: int = 0,
               quality: int = 100, heard_via: str = ''):
        now = time.time()
        with self._lock:
            c = callsign.upper()
            if c in self._mh_list:
                entry = self._mh_list[c]
                entry.last_heard = now
                entry.heard_count += 1
                entry.quality = max(entry.quality, quality)
                if alias:
                    entry.alias = alias.upper()[:6]
                if heard_via:
                    entry.heard_via = heard_via.upper()
            else:
                if len(self._mh_list) >= self._mh_max_entries:
                    oldest = min(self._mh_list.keys(),
                                 key=lambda k: self._mh_list[k].last_heard)
                    del self._mh_list[oldest]
                self._mh_list[c] = MhListEntry(
                    callsign, alias, port, quality, heard_via,
                )
            if self._mh_autolink_enabled and not self.is_local_node(c):
                entry = self._mh_list[c]
                if entry.heard_count < self._mh_min_heard_count:
                    return
                if self._mh_min_heard_window > 0:
                    if (now - entry.first_heard) < self._mh_min_heard_window * 60:
                        return
                if self._mh_deny_prefixes:
                    if any(c.startswith(p.upper()) for p in self._mh_deny_prefixes):
                        return
                if self._mh_allow_prefixes:
                    if not any(c.startswith(p.upper()) for p in self._mh_allow_prefixes):
                        return
                self.add_local_link(
                    callsign=callsign, port=port, quality=quality,
                    broadcast=False, autolink=True, mh_source=True,
                )

    def mh_age_out(self, max_age_minutes: int = None):
        now = time.time()
        limit = (max_age_minutes or self._mh_age_limit) * 60
        with self._lock:
            aged = [c for c, e in self._mh_list.items()
                    if (now - e.last_heard) > limit]
            for c in aged:
                del self._mh_list[c]
                if c in self._local_links and self._local_links[c].mh_source:
                    del self._local_links[c]

    def get_mh_list(self) -> list:
        with self._lock:
            return [e.to_dict() for e in self._mh_list.values()]

    def add_blacklist(self, callsign: str, reason: str = ""):
        with self._lock:
            entry = {'callsign': callsign.upper(), 'reason': reason}
            if entry not in self._blacklist:
                self._blacklist.append(entry)

    def remove_blacklist(self, callsign: str):
        with self._lock:
            self._blacklist = [e for e in self._blacklist
                               if e['callsign'] != callsign.upper()]

    def get_blacklist(self) -> list:
        with self._lock:
            return list(self._blacklist)

    def add_whitelist(self, callsign: str):
        with self._lock:
            c = callsign.upper()
            if c not in self._whitelist:
                self._whitelist.append(c)

    def remove_whitelist(self, callsign: str):
        with self._lock:
            self._whitelist = [c for c in self._whitelist
                               if c != callsign.upper()]

    def set_whitelist_enabled(self, enabled: bool):
        with self._lock:
            self._whitelist_enabled = enabled

    def get_whitelist(self) -> dict:
        with self._lock:
            return {
                'enabled': self._whitelist_enabled,
                'entries': list(self._whitelist),
            }

    def add_static_route(self, dest: str, via: str, port: int = 0,
                         proto: str = "NET/ROM", metric: int = 100):
        with self._lock:
            route = {
                'dest': dest.upper(),
                'via': via.upper(),
                'port': port,
                'protocol': proto.upper(),
                'metric': metric,
                'source': 'static',
            }
            existing = [r for r in self._static_routes if r['dest'] == dest.upper()]
            if existing:
                existing[0].update(route)
            else:
                self._static_routes.append(route)

    def remove_static_route(self, dest: str):
        with self._lock:
            self._static_routes = [r for r in self._static_routes
                                   if r['dest'] != dest.upper()]

    def get_static_routes(self) -> list:
        with self._lock:
            return list(self._static_routes)

    def get_static_route(self, dest: str) -> dict:
        with self._lock:
            for r in self._static_routes:
                if r['dest'] == dest.upper():
                    return dict(r)
        return None

    def is_allowed(self, frame_conf: dict) -> bool:
        dest = frame_conf.get('to_call_str', '').upper()
        source = frame_conf.get('from_call_str', '').upper()

        with self._lock:
            for entry in self._blacklist:
                bl = entry['callsign']
                if dest.startswith(bl) or source.startswith(bl):
                    logger.debug(f"[RouteFilter] Blacklisted: {dest}/{source} (rule: {bl})")
                    return False

            if self._whitelist_enabled and self._whitelist:
                dest_ok = any(dest.startswith(w) for w in self._whitelist)
                src_ok = any(source.startswith(w) for w in self._whitelist)
                if not (dest_ok or src_ok):
                    logger.debug(f"[RouteFilter] Not whitelisted: {dest}/{source}")
                    return False

        if not self.get_autorouting(source) or not self.get_autorouting(dest):
            logger.debug(f"[RouteFilter] AutoRouting disabled for {source}->{dest}")
            return False

        return True

    def is_excluded(self, dest: str) -> bool:
        dest = dest.upper()
        with self._lock:
            for entry in self._blacklist:
                if dest.startswith(entry['callsign']):
                    return True
        return False

    def load_from_config(self, routing_config):
        cfg = routing_config.get('filter', {})

        with self._lock:
            self._blacklist = [{'callsign': e.get('dest', '').upper(),
                                'reason': e.get('reason', '')}
                               for e in cfg.get('exclude_routes', [])]

            self._whitelist = [c.upper() for c in cfg.get('whitelist', [])]
            self._whitelist_enabled = cfg.get('whitelist_enabled', False)

            self._static_routes = []
            for sr in cfg.get('static_routes', []):
                self._static_routes.append({
                    'dest': sr.get('dest', '').upper(),
                    'via': sr.get('via', '').upper(),
                    'port': sr.get('port', 0),
                    'protocol': sr.get('proto', 'NET/ROM').upper(),
                    'metric': sr.get('metric', 100),
                    'source': 'static',
                })

            autorouting_cfg = routing_config.get('autorouting', {})
            self._autorouting_global = autorouting_cfg.get('enabled', True)
            self._autorouting_nodes = {}
            per_node = autorouting_cfg.get('per_node', {})
            for call, enabled in per_node.items():
                self._autorouting_nodes[call.upper()] = enabled

            linkcheck_cfg = routing_config.get('linkcheck', {})
            self._linkcheck_enabled = linkcheck_cfg.get('enabled', False)
            self._linkcheck_interval = linkcheck_cfg.get('interval', 10)
            self._linkcheck_entries = {}
            for e in linkcheck_cfg.get('stations', []):
                entry = LinkCheckEntry(
                    callsign=e.get('callsign', ''),
                    port=e.get('port', 0),
                    interval=e.get('interval', self._linkcheck_interval),
                    timeout=e.get('timeout', 3),
                    proto=e.get('proto', 'NET/ROM'),
                )
                self._linkcheck_entries[entry.callsign] = entry

            self._local_links = {}
            for ld in routing_config.get('local_links', []):
                link = LocalLink.from_dict(ld)
                self._local_links[link.callsign] = link

            mh_cfg = routing_config.get('mh_list', {})
            self._mh_autolink_enabled = mh_cfg.get('autolink', True)
            self._mh_max_entries = mh_cfg.get('max_entries', 50)
            self._mh_age_limit = mh_cfg.get('age_limit', 60)
            self._mh_min_heard_count = mh_cfg.get('min_heard_count', 1)
            self._mh_min_heard_window = mh_cfg.get('min_heard_window', 0)
            self._mh_allow_prefixes = [p.upper() for p in mh_cfg.get('allow_prefixes', [])]
            self._mh_deny_prefixes = [p.upper() for p in mh_cfg.get('deny_prefixes', [])]

        logger.info(f"[RouteFilter] Loaded {len(self._blacklist)} blacklist, "
                     f"{'enabled' if self._whitelist_enabled else 'disabled'} whitelist "
                     f"({len(self._whitelist)} entries), "
                     f"{len(self._static_routes)} static routes, "
                     f"{len(self._local_links)} local links, "
                     f"autorouting={'ON' if self._autorouting_global else 'OFF'}, "
                     f"linkcheck={'ON' if self._linkcheck_enabled else 'OFF'}")

    def get_status(self) -> dict:
        with self._lock:
            return {
                'blacklist': list(self._blacklist),
                'whitelist': {
                    'enabled': self._whitelist_enabled,
                    'entries': list(self._whitelist),
                },
                'static_routes': list(self._static_routes),
                'local_links': [link.to_dict() for link in self._local_links.values()],
                'autorouting': {
                    'global': self._autorouting_global,
                    'per_node': dict(self._autorouting_nodes),
                },
                'linkcheck': {
                    'enabled': self._linkcheck_enabled,
                    'interval': self._linkcheck_interval,
                    'entries': [e.to_dict() for e in self._linkcheck_entries.values()],
                },
                'mh_list': {
                    'autolink_enabled': self._mh_autolink_enabled,
                    'max_entries': self._mh_max_entries,
                    'age_limit': self._mh_age_limit,
                    'min_heard_count': self._mh_min_heard_count,
                    'min_heard_window': self._mh_min_heard_window,
                    'allow_prefixes': list(self._mh_allow_prefixes),
                    'deny_prefixes': list(self._mh_deny_prefixes),
                    'count': len(self._mh_list),
                },
            }
