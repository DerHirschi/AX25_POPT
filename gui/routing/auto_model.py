"""
Tk-free parts of the autorouting GUI (TNN PORT L4AUTO, core/routing/auto_route.py):
texts of the port modes, refusal reasons and the 'Auto' column, the rows of the refused
stations and the draft block routing['auto'] built from the widget values.

`get` is the string-table lookup of the window (key -> text).
"""
from __future__ import annotations
from core.routing.config import AUTO_LIMITS, AUTO_MODES, AUTO_SWITCHES

MODE_TYPE = {1: 'N-', 2: 'I', 3: 'F', 4: 'N'}    # link dialog type for a port mode
REASONS = ('too_far', 'unknown_distance', 'max_links', 'configured', 'mode', 'off', 'own')
SOURCES = ('link', 'nodes')


def mode_texts(get) -> list[str]:
    """Combobox values, index = mode 0..4 (off, THENET, INP, FlexNet, all)."""
    return [get(f'rt_auto_mode_{mode}') for mode in AUTO_MODES]


def km_text(get, km) -> str:
    return get('rt_auto_km_unknown') if km is None else f'{float(km):.0f} km'


def source_text(get, source: str) -> str:
    return get(f'rt_auto_src_{source}') if source in SOURCES else str(source or '-')


def reason_text(get, reason: str) -> str:
    return get(f'rt_auto_reason_{reason}') if reason in REASONS else str(reason or '-')


def lock_text(get, peer: dict) -> str:
    """Locks of an auto link against all other links (auto cfg lock_export / lock_transit):
    empty when it has none."""
    export, transit = bool(peer.get('lock_export_all')), bool(peer.get('lock_transit_all'))
    if export and transit:
        return get('rt_auto_locked_both')
    if export:
        return get('rt_auto_locked_export')
    if transit:
        return get('rt_auto_locked_transit')
    return ''


def peer_auto_text(get, peer: dict) -> str:
    """'Auto' column of the links tab: empty for configured links."""
    if not peer.get('auto'):
        return ''
    text = get('rt_auto_col').format(km=km_text(get, peer.get('auto_km')),
                                     source=source_text(get, peer.get('auto_source', '')))
    locks = lock_text(get, peer)
    return f'{text}, {locks}' if locks else text


def refused_rows(get, auto: dict, fmt_age) -> list[tuple]:
    """(iid, values, tags) of the refused stations, newest first."""
    rows = []
    for item in sorted(auto.get('refused', []), key=lambda r: r.get('last', 0), reverse=True):
        rows.append((f"{item['call']}|{item['port_id']}", (
            item['call'], item['port_id'], reason_text(get, item.get('reason', '')),
            km_text(get, item.get('km')), source_text(get, item.get('source', '')), item.get('count', 0),
            fmt_age(item.get('first', 0)), fmt_age(item.get('last', 0))), ('wait',)))
    return rows


def auto_info(get, auto: dict) -> str:
    """Line above the refused stations: off, or links added / active / refused."""
    cfg = auto.get('cfg') or {}
    if not cfg.get('ports'):
        return get('rt_auto_info_off')
    return get('rt_auto_info').format(ports=' '.join(f'{p}:{get(f"rt_auto_mode_{m}")}'
                                                     for p, m in sorted(cfg['ports'].items())),
                                      active=len(auto.get('links', [])), max=cfg.get('max_links', 0),
                                      added=auto.get('added', 0), refused=len(auto.get('refused', [])))


def collect_auto(base: dict, port_modes: dict, values: dict) -> dict:
    """routing['auto'] of the draft: `base` (the draft's block) with the port modes
    {port_id: mode} of the widgets (0 = off: the port is left out) and the raw values of
    the limits / switches (validate() checks the ranges, normalize clamps them)."""
    auto = dict(base or {})
    ports = {int(p): int(m) for p, m in dict(auto.get('ports', {}) or {}).items()}
    for port_id, mode in port_modes.items():
        if int(mode):
            ports[int(port_id)] = int(mode)
        else:
            ports.pop(int(port_id), None)
    auto['ports'] = ports
    for key in AUTO_LIMITS:
        if key in values:
            auto[key] = values[key]
    for key in AUTO_SWITCHES:
        if key in values:
            auto[key] = bool(values[key])
    if 'ctext_hold' in values:
        # C-Text hold per port: '' = by the port (no entry), else the raw value (validate checks it)
        auto['ctext_hold'] = {int(pid): raw for pid, raw in dict(values['ctext_hold']).items()
                              if str(raw).strip() != ''}
    return auto


def link_from_auto(peer: dict) -> dict:
    """Prefill of the link dialog 'keep as configured link' (call, port, type of the auto link)."""
    return dict(call=peer['call'], alias=peer.get('alias', ''), port_id=peer['port_id'],
                typ=peer.get('soll_typ') or peer.get('typ') or 'N', digis=list(peer.get('digis', []))[:2],
                info='')


def link_off_from_auto(peer):
    """'Link on/off' on an automatic link: the same link as configured, disabled link. A
    configured link of the same call/port always wins (auto_route.decide), so autorouting
    does not take the station again while the entry exists."""
    return dict(link_from_auto(peer), enabled=False)


def auto_iid(peer):
    """Row id of an automatic link in the configuration's link list."""
    return f"auto|{peer['call']}|{peer['port_id']}"


def is_auto_link(peer, snap):
    """True for a link autorouting added and still holds. The peer flag alone is not enough: a
    configured link that replaced an automatic one can keep the flag (the core reuses the peer
    object), so the snapshot's autorouting list decides when the snapshot has it."""
    if not peer.get('auto'):
        return False
    auto = (snap or {}).get('auto')
    if auto is None:
        return True
    return any(a['call'] == peer['call'] and int(a['port_id']) == int(peer['port_id'])
               for a in auto.get('links', []))


def auto_peers_for_config(snap, links):
    """Automatic links of the snapshot that have no configured link in the draft (yet):
    shown in Konfiguration › Node und Links so they can be kept or switched off."""
    have = {(lk['call'], int(lk['port_id'])) for lk in links}
    return [p for p in (snap or {}).get('peers', []) or []
            if is_auto_link(p, snap) and (p['call'], int(p['port_id'])) not in have]
