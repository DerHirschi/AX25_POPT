"""
Routing configuration (schema version 2) and migration of the older
'routing' block written by the first NetRom attempt.

Schema:
    routing = dict(
        version   = 2,
        enabled   = bool,
        node_call = str,        # must be a PoPT station with CLI type NODE
        alias     = str,        # node alias (TNN: ALIAS), max 6 chars
        params    = {...},      # TNN-like parameters, see constants.DEFAULT_PARAMS
        links     = [ {call, alias, typ, port_id, digis, hidden, enabled, axip_ip, axip_port, info,
                       constatus, no_export_via, no_transit_with, export_self_only, transit_self_only,
                       rx_gate, rx_timeout_min, bcast_nodes} ],
        local     = [ {call, alias, typ, hidden, enabled} ],   # own PoPT stations as local links
        auto      = {ports: {port_id: mode 0..4}, max_km, unknown, max_links, idle_min, ctext_hold: {port_id: s}}  # TNN L4AUTO
        debug     = {categories, frames, frame_calls, log_mb, log_files, anonymize}  # debug_log.py

External stations without NET/ROM (TNN: LINKS + L/L+ Port ALIAS:CALL Digis)
are ordinary entries in 'links' with typ L or L+.
    )
"""
from __future__ import annotations
import copy
import logging

from cfg.constant import CLI_TYP_NODE
from core.routing.bridge import getNew_bridge_cfg, normalize_bridge_cfg
from core.routing.debug_cfg import getNew_debug_cfg, normalize_debug_cfg
from core.routing.constants import DEFAULT_PARAMS, PARAM_LIMITS, PARAM_ZERO_OR_MIN, CODE_TYPES, LOCAL, LOCAL_M, LOCAL_P
from core.routing.constants import LINK_PAUSE_IP, LINK_PAUSE_RADIO
from core.routing.ip.ip_config import getNew_ip_cfg, normalize_ip_cfg

CFG_VERSION = 2
logger = logging.getLogger('PoPT')
# Revision of the params defaults. A config saved before a revision gets that revision's change once (the params are
# saved in full, so a default the sysop never touched is a saved value too):
#   1 (R42, dead interlink): the old defaults link_pause_max 1800 -> 0 (by the port type), link_sabm 5 -> 3; any
#     other value was set by the sysop and stays.
PARAMS_REV = 1
PARAMS_REV_CHANGES = {1: dict(link_pause_max=(1800, 0), link_sabm=(5, 3))}
LINK_TYPES = ('L', 'L+', 'L-', 'N-', 'N', 'N+', 'I', 'F')
LOCAL_LINK_TYPES = ('L', 'L+', 'L-')
# PRIO 112 addition (linkprobe_lmin.md 3.5): measure an L+ / L- link only after a frame of the peer was heard
RX_GATE_MODES = ('', 'ui', 'any')               # '' off (factory), 'ui' UI frames only, 'any' every frame
RX_GATE_TYPES = ('L+', 'L-')
RX_TIMEOUT_RANGE = (10, 1440)                   # minutes without a heard frame -> quality 0
RX_TIMEOUT_DEFAULT = 60


def getNew_routing_cfg() -> dict:
    return dict(
        version=CFG_VERSION,
        enabled=False,
        node_call='',
        alias='',
        params=dict(DEFAULT_PARAMS),
        params_rev=PARAMS_REV,
        links=[],
        local=[],
        bridge=getNew_bridge_cfg(),
        ip=getNew_ip_cfg(),
        check=getNew_check_cfg(),
        auto=getNew_auto_cfg(),
        debug=getNew_debug_cfg(),
        beacon=getNew_beacon_cfg(),
        route_quality={},
        axip_share=getNew_axip_share_cfg(),
        flap_damp=getNew_flap_damp_cfg(),
        stability=getNew_stability_cfg(),
        reach=getNew_reach_cfg(),
    )


# ---- flap damping for wobbly links (NETROM-110, R49, core/routing/flap_damp.py; PoPT extension, off) ----------
# (default, low, high); window, step: minutes. Damping starts with the `flaps`-th flap within `window`; the factor
# halves every `step` minutes without a new flap, every new flap doubles it up to factor_max.
FLAP_DAMP_LIMITS = dict(flaps=(3, 2, 10), window=(30, 5, 240), factor=(4, 2, 16), factor_max=(16, 2, 64),
                        step=(10, 1, 240))
FLAP_DAMP_SWITCHES = dict(on=False)


def getNew_flap_damp_cfg() -> dict:
    cfg = {key: value[0] for key, value in FLAP_DAMP_LIMITS.items()}
    cfg.update(FLAP_DAMP_SWITCHES)
    return cfg


def normalize_flap_damp_cfg(damp) -> dict:
    damp = damp if isinstance(damp, dict) else {}
    result = getNew_flap_damp_cfg()
    for key, (default, low, high) in FLAP_DAMP_LIMITS.items():
        result[key] = max(low, min(high, _int(damp.get(key, default), default)))
    for key, default in FLAP_DAMP_SWITCHES.items():
        result[key] = bool(damp.get(key, default))
    result['factor_max'] = max(result['factor'], result['factor_max'])
    return result


# ---- routing stability (PRIO 96, doc/protokolle/ROUTING_STABILITAET.md, core/routing/stability.py) ------------
# mode: off (neither stage A nor B) / observe (A counts, B checks; default) / active (A, B and later C/D).
# (default, low, high). The keys of stages C/D come with their stage (spec section 6).
STABILITY_MODES = ('off', 'observe', 'active')
STABILITY_LIMITS = dict(new_dest_max=(200, 10, 5000), min_hop_tt=(2, 1, 50), jump_factor=(8, 2, 100),
                        # stage C (§6) and D (§7), only with mode 'active'
                        hyst_pct=(20, 0, 100), hyst_min=(10, 0, 1000), echo_hold_s=(60, 0, 300),
                        report_min_s=(60, 0, 3600), demote_factor=(2, 1, 16), demote_hits=(20, 1, 10000),
                        release_quiet=(60, 1, 1440),
                        quarantine_hits=(40, 1, 10000))     # audit B15 (7.5), only with the switch quarantine
STABILITY_TRUSTED_MAX = 100
# audit B15 / sketch M5 stage 3 (user F2: offered, off by default): quarantine. quarantine on: a neighbour whose suspect
# counts in one clock hour reach quarantine_hits goes into quarantine (mode 'active' only, never trusted / L / L+ /
# internal); quarantine_calls: by hand (any mode but 'off'). quarantine_hits is in STABILITY_LIMITS.


def getNew_stability_cfg() -> dict:
    cfg = {key: value[0] for key, value in STABILITY_LIMITS.items()}
    cfg['mode'] = 'observe'
    cfg['trusted'] = []
    cfg['quarantine'] = False
    cfg['quarantine_calls'] = []
    cfg['sysop_pn'] = False             # audit B15 (7.6, sketch F5): a PN to the own sysop, off by default
    return cfg


def _stab_calls(value) -> list:
    """ calls of a stability list: upper case, each once, at most STABILITY_TRUSTED_MAX; anything else dropped """
    calls = []
    if isinstance(value, (list, tuple)):
        for call in value:
            if isinstance(call, str) and 0 < len(call.strip()) <= 9 and call.strip().upper() not in calls:
                calls.append(call.strip().upper())
    return calls[:STABILITY_TRUSTED_MAX]


def normalize_stability_cfg(stab) -> dict:
    """ unknown keys dropped, out of range -> default, never an exception """
    stab = stab if isinstance(stab, dict) else {}
    result = getNew_stability_cfg()
    mode = stab.get('mode', 'observe')
    result['mode'] = mode if isinstance(mode, str) and mode in STABILITY_MODES else 'observe'
    for key, (default, low, high) in STABILITY_LIMITS.items():
        value = stab.get(key, default)
        value = value if type(value) is int else default      # no bool, float or text: default
        result[key] = value if low <= value <= high else default
    result['trusted'] = _stab_calls(stab.get('trusted', []))
    result['quarantine'] = stab.get('quarantine') is True             # anything but True: off (default)
    result['sysop_pn'] = stab.get('sysop_pn') is True
    result['quarantine_calls'] = _stab_calls(stab.get('quarantine_calls', []))
    return result


# ---- reach proof of N- links and autorouting neighbours (P181 (N21/27, PRP-122/123), ax25/reach_proof.py) ----------
# A neighbour over N- (THENET) UI broadcasts and an autorouting neighbour count only once they proved that they hear
# US (their NODES name us, or an L2 frame of theirs answers us). mode: configured N- links, auto_mode: autorouting.
#   off      as before (heard = counts)
#   observe  shown and logged, no effect
#   soft     usable here only when no proven way exists, never reported on to other neighbours
#   strict   quality 0 (like a disturbed link)
# lost_min: a proof runs out after that many minutes (a NODES broadcast comes every 30 min).
# ports: {port_id: False} = no reach check on that port (missing: checked). exempt: calls that never answer.
# probe: a short L2 probe (SABM, DISC on UA) of an unproven N- link, at most once per lost_min; off by default.
REACH_MODES = ('off', 'observe', 'soft', 'strict')
REACH_AUTO_MODES = ('observe', 'soft', 'strict')
REACH_DEFAULTS = dict(mode='observe', auto_mode='observe', probe=False)   # factory values: by the corpus (PRP-123)
REACH_LIMITS = dict(lost_min=(90, 5, 1440))
REACH_EXEMPT_MAX = 100


def getNew_reach_cfg() -> dict:
    cfg = dict(REACH_DEFAULTS)
    cfg.update({key: value[0] for key, value in REACH_LIMITS.items()})
    cfg['ports'] = {}
    cfg['exempt'] = []
    return cfg


def normalize_reach_cfg(reach) -> dict:
    """ unknown keys dropped, out of range -> default, never an exception """
    reach = reach if isinstance(reach, dict) else {}
    result = getNew_reach_cfg()
    mode = reach.get('mode')
    result['mode'] = mode if isinstance(mode, str) and mode in REACH_MODES else REACH_DEFAULTS['mode']
    mode = reach.get('auto_mode')
    result['auto_mode'] = mode if isinstance(mode, str) and mode in REACH_AUTO_MODES else REACH_DEFAULTS['auto_mode']
    probe = reach.get('probe', REACH_DEFAULTS['probe'])
    result['probe'] = probe if isinstance(probe, bool) else REACH_DEFAULTS['probe']
    for key, (default, low, high) in REACH_LIMITS.items():
        value = reach.get(key, default)
        value = value if type(value) is int else default
        result[key] = value if low <= value <= high else default
    ports = reach.get('ports', {})
    for port_id, on in (ports.items() if isinstance(ports, dict) else ()):
        try:
            port_id = int(port_id)
        except (TypeError, ValueError):
            continue
        if on is False and 0 <= port_id <= 255:
            result['ports'][port_id] = False
    exempt = reach.get('exempt', [])
    calls = []
    for call in exempt if isinstance(exempt, (list, tuple)) else ():
        if isinstance(call, str) and 0 < len(call.strip()) <= 9 and call.strip().upper() not in calls:
            calls.append(call.strip().upper())
    result['exempt'] = calls[:REACH_EXEMPT_MAX]
    return result


# ---- several node programs behind one AXIP address (NETROM-107, core/routing/axip_share.py) -----------------
# (default, low, high); window, recheck_*: minutes. Rechecks after the 3rd repeat recheck_3.
AXIP_SHARE_LIMITS = dict(anomalies=(3, 1, 20), window=(30, 5, 240),
                         recheck_1=(10, 1, 1440), recheck_2=(30, 1, 1440), recheck_3=(120, 1, 1440))
# enabled: detect and warn; lock: lock auto links; lock_fixed: lock configured links too (else only warn)
# lock on by default again: hardening accepted by Security (SECURITY>NETROM-17), condition variant (b) built
AXIP_SHARE_SWITCHES = dict(enabled=True, lock=True, lock_fixed=False)


AXIP_SHARE_ALLOW_MAX = 64


def getNew_axip_share_cfg() -> dict:
    cfg = {key: value[0] for key, value in AXIP_SHARE_LIMITS.items()}
    cfg.update(AXIP_SHARE_SWITCHES)
    cfg['allow'] = []       # 'ip:port' of AXUDP bridges with several nodes behind them (KOORDINATION 23.12.)
    return cfg


def norm_share_addr(text) -> str:
    """'ip:port' (IPv6 as '[ip]:port') of an allowed AXIP address, '' when it is none"""
    import ipaddress
    text = str(text or '').strip()
    host, sep, port = text.rpartition(':')
    if not sep or not port.isdigit() or not 0 < int(port) < 65536:
        return ''
    host = host[1:-1] if host.startswith('[') and host.endswith(']') else host
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return ''
    return f'[{addr}]:{int(port)}' if addr.version == 6 else f'{addr}:{int(port)}'


def normalize_axip_share_cfg(share) -> dict:
    share = share if isinstance(share, dict) else {}
    result = getNew_axip_share_cfg()
    for key, (default, low, high) in AXIP_SHARE_LIMITS.items():
        result[key] = max(low, min(high, _int(share.get(key, default), default)))
    for key, default in AXIP_SHARE_SWITCHES.items():
        result[key] = bool(share.get(key, default))
    allow = share.get('allow', [])
    for text in (allow if isinstance(allow, (list, tuple)) else []):
        addr = norm_share_addr(text)
        if addr and addr not in result['allow'] and len(result['allow']) < AXIP_SHARE_ALLOW_MAX:
            result['allow'].append(addr)
    return result


# ---- status beacon (TNN BEACON_STATUS, PAR Statusbake; core/routing/status_beacon.py) -----------
# (default, low, high); status_ports: radio ports that send it, empty = off (TNN: BEACON metric 3);
# metric_ports: radio ports that send the METRIC beacon per L3RTT measurement (TNN: BEACON metric 2)
BEACON_LIMITS = dict(status_interval=(300, 300, 3600))
BEACON_PORT_KEYS = ('status_ports', 'metric_ports')


def getNew_beacon_cfg() -> dict:
    cfg = {key: value[0] for key, value in BEACON_LIMITS.items()}
    cfg.update({key: [] for key in BEACON_PORT_KEYS})
    return cfg


def normalize_beacon_cfg(beacon) -> dict:
    beacon = beacon if isinstance(beacon, dict) else {}
    result = getNew_beacon_cfg()
    for key, (default, low, high) in BEACON_LIMITS.items():
        result[key] = max(low, min(high, _int(beacon.get(key, default), default)))
    for key in BEACON_PORT_KEYS:
        ports = []
        for port_id in list(beacon.get(key, []) or []):
            port_id = _int(port_id, -1)
            if port_id >= 0 and port_id not in ports:
                ports.append(port_id)
        result[key] = sorted(ports)
    return result


# ---- autorouting (TNN L4AUTO, core/routing/auto_route.py) ----------------------
# Mode per port like TNN PORT L4AUTO=0..4: 0 off, 1 THENET (N-), 2 INP, 3 FlexNet,
# 4 all (NET/ROM type detected, FlexNet). PoPT extensions: distance limit and the
# handling of stations whose distance is unknown.
AUTO_MODES = (0, 1, 2, 3, 4)
# (default, low, high)
AUTO_LIMITS = dict(max_km=(0, 0, 20000), max_links=(10, 1, 100), idle_min=(30, 1, 1440))
# U-6/U-6a: C-Text held back after a connect to the node call on auto routing ports, seconds per port
# (routing['auto']['ctext_hold'] = {port_id: s}, 0 = off; a single value counts for every auto routing
# port of the block). Without an entry the port decides:
# IP ports 3 s, radio up to 1200 Bd 15 s, faster radio 6 s (unknown baud rate: like slow radio).
CTEXT_HOLD_IP, CTEXT_HOLD_SLOW, CTEXT_HOLD_FAST, CTEXT_HOLD_MAX = 3, 15, 6, 60
IP_PORT_TYPES = ('AXIP', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL')
# enabled: global switch (GUI-103), off = no auto links on any port; the port modes stay stored.
# lock_export / lock_transit: new auto links are locked against all other links
AUTO_SWITCHES = dict(enabled=True, unknown=False, lock_export=False, lock_transit=False)

# Ports without a radio (Telnet port, INTERN port pair): never routing links or autorouting there.
# Same rule as gui/routing/port_model.py: port type in the config or the running port object.
VIRTUAL_PORT_TYPES = ('TELNET', 'INTERN')


def virtual_port_ids(port_cfgs: dict, running=None) -> set:
    """Ids of the virtual ports. port_cfgs: {port_id: port cfg} (POPT_CFG.get_port_CFGs()),
    running: {port_id: port object} of the running ports (optional)."""
    result = set()
    for port_id, cfg in dict(port_cfgs or {}).items():
        if str((cfg or {}).get('parm_PortTyp', '')).upper() in VIRTUAL_PORT_TYPES:
            result.add(int(port_id))
    for port_id, port in dict(running or {}).items():
        if getattr(port, 'is_virtual_port', False) is True:
            result.add(int(port_id))
    return result


def getNew_auto_cfg() -> dict:
    cfg = {key: value[0] for key, value in AUTO_LIMITS.items()}
    cfg.update(AUTO_SWITCHES)
    cfg['ports'] = {}           # port_id (int) -> mode (1..4); missing = 0 (off)
    cfg['ctext_hold'] = {}      # port_id (int) -> s (0..CTEXT_HOLD_MAX); missing = by the port
    return cfg


def ctext_hold_default(port_cfg) -> int:
    """C-Text hold of a port without an own value (U-6a): IP ports CTEXT_HOLD_IP, radio up to 1200 Bd
    CTEXT_HOLD_SLOW, faster radio CTEXT_HOLD_FAST. A KISS TNC over TCP is radio (its baud rate counts);
    an unknown baud rate counts as slow radio."""
    port_cfg = port_cfg if isinstance(port_cfg, dict) else {}
    if str(port_cfg.get('parm_PortTyp', '')).upper() in IP_PORT_TYPES:
        return CTEXT_HOLD_IP
    baud = _int(port_cfg.get('parm_baud', 0), 0)
    return CTEXT_HOLD_FAST if baud > 1200 else CTEXT_HOLD_SLOW


def link_pause_default(port_typ) -> int:
    """Longest pause between tries to a dead neighbour when params link_pause_max is 0: IP ports (no channel
    time) LINK_PAUSE_IP, every other port (radio, unknown) LINK_PAUSE_RADIO."""
    return LINK_PAUSE_IP if str(port_typ or '').upper() in IP_PORT_TYPES else LINK_PAUSE_RADIO


def normalize_auto_cfg(auto) -> dict:
    auto = auto if isinstance(auto, dict) else {}
    result = getNew_auto_cfg()
    for key, (default, low, high) in AUTO_LIMITS.items():
        result[key] = max(low, min(high, _int(auto.get(key, default), default)))
    for key, default in AUTO_SWITCHES.items():
        result[key] = bool(auto.get(key, default))
    ports = auto.get('ports', {}) if isinstance(auto.get('ports'), dict) else {}
    for port_id, mode in ports.items():
        port_id, mode = _int(port_id, -1), _int(mode, 0)
        if port_id >= 0 and mode in AUTO_MODES and mode:
            result['ports'][port_id] = mode
    holds = auto.get('ctext_hold', {})
    if not isinstance(holds, dict):
        # a single value (U-6, scripts, tests): the same time for every auto routing port; 0 = off
        single = _int(holds, -1)
        holds = {port_id: single for port_id in result['ports']} if single >= 0 else {}
    for port_id, secs in holds.items():
        port_id, secs = _int(port_id, -1), _int(secs, -1)
        if port_id >= 0 and secs >= 0:
            result['ctext_hold'][port_id] = min(CTEXT_HOLD_MAX, secs)
    return result


# ---- route check / stabilisation (Phase 7, BERICHT_PHASE7.md 7.1) ---------------
# (default, low, high) of the numeric keys
CHECK_LIMITS = dict(min_gap=(60, 30, 3600), per_dest=(6, 1, 168), bytes_hour=(4000, 500, 100000),
                    timeout=(120, 30, 600), fail_count=(3, 2, 10), fail_window=(30, 5, 240),
                    ok_count=(2, 1, 10), max_block=(120, 10, 1440), keep_days=(180, 7, 3650),
                    # probation after a lock: start factor (halved per step), minutes per step;
                    # backoff_max: longest lock in minutes when locks double (backoff)
                    probation_factor=(4, 1, 16), probation_step=(10, 1, 240), backoff_max=(1440, 10, 10080),
                    # recheck_min: minutes between rechecks of a suspect way (0 = automatic:
                    # fail_window / fail_count, at least min_gap)
                    recheck_min=(0, 0, 240),
                    # cyclic_gap: seconds between two cyclic checks (NETROM-113, user 24.12.); 0 = as before:
                    # a cyclic check waits min_gap after every automatic check
                    cyclic_gap=(0, 0, 86400))
# verify: manual 'no route'/'loop' -> suspect + one automatic recheck; one NRR over the locked
# neighbour before a lock ends. backoff: a failed probation / verification doubles the lock.
CHECK_SWITCHES = dict(passive=True, effect=False, on_demand=False, cyclic=False, alternatives=True,
                      history=True, verify=True, backoff=True)


def getNew_check_cfg() -> dict:
    cfg = {key: value[0] for key, value in CHECK_LIMITS.items()}
    cfg.update(CHECK_SWITCHES)
    cfg.update(links=[], blocked=[])
    return cfg


def normalize_check_cfg(check) -> dict:
    """keep_days / history: data/routing history (BERICHT_PHASE7.md 13)."""
    check = check if isinstance(check, dict) else {}
    result = getNew_check_cfg()
    for key, (default, low, high) in CHECK_LIMITS.items():
        result[key] = max(low, min(high, _int(check.get(key, default), default)))
    for key, default in CHECK_SWITCHES.items():
        result[key] = bool(check.get(key, default))
    result['links'] = sorted({_norm_call(c) for c in list(check.get('links', []) or []) if _norm_call(c)})
    blocked = set()
    for item in list(check.get('blocked', []) or []):
        if isinstance(item, (list, tuple)) and len(item) == 2:
            dest, nbr = _norm_call(item[0]), _norm_call(item[1])
            if dest and nbr and dest != nbr:
                blocked.add((dest, nbr))
    result['blocked'] = [list(pair) for pair in sorted(blocked)]
    return result


def getNew_link_cfg() -> dict:
    return dict(call='', alias='', typ='N', port_id=0, digis=[], hidden=False, enabled=True,
                axip_ip='', axip_port=0, info='', constatus=True, no_export_via=[], no_transit_with=[],
                export_self_only=False, transit_self_only=False, rx_gate='', rx_timeout_min=RX_TIMEOUT_DEFAULT,
                bcast_nodes=False)


BCAST_NODES_TYPES = ('N-', 'N')      # K1: link types whose switch 'broadcast to NODES' counts


def _norm_call(value) -> str:
    call = str(value or '').strip().upper()
    if call.endswith('-0'):
        call = call[:-2]
    return call


def norm_alias(value) -> str:
    """TNN alias: max. 6 chars, upper case, no blanks. A leading '#' (hidden)
    is not stored, the 'hidden' flag of the link adds it."""
    alias = ''.join(str(value or '').split()).upper().lstrip('#')
    return ''.join(ch for ch in alias if ch.isalnum() or ch in '-_')[:6]


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_link(entry: dict) -> dict | None:
    if not isinstance(entry, dict):
        return None
    call = _norm_call(entry.get('call'))
    if not call:
        return None
    link = getNew_link_cfg()
    link['call'] = call
    link['alias'] = norm_alias(entry.get('alias', ''))
    typ = str(entry.get('typ', 'N') or 'N').upper()
    link['typ'] = typ if typ in LINK_TYPES else 'N'
    link['port_id'] = max(0, _int(entry.get('port_id', 0)))
    link['digis'] = [_norm_call(c) for c in list(entry.get('digis', []) or []) if _norm_call(c)][:2]
    link['hidden'] = bool(entry.get('hidden', False))
    link['enabled'] = bool(entry.get('enabled', True))
    link['axip_ip'] = str(entry.get('axip_ip', '') or '').strip()
    link['axip_port'] = max(0, min(65535, _int(entry.get('axip_port', 0))))
    link['info'] = str(entry.get('info', '') or '')[:80]
    # THENETMOD CONSTATUS (only N-): True = link only on demand (TNN default 1)
    link['constatus'] = bool(entry.get('constatus', True))
    # PoPT export filter: nodes whose best route runs over one of these links are never
    # announced on this link (e.g. keep a test network out of the live network)
    link['no_export_via'] = sorted({_norm_call(c) for c in list(entry.get('no_export_via', []) or [])
                                    if _norm_call(c) and _norm_call(c) != call})
    # PoPT transit lock: no L3 / NRR / IP-over-NET/ROM frame received from this link is
    # forwarded to one of these links and vice versa (evaluated symmetrically)
    link['no_transit_with'] = sorted({_norm_call(c) for c in list(entry.get('no_transit_with', []) or [])
                                      if _norm_call(c) and _norm_call(c) != call})
    # PoPT: of all nodes learned over this link only the neighbour itself is announced on other
    # links (a test node stays reachable from outside, the test network behind it stays local)
    link['export_self_only'] = bool(entry.get('export_self_only', False))
    # PoPT: transit over this link only to and from the neighbour itself (L3 destination / origin)
    link['transit_self_only'] = bool(entry.get('transit_self_only', False))
    # PoPT (PRIO 112, linkprobe_lmin.md 3.5): measure only after a frame of the peer was heard; L+ / L- only
    gate = str(entry.get('rx_gate', '') or '').lower()
    link['rx_gate'] = gate if gate in RX_GATE_MODES and link['typ'] in RX_GATE_TYPES else ''
    low, high = RX_TIMEOUT_RANGE
    link['rx_timeout_min'] = max(low, min(high, _int(entry.get('rx_timeout_min', RX_TIMEOUT_DEFAULT),
                                                     RX_TIMEOUT_DEFAULT)))
    # K1 (interop R82, Linux netromd): NODES broadcasts to this N- / N neighbour go to 'NODES' instead of its
    # call; factory False = unchanged. Other types keep False (no NODES UI to them)
    link['bcast_nodes'] = bool(entry.get('bcast_nodes', False)) and link['typ'] in BCAST_NODES_TYPES
    return link


def normalize_params(params: dict) -> dict:
    result = dict(DEFAULT_PARAMS)
    for key, value in dict(params or {}).items():
        if key not in result:
            continue
        low, high = PARAM_LIMITS.get(key, (0, 1 << 30))
        result[key] = max(low, min(high, _int(value, result[key])))
        if key in PARAM_ZERO_OR_MIN and result[key]:
            result[key] = max(PARAM_ZERO_OR_MIN[key], result[key])
    return result


def migrate_params(params, rev) -> dict:
    """The old defaults of every revision after `rev` become the new ones (PARAMS_REV_CHANGES); other values stay."""
    params = dict(params or {}) if isinstance(params, dict) else {}
    for number in sorted(PARAMS_REV_CHANGES):
        if number <= rev:
            continue
        for key, (old, new) in PARAMS_REV_CHANGES[number].items():
            if key in params and _int(params[key], None) == old:
                params[key] = new
    return params


def _migrate_v1(old: dict) -> dict:
    """WIP schema (routing['netrom']['neighbors']) -> v2. Migrated links are disabled."""
    new = getNew_routing_cfg()
    netrom = old.get('netrom', {}) if isinstance(old.get('netrom'), dict) else {}
    new['node_call'] = _norm_call(netrom.get('node_call', ''))
    new['alias'] = str(netrom.get('alias', '') or '').strip().upper()[:6]
    for entry in list(netrom.get('neighbors', []) or []):
        if not isinstance(entry, dict):
            continue
        link = normalize_link(dict(
            call=entry.get('call'), alias=entry.get('alias', ''), typ='N',
            port_id=entry.get('port_id', 0), digis=entry.get('via', []),
            axip_ip=entry.get('axip_ip', ''), axip_port=entry.get('axip_port', 0),
            # never start talking to a (possibly real) network after an update
            enabled=False,
        ))
        if link:
            new['links'].append(link)
    new['migrated_from'] = 1
    return new


_V2_KEYS = ('node_call', 'alias', 'links', 'local', 'params', 'ip', 'bridge')


def _needs_v1_migration(routing: dict) -> bool:
    """ Only the WIP schema (routing['netrom'], no v2 keys) is migrated. A v2 config that lost its 'version'
    (damaged or hand-edited popt_cfg.popt, Config bug hunt R42) was taken for v1 before and lost node_call,
    alias and every link without a word; now it stays v2 and a warning says so. NETROM-91: the same for an
    unreadable version ('x', None, '') and for an old version number next to v2 keys - only real WIP data
    (routing['netrom']) is ever migrated. """
    version = _int(routing.get('version'), None)
    if version is not None and version >= CFG_VERSION:
        return False
    if any(key in routing for key in _V2_KEYS):
        # once per load: the normalized config in memory carries the version from then on
        logger.warning("Routing config: 'version' %s, taken as current (v%d), nothing migrated, nothing removed",
                       'missing' if 'version' not in routing else f'{routing.get("version")!r} unusable',
                       CFG_VERSION)
        return False
    return isinstance(routing.get('netrom'), dict)


def normalize_routing_cfg(routing) -> dict:
    if not isinstance(routing, dict) or not routing:
        return getNew_routing_cfg()
    if _needs_v1_migration(routing):
        routing = _migrate_v1(routing)
    result = getNew_routing_cfg()
    result['enabled'] = bool(routing.get('enabled', False))
    result['node_call'] = _norm_call(routing.get('node_call', ''))
    result['alias'] = str(routing.get('alias', '') or '').strip().upper()[:6]
    result['params'] = normalize_params(migrate_params(routing.get('params', {}),
                                                       _int(routing.get('params_rev', 0), 0)))
    result['bridge'] = normalize_bridge_cfg(routing.get('bridge', {}))
    seen = set()
    for entry in list(routing.get('links', []) or []):
        link = normalize_link(entry)
        if link is None:
            continue
        key = (link['call'], link['port_id'])
        if key in seen:
            continue
        seen.add(key)
        result['links'].append(link)
    seen = set()
    for entry in list(routing.get('local', []) or []):
        if not isinstance(entry, dict):
            continue
        call = _norm_call(entry.get('call'))
        if not call or call in seen:
            continue
        seen.add(call)
        typ = str(entry.get('typ', 'L') or 'L').upper()
        result['local'].append(dict(call=call, alias=norm_alias(entry.get('alias', '')),
                                    typ=typ if typ in LOCAL_LINK_TYPES else 'L',
                                    hidden=bool(entry.get('hidden', False)),
                                    enabled=bool(entry.get('enabled', True))))
    if routing.get('migrated_from'):
        result['migrated_from'] = routing.get('migrated_from')
    # version of the routing CLI commands merged into the user right levels (popt_config)
    result['cli_rights'] = _int(routing.get('cli_rights', 0))
    result['ip'] = normalize_ip_cfg(routing.get('ip', {}))
    result['check'] = normalize_check_cfg(routing.get('check', {}))
    result['auto'] = normalize_auto_cfg(routing.get('auto', {}))
    result['debug'] = normalize_debug_cfg(routing.get('debug', {}))
    result['beacon'] = normalize_beacon_cfg(routing.get('beacon', {}))
    result['route_quality'] = normalize_route_quality(routing.get('route_quality', {}))
    result['axip_share'] = normalize_axip_share_cfg(routing.get('axip_share', {}))
    result['flap_damp'] = normalize_flap_damp_cfg(routing.get('flap_damp', {}))
    result['stability'] = normalize_stability_cfg(routing.get('stability', {}))
    result['reach'] = normalize_reach_cfg(routing.get('reach', {}))
    return result


# ---- ROUTES <call> QUAL= (TNN RoutesL4Para, stored like the TNN dump 'R <call> QUAL=n') ---------
ROUTE_QUALITY_RANGE = (10, 255)       # TNN: 9 < quality < 256, only for N- (THENET) links


def normalize_route_quality(table) -> dict:
    """{call: quality} of N- links; calls normalised, values outside 10..255 dropped."""
    low, high = ROUTE_QUALITY_RANGE
    result = {}
    for call, value in dict(table if isinstance(table, dict) else {}).items():
        call, quality = _norm_call(call), _int(value)
        if call and low <= quality <= high:
            result[call] = quality
    return result


# ---- station helpers --------------------------------------------------------
def get_node_stations(popt_cfg) -> list[str]:
    """All PoPT stations with CLI type NODE (only these can be the node call)."""
    result = []
    for call, stat_cfg in dict(popt_cfg.get_stat_CFGs()).items():
        if str(stat_cfg.get('stat_parm_cli', '')).upper() == CLI_TYP_NODE:
            result.append(_norm_call(call))
    return sorted(result)


def get_own_calls(popt_cfg) -> list[str]:
    """Every call of this PoPT: station configs and the station calls of all ports (exact SSID).
    For config_check.validate(own_calls=...): a link to one of them is refused."""
    result = set()
    try:
        result.update(_norm_call(call) for call in dict(popt_cfg.get_stat_CFGs() or {}))
    except Exception:
        pass        # no station config (tests, early start): the port calls and the node call still count
    try:
        result.update(_norm_call(call) for call in (popt_cfg.get_all_stationCalls() or []))
    except Exception:
        pass        # no port config: the station calls and the node call still count
    result.discard('')
    return sorted(result)


def resolve_node_call(popt_cfg, routing: dict) -> str:
    """Configured node call if it is a NODE station; else the only NODE station; else ''."""
    nodes = get_node_stations(popt_cfg)
    wanted = _norm_call(routing.get('node_call', ''))
    if wanted in nodes:
        return wanted
    if not wanted and len(nodes) == 1:
        return nodes[0]
    return ''


def get_station_ports(popt_cfg, call: str) -> list[int]:
    call = _norm_call(call)
    ports = []
    for port_id, port_cfg in dict(popt_cfg.get_port_CFGs()).items():
        if call in [_norm_call(c) for c in port_cfg.get('parm_StationCalls', [])]:
            ports.append(int(port_id))
    return sorted(ports)


def link_type_id(code: str) -> int:
    return CODE_TYPES.get(str(code).upper(), CODE_TYPES['N'])


def local_type_id(code: str) -> int:
    return {'L+': LOCAL_M, 'L-': LOCAL_P}.get(str(code).upper(), LOCAL)


def copy_cfg(routing: dict) -> dict:
    return copy.deepcopy(routing)
