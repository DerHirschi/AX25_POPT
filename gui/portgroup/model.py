"""Port group window, Tk-free part (PRIO 12, D3; sketch DEV-GUI/berichte/SKIZZE_PORTGRUPPE_FENSTER.md).

GroupForm holds the groups being edited (form ids, not primary ports: the primary can change in the form)
and checks them with validate_groups() of DEV-AX25. The row functions turn PortGroup.snapshot() and
PortGroup.station_rows() into table rows. Texts come through tr(key) -> str, so this module needs no Tk
and no string table.
"""
import re
from collections import OrderedDict

from ax25.ax25_ports.port_group_const import (    # constants without the group lock (R60)
    DISTANCE_FALLBACK_MODES,
    GROUP_LIMITS,
    PORTGROUP_RADIO_TYPES,
    PORTGROUP_TX_MODES,
    WARN_DOWN,
    WARN_LATE_COPY,
    WARN_LATE_ECHO,
    WARN_SILENT,
)
from ax25.ax25_ports.port_group_model import (    # R61: without the group lock and logic
    default_group_cfg,
    normalize_group_cfg,
    validate_groups,
)

TX_MODES = PORTGROUP_TX_MODES
FALLBACK_MODES = DISTANCE_FALLBACK_MODES
LIMITS = GROUP_LIMITS
DIST_MAX_KM = 20000

LEVEL_ERROR = 'error'
LEVEL_WARN = 'warn'

# validate_groups() texts (English, DEV-AX25) -> string table key; the captured part fills '{}'.
# A text that matches none of them is shown as it is.
_CHECK_TEXTS = (
    (re.compile(r'^Port group -?\d+: no primary port$'), 'pg_err_no_primary'),
    (re.compile(r'^Port group -?\d+: primary port must not be rx only$'), 'pg_err_primary_rx_only'),
    (re.compile(r'^Port group -?\d+: no radio port: (.+)$'), 'pg_err_no_radio'),
    (re.compile(r'^Port group -?\d+: port (.+) not running, left out$'), 'pg_warn_missing'),
    (re.compile(r'^Port group -?\d+: less than 2 ports$'), 'pg_err_less_2'),
    (re.compile(r'^Port group -?\d+: primary port not running, port (\d+) stands in$'), 'pg_warn_stand_in'),
    (re.compile(r'^Port group -?\d+: port already in another group: (.+)$'), 'pg_err_twice'),
)
_TWICE = re.compile(r'^Port group (-?\d+): port already in another group: ')

WARN_KEYS = {
    WARN_DOWN: 'pg_w_down',
    WARN_SILENT: 'pg_w_silent',
    WARN_LATE_COPY: 'pg_w_late_copy',
    WARN_LATE_ECHO: 'pg_w_late_echo',
}
REASON_KEYS = {
    'station': 'pg_rs_station',
    'held': 'pg_rs_held',
    'fixed': 'pg_rs_fixed',
    'first_rx': 'pg_rs_first_rx',
    'last_rx': 'pg_rs_last_rx',
    'best': 'pg_rs_best',
    'distance': 'pg_rs_distance',
    'primary': 'pg_rs_primary',
}
STATUS_COLUMNS = ('port', 'name', 'role', 'rx', 'first', 'dup', 'only_here', 'echo', 'tx', 'tx_wait', 'state')
STATION_COLUMNS = ('call', 'heard', 'first_port', 'tx_port', 'reason', 'fixed', 'dist', 'age')


def _int(val, default=-1):
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def check_text(text: str, tr) -> str:
    """ A validate_groups() text in the GUI language """
    for pattern, key in _CHECK_TEXTS:
        found = pattern.match(str(text))
        if found:
            return tr(key).format(*found.groups())
    return str(text)


def port_list(port_cfgs: dict):
    """ ([{port, name, typ}] of the configured radio ports, sorted; [ids] of the other ports) """
    radio, other = [], []
    for key, cfg in dict(port_cfgs or {}).items():
        port_id = _int(key)
        if port_id < 0:
            continue
        cfg = dict(cfg or {})
        typ = str(cfg.get('parm_PortTyp', '') or '').upper()
        if typ in PORTGROUP_RADIO_TYPES:
            radio.append(dict(port=port_id, name=str(cfg.get('parm_PortName', '') or ''), typ=typ))
        else:
            other.append(port_id)
    radio.sort(key=lambda r: r['port'])
    return radio, sorted(other)


def port_types(port_cfgs: dict) -> dict:
    """ {port_id: type} of all configured ports, for validate_groups() """
    out = {}
    for key, cfg in dict(port_cfgs or {}).items():
        port_id = _int(key)
        if port_id >= 0:
            out[port_id] = str(dict(cfg or {}).get('parm_PortTyp', '') or '')
    return out


class GroupForm:
    """ The groups being edited. Every change goes through normalize_group_cfg(), so the form never
    holds a value the core would change on load. """

    def __init__(self, groups_cfg: dict, port_cfgs: dict):
        self.ports, self.other_ports = port_list(port_cfgs)
        self.port_types = port_types(port_cfgs)
        self.groups = OrderedDict()
        self._next = 1
        for key in sorted(dict(groups_cfg or {}), key=lambda k: _int(k)):
            self._add(normalize_group_cfg(groups_cfg[key]))
        self.saved = {}
        self._saved_prim = {}
        self.mark_saved()

    def _add(self, cfg: dict) -> int:
        gid = self._next
        self._next += 1
        self.groups[gid] = cfg
        return gid

    # ------------------------------------------------------------ groups
    def ids(self) -> list:
        return list(self.groups)

    def cfg(self, gid: int) -> dict:
        return self.groups[gid]

    def label(self, gid: int, tr) -> str:
        cfg = self.groups[gid]
        prim = cfg['primary']
        port = tr('pg_port').format(prim) if prim >= 0 else tr('pg_no_primary')
        return f"{cfg['name']} ({port})" if cfg['name'] else port

    def owner(self, port_id: int, gid: int = None):
        """ Form id of the other group that has port_id as member, else None """
        for other, cfg in self.groups.items():
            if other != gid and port_id in cfg['members']:
                return other
        return None

    def free_ports(self, gid: int = None) -> list:
        return [r['port'] for r in self.ports if self.owner(r['port'], gid) is None]

    def add(self, name: str = ''):
        """ New group with the first free radio port as primary; None when no port is free """
        free = self.free_ports()
        if not free:
            return None
        cfg = default_group_cfg()
        cfg.update(name=name, primary=free[0], members=[free[0]])
        return self._add(normalize_group_cfg(cfg))

    def remove(self, gid: int):
        self.groups.pop(gid, None)

    def _set(self, gid: int, cfg: dict):
        self.groups[gid] = normalize_group_cfg(cfg)

    # ------------------------------------------------------------ members
    def set_member(self, gid: int, port_id: int, on: bool) -> bool:
        cfg = dict(self.groups[gid])
        members = list(cfg['members'])
        if on:
            if port_id in members or self.owner(port_id, gid) is not None:
                return False
            members.append(port_id)
            if cfg['primary'] < 0:
                cfg['primary'] = port_id
        else:
            if port_id not in members:
                return False
            members.remove(port_id)
            if cfg['primary'] == port_id:
                senders = [p for p in members if p not in cfg['rx_only']]
                cfg['primary'] = senders[0] if senders else -1
            cfg['rx_only'] = [p for p in cfg['rx_only'] if p != port_id]
            cfg['station_tx'] = {c: p for c, p in cfg['station_tx'].items() if p != port_id}
            if cfg['tx_fixed'] == port_id:
                cfg['tx_fixed'] = -1
        cfg['members'] = members
        self._set(gid, cfg)
        return True

    def set_rx_only(self, gid: int, port_id: int, on: bool) -> bool:
        cfg = dict(self.groups[gid])
        if port_id not in cfg['members'] or (on and port_id == cfg['primary']):
            return False
        rx_only = [p for p in cfg['rx_only'] if p != port_id]
        if on:
            rx_only.append(port_id)
            cfg['station_tx'] = {c: p for c, p in cfg['station_tx'].items() if p != port_id}
            if cfg['tx_fixed'] == port_id:
                cfg['tx_fixed'] = -1
        cfg['rx_only'] = rx_only
        self._set(gid, cfg)
        return True

    def set_primary(self, gid: int, port_id: int) -> bool:
        cfg = dict(self.groups[gid])
        if self.owner(port_id, gid) is not None:
            return False
        members = list(cfg['members'])
        if port_id not in members:
            members.append(port_id)
        cfg.update(primary=port_id, members=members, rx_only=[p for p in cfg['rx_only'] if p != port_id])
        self._set(gid, cfg)
        return True

    def senders(self, gid: int) -> list:
        cfg = self.groups[gid]
        return [p for p in cfg['members'] if p not in cfg['rx_only']]

    # ------------------------------------------------------------ fields
    def set_field(self, gid: int, key: str, value):
        """ Sets one setting; numbers are clamped like the core does. Returns the stored value. """
        cfg = dict(self.groups[gid])
        if key == 'name':
            cfg['name'] = str(value or '').strip()
        elif key in ('tx_mode', 'distance_fallback'):
            cfg[key] = str(value)
        elif key == 'tx_fixed':
            cfg[key] = _int(value)
        elif key in LIMITS:
            cfg[key] = _int(value, cfg[key])
        else:
            raise KeyError(key)
        self._set(gid, cfg)
        return self.groups[gid][key]

    def set_dist(self, gid: int, port_id: int, min_km, max_km):
        """ Distance band of a member for tx_mode 'distance'; max_km <= 0 = no limit """
        cfg = dict(self.groups[gid])
        bands = dict(cfg['dist_km'])
        low = min(max(_int(min_km, 0), 0), DIST_MAX_KM)
        high = min(max(_int(max_km, 0), 0), DIST_MAX_KM)
        if low == 0 and high == 0:
            bands.pop(port_id, None)
        else:
            bands[port_id] = [low, high]
        cfg['dist_km'] = bands
        self._set(gid, cfg)
        return self.groups[gid]['dist_km'].get(port_id, [0, 0])

    def set_station_tx(self, gid: int, call: str, port_id) -> bool:
        """ Station always over port_id (a member able to send); port_id None removes the entry """
        cfg = dict(self.groups[gid])
        call = str(call or '').strip().upper()
        if not call:
            return False
        station_tx = dict(cfg['station_tx'])
        if port_id is None:
            if station_tx.pop(call, None) is None:
                return False
        elif port_id in self.senders(gid):
            station_tx[call] = port_id
        else:
            return False
        cfg['station_tx'] = station_tx
        self._set(gid, cfg)
        return True

    # ------------------------------------------------------------ rows
    def member_rows(self, gid: int, tr) -> list:
        """ One row per configured radio port: is it a member, the primary, rx only, its distance band,
        and the other group it is in (then it can not be chosen) """
        cfg = self.groups[gid]
        rows = []
        for port in self.ports:
            port_id = port['port']
            other = self.owner(port_id, gid)
            rows.append(dict(port=port_id, name=port['name'], typ=port['typ'],
                             member=port_id in cfg['members'], primary=port_id == cfg['primary'],
                             rx_only=port_id in cfg['rx_only'],
                             dist=list(cfg['dist_km'].get(port_id, [0, 0])),
                             used_by=tr('pg_in_group').format(self.label(other, tr)) if other is not None else ''))
        # members whose port is not a configured radio port any more (deleted, type changed)
        known = {p['port'] for p in self.ports}
        for port_id in cfg['members']:
            if port_id not in known:
                rows.append(dict(port=port_id, name='', typ=self.port_types.get(port_id, ''), member=True,
                                 primary=port_id == cfg['primary'], rx_only=port_id in cfg['rx_only'],
                                 dist=list(cfg['dist_km'].get(port_id, [0, 0])), used_by=tr('pg_not_radio')))
        return rows

    # ------------------------------------------------------------ check / save
    def check(self, tr) -> list:
        """ [(gid, level, text)]: errors stop saving, warnings do not """
        out = []
        for gid, cfg in self.groups.items():
            if cfg['primary'] < 0:
                out.append((gid, LEVEL_ERROR, tr('pg_err_no_primary')))
                continue
            warnings = []
            _valid, errors = validate_groups({gid: cfg}, self.port_types, warnings)
            out += [(gid, LEVEL_ERROR, check_text(e, tr)) for e in errors]
            out += [(gid, LEVEL_WARN, check_text(w, tr)) for w in warnings]
            if cfg['tx_mode'] == 'fixed' and cfg['tx_fixed'] not in self.senders(gid):
                out.append((gid, LEVEL_WARN, tr('pg_warn_fixed')))
        # ports in two groups (only an old config can have that: the form does not allow it)
        by_primary = {cfg['primary']: gid for gid, cfg in self.groups.items()}
        _valid, errors = validate_groups(self.to_cfg(), self.port_types)
        for text in errors:
            found = _TWICE.match(text)
            if found:
                out.append((by_primary.get(_int(found.group(1))), LEVEL_ERROR, check_text(text, tr)))
        return out

    def can_save(self, tr) -> bool:
        return not any(level == LEVEL_ERROR for _gid, level, _text in self.check(tr))

    def to_cfg(self) -> dict:
        """ {primary: cfg} as POPT_CFG.set_portGroup_CFG() takes it (groups without primary left out) """
        out = {}
        for cfg in self.groups.values():
            if cfg['primary'] >= 0 and cfg['primary'] not in out:
                out[cfg['primary']] = normalize_group_cfg(cfg)
        return out

    def changed(self) -> bool:
        return self.to_cfg() != self.saved or len(self.groups) != len(self.saved)

    def mark_saved(self):
        self.saved = self.to_cfg()
        self._saved_prim = {gid: cfg['primary'] for gid, cfg in self.groups.items() if cfg['primary'] >= 0}

    def saved_primary(self, gid):
        """ Primary port of the group as last saved (the running group has it as cfg_primary), else None """
        return self._saved_prim.get(gid)


# ---------------------------------------------------------------- status / stations
def fmt_secs(secs) -> str:
    if secs is None:
        return ''
    secs = max(int(secs), 0)
    if secs < 120:
        return f'{secs} s'
    if secs < 7200:
        return f'{secs // 60} min'
    if secs < 2 * 86400:
        return f'{secs // 3600} h'
    return f'{secs // 86400} d'


def warn_text(warn: dict, tr) -> str:
    key = WARN_KEYS.get(warn.get('code'))
    if key is None:
        return str(warn.get('code', ''))
    value = warn.get('value')
    if warn.get('code') == WARN_SILENT:
        value = fmt_secs(value) if value is not None else '-'
    return tr(key).format(value)


def status_head(snap: dict, tr) -> str:
    """ One line above the member table: primary (or who stands in), TX mode, stations, who is on air """
    parts = []
    prim, cfg_prim = snap.get('primary'), snap.get('cfg_primary', snap.get('primary'))
    if cfg_prim is not None and cfg_prim != prim:
        parts.append(tr('pg_stand_in').format(prim, cfg_prim))
    else:
        parts.append(tr('pg_primary_is').format(prim))
    parts.append(tr('pg_tx_mode_is').format(tr('pg_mode_' + str(snap.get('tx_mode', 'primary')))))
    parts.append(tr('pg_stations_n').format(snap.get('stations', 0)))
    air = snap.get('on_air')
    parts.append(tr('pg_on_air').format(air) if air is not None else tr('pg_quiet'))
    return ' · '.join(parts)


def status_rows(snap: dict, names: dict, tr) -> list:
    """ (iid, values, tags) per member for SortableTree.set_rows; tags: 'up' on air, 'wait' warning """
    warns = {}
    for warn in snap.get('warn') or []:
        warns.setdefault(warn.get('port'), []).append(warn_text(warn, tr))
    rows = []
    for mem in snap.get('members') or []:
        port_id = mem.get('port')
        if port_id == snap.get('primary'):
            role = tr('pg_role_primary')
        elif mem.get('rx_only'):
            role = tr('pg_role_rx_only')
        else:
            role = tr('pg_role_sender')
        state = list(warns.get(port_id, []))
        if port_id == snap.get('on_air'):
            state.insert(0, tr('pg_sending'))
        tags = ('down',) if any(w.get('code') == WARN_DOWN and w.get('port') == port_id
                                for w in snap.get('warn') or []) \
            else ('wait',) if warns.get(port_id) else ('up',) if port_id == snap.get('on_air') else ()
        rows.append((port_id, (port_id, names.get(port_id, ''), role,
                               mem.get('rx', 0), mem.get('first', 0), mem.get('dup', 0), mem.get('only_here', 0),
                               mem.get('echo', 0), mem.get('tx', 0), mem.get('tx_wait', 0), ', '.join(state)),
                     tags))
    return rows


def _port_counts(counts: dict) -> str:
    return ', '.join(f'{p} ({n})' for p, n in sorted(dict(counts or {}).items()))


def reason_text(reason, tx_mode, tr) -> str:
    """ text of the column 'reason'; 'primary' outside mode primary is the fallback (nothing heard yet, too few
    frames for 'best', or the chosen port can not send) - AX25>GUI-9 """
    if reason == 'primary' and tx_mode not in (None, '', 'primary'):
        return tr('pg_rs_primary_fb')
    return tr(REASON_KEYS[reason]) if reason in REASON_KEYS else str(reason)


def station_rows(rows: list, station_tx: dict, tr, tx_mode=None) -> list:
    """ (iid, values, tags) per station heard by the group; tag 'static' for a fixed assignment;
    tx_mode of the group: 'primary' as reason is shown as fallback when the mode is another one """
    out = []
    station_tx = {str(k).upper(): v for k, v in dict(station_tx or {}).items()}
    for row in rows or []:
        call = str(row.get('call', ''))
        reason = row.get('tx_reason', '')
        fixed = station_tx.get(call.upper())
        dist = row.get('dist_km')
        out.append((call, (call, _port_counts(row.get('ports')), '' if row.get('first_port') is None else
                           row.get('first_port'), row.get('tx_port', ''),
                           reason_text(reason, tx_mode, tr),
                           '' if fixed is None else fixed, '' if dist is None else f'{dist:.0f} km',
                           fmt_secs(row.get('age_s'))),
                    ('static',) if fixed is not None else ()))
    return out
