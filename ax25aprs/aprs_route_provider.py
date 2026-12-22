"""
    PoPT - route audit provider 'aprs_routes': heard APRS paths per station (PRIO 73 R4,
    planung/ROUTEN_AUDIT/PLAN.md §2.3/§6, spec doc/specs/route_audit_spec.txt section 1).

    Sources, all read only, memory only:
      * E3 of the APRS node table (APRSmain.node_paths()): per station up to NODE_PATHS_MAX heard paths
        {key: [first, last, n, port]}; key = the digis that repeated the packet up to the last '*'
        without aliases ('D1,D2'), '' = direct, 'IS' = heard over the APRS-IS
      * the own APRS beacons (POPT_CFG aprs_beacons: be_via, be_wide, be_ports, be_symbol)
    One row per (station, path). A heard path runs from the station to us; the row shows it from us
    (reversed), like the AX.25 provider. APRS counts no connects: connects, ok and quality are None.
    facts() feeds the rules P1 (own beacon path longer than needed) and P2 (a digi carries most paths and
    is quiet). Display only: nothing here changes a beacon or the digipeater (sending behaviour).
    Core module: no Tk, Python >= 3.8.
"""
import time

from core.statistics.types import ColumnDef, Kpi, Table, TableDef

try:
    from core.statistics.provider import RouteProvider
except ImportError:                     # tree without route audit R1
    from core.statistics.provider import StatProvider as RouteProvider

PATH_IS = 'IS'                  # ax25aprs.aprs_node_tab.PATH_IS
IS_PORT = 'APRS-IS'             # port column of a path heard over the APRS-IS
SHARE_WINDOW = 86400.0          # digi_share counts the paths heard in the last 24 h
# APRS symbols of moving stations (APRS 1.0.1 appendix 2, primary table): P1 uses the New-N rule of thumb
# 'mobile WIDE1-1,WIDE2-1, fixed WIDE2-1' only when no echo of the own beacon was heard
MOBILE_SYMBOLS = frozenset(('/<', '/=', '/>', '/C', '/F', '/O', '/P', '/R', '/S', '/U', '/X', '/Y', '/[',
                            '/^', '/a', '/b', '/e', '/f', '/g', '/j', '/k', '/p', '/s', '/u', '/v'))
_ALIASES = ('WIDE', 'TRACE', 'RELAY', 'TEMP')


def route_id(call: str, key: str) -> str:
    return f'{call}|{key}'


def split_id(rid: str):
    """ 'call|key' -> (call, key); key '' = direct """
    call, sep, key = str(rid or '').partition('|')
    return (call, key) if sep and call else ('', '')


def hops_of(key: str) -> list:
    """ path key -> digis from the station towards us ([] = direct or APRS-IS) """
    if not key or key == PATH_IS:
        return []
    return [hop for hop in key.split(',') if hop]


def beacon_path(cfg: dict) -> list:
    """ the path the beacon task sends (schedule/tasks/APRSbeaconTask: be_via split + WIDEn-n of be_wide) """
    via = [hop for hop in str(cfg.get('be_via', '') or '').replace(',', ' ').split(' ') if hop]
    try:
        wide = int(cfg.get('be_wide', 0) or 0)
    except (TypeError, ValueError):
        wide = 0
    if wide:
        via.append(f'WIDE{wide}-{wide}')
    return [hop.upper() for hop in via]


def path_hops(path: list) -> int:
    """ hops a path asks for: WIDEn-N counts N, every other entry (fixed digi, WIDE1-1) one """
    total = 0
    for hop in path:
        name, _sep, ssid = hop.partition('-')
        if name.startswith(_ALIASES) and name[-1:].isdigit() and ssid.isdigit():
            total += int(ssid)
        else:
            total += 1
    return total


class APRSRoutesProvider(RouteProvider):
    id = 'aprs_routes'
    title_key = 'ra_kind_aprs'
    order = 25
    public = False                  # call signs of stations and digis
    area = 'routes'
    route_kind = 'aprs'

    def __init__(self, get_ais, get_beacons=None, get_ports=None, get_own_calls=None, clock=time.time):
        """ get_ais() -> APRSmain or None (node_paths()); get_beacons() -> {call: beacon cfg};
            get_ports() -> {port_id: port}; get_own_calls() -> own call signs """
        self._get_ais = get_ais
        self._get_beacons = get_beacons or (lambda: {})
        self._get_ports = get_ports or (lambda: {})
        self._get_own = get_own_calls or (lambda: [])
        self._clock = clock

    # ---------------------------------------------------------------- helpers
    def _ais(self):
        try:
            return self._get_ais()
        except Exception:  # noqa: BLE001 - no APRS: the window shows nothing
            return None

    def _nodes(self) -> dict:
        ais = self._ais()
        if not hasattr(ais, 'node_paths'):
            return {}
        try:
            return ais.node_paths() or {}
        except Exception:  # noqa: BLE001 - hub logs provider errors; an empty table is the answer
            return {}

    def _port_name(self, port_id) -> str:
        if str(port_id) == 'I-NET':
            return IS_PORT
        try:
            port = (self._get_ports() or {}).get(port_id)
        except Exception:  # noqa: BLE001 - no port table: the column shows only the number
            port = None
        name = getattr(port, 'portname', '') or ''
        return f'{port_id} {name}'.strip() if port_id not in ('', None) else ''

    def _own(self) -> set:
        try:
            return {str(c).upper() for c in self._get_own() or []}
        except Exception:  # noqa: BLE001 - no config: no own calls, no echo
            return set()

    # ---------------------------------------------------------------- description
    def available(self):
        if not hasattr(self._ais(), 'node_paths'):
            return False, 'stat_aprs_no_station'
        return True, ''

    def tables(self):
        return [TableDef('routes', 'ra_t_routes', [
            ColumnDef('target', 'ra_c_target', 'text', cli_label='Target'),
            ColumnDef('path', 'ra_c_path', 'text', cli_label='Path'),
            ColumnDef('port', 'ra_c_port', 'text', cli_label='Port'),
            ColumnDef('last', 'ra_c_last', 'time', cli_label='Last'),
            ColumnDef('heard', 'ra_c_heard', 'time', cli_label='Heard'),
            ColumnDef('connects', 'ra_c_connects', 'count', cli_label='Connects'),
            ColumnDef('ok', 'ra_c_ok', 'count', cli_label='OK'),
            ColumnDef('quality', 'ra_c_quality', 'percent', cli_label='Quality')], public=False)]

    # ---------------------------------------------------------------- reading
    def _rows(self, start, end, filters=None) -> list:
        filters = filters or {}
        want_port = str(filters.get('port') or '')
        needle = str(filters.get('search') or '').strip().upper()
        rows = []
        for call, node in self._nodes().items():
            for key, rec in (node.get('paths') or {}).items():
                first, last, _n, port_id = (list(rec) + [None] * 4)[:4]
                if last is None or last < start or (first or 0) >= end:
                    continue
                hops = hops_of(key)
                port = IS_PORT if key == PATH_IS else self._port_name(port_id)
                if want_port and want_port not in (str(port_id), port):
                    continue
                if needle and needle not in str(call).upper() and not any(needle in h for h in hops):
                    continue
                rows.append([route_id(call, key), call, list(reversed(hops)), port, last, last, None, None, None])
        rows.sort(key=lambda r: (r[1], -(r[4] or 0)))
        return rows

    # ---------------------------------------------------------------- RouteProvider
    def routes(self, start, end, filters=None):
        if not hasattr(self._ais(), 'node_paths'):
            return None
        return Table('routes', self._rows(start, end, filters))

    def route_detail(self, rid, start, end):
        call, key = split_id(rid)
        if not call:
            return None
        node = self._nodes().get(call)
        rec = ((node or {}).get('paths') or {}).get(key)
        if not rec:
            return None
        first, last, frames, port_id = (list(rec) + [None] * 4)[:4]
        hops = list(reversed(hops_of(key)))
        rows = [[first, 'ra_d_path_first', {}], [last, 'ra_d_heard_n', {'n': frames}]]
        facts = {'port': IS_PORT if key == PATH_IS else self._port_name(port_id), 'frames': frames,
                 'first_heard': first, 'is': key == PATH_IS, 'direct': key == ''}
        return {'chain': ['*'] + hops + [call], 'rows': rows, 'facts': facts}

    def kpis(self, start, end):
        if not hasattr(self._ais(), 'node_paths'):
            return []
        rows = self._rows(start, end)
        via = [r for r in rows if r[2]]
        return [Kpi('routes', 'ra_k_routes', float(len(rows)), 'count', cli_label='Routes', public=False),
                Kpi('via_digi', 'ra_k_via_digi', float(len(via)), 'count', cli_label='Via digi', public=False)]

    # ---------------------------------------------------------------- rules P1 / P2
    def facts(self):
        """ P1 'own_beacon_paths': [{'call', 'port', 'path' ('WIDE1-1,WIDE2-1'), 'hops' (hops the path asks
        for), 'echo_hops' (most digis an echo of the own call came back over on that port, None = no echo
        heard), 'fixed' (symbol of a fixed station)}] of the enabled beacons;
        P2 'digi_share': {digi: share 0..1 of the RF paths heard in the last 24 h that it repeated},
        'digi_last': {digi: epoch it was last heard (as a station or in a path)}. Memory only. """
        now = self._clock()
        nodes = self._nodes()
        own = self._own()
        echo = {}           # (call, port_id) -> most digis of an echo
        share, last_seen, total = {}, {}, 0
        for call, node in nodes.items():
            call_u = str(call).upper()
            if node.get('rx_time'):
                last_seen[call_u] = max(last_seen.get(call_u, 0.0), node['rx_time'])
            for key, rec in (node.get('paths') or {}).items():
                if key == PATH_IS:
                    continue
                first, last, _n, port_id = (list(rec) + [None] * 4)[:4]
                hops = hops_of(key)
                for hop in hops:
                    last_seen[hop] = max(last_seen.get(hop, 0.0), last or 0.0)
                if call_u in own and hops:
                    slot = (call_u, port_id)
                    echo[slot] = max(echo.get(slot, 0), len(hops))
                if last is not None and last >= now - SHARE_WINDOW:
                    total += 1
                    for hop in set(hops):
                        share[hop] = share.get(hop, 0) + 1
        beacons = []
        try:
            cfgs = self._get_beacons() or {}
        except Exception:  # noqa: BLE001 - no beacon config: P1 has nothing to check
            cfgs = {}
        for call, cfg in sorted(cfgs.items()):
            if not cfg.get('be_enabled') or cfg.get('be_from', 'NOCALL') == 'NOCALL':
                continue
            path = beacon_path(cfg)
            symbol = str(cfg.get('be_symbol', '') or '')[:2]
            sender = str(cfg.get('be_from', call)).upper()
            for port_id in cfg.get('be_ports', []) or []:
                beacons.append({'call': sender, 'port': self._port_name(port_id), 'path': ','.join(path),
                                'hops': path_hops(path), 'echo_hops': echo.get((sender, port_id)),
                                'fixed': symbol not in MOBILE_SYMBOLS})
        return {'kind': self.route_kind,
                'own_beacon_paths': beacons,
                'digi_share': {d: round(n / total, 3) for d, n in sorted(share.items())} if total else {},
                'digi_last': {d: last_seen[d] for d in sorted(share) if d in last_seen}}


def make(popt_core):
    if popt_core is None:
        return None

    def ais():
        return popt_core.get_aprs_ais() if hasattr(popt_core, 'get_aprs_ais') else None

    def beacons():
        from cfg.popt_config import POPT_CFG
        return POPT_CFG.get_APRS_beacon_cfg()

    def own():
        from cfg.popt_config import POPT_CFG
        return POPT_CFG.get_stat_CFG_keys()

    def ports():
        return dict(popt_core.port_manager.ax25_ports)
    return APRSRoutesProvider(get_ais=ais, get_beacons=beacons, get_ports=ports, get_own_calls=own)
