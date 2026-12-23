"""
EAX.25 (AX.25 2.2, modulo 128) port keys, PLAN_PROTOKOLL P3 / decision N14.

The keys live in the normal port config (cfg/default_config.getNew_port_cfg, same defaults as here;
old configs get missing keys from _update_old_PORT_CFGs). normalize_eax_cfg() never raises: unknown
text -> default, numbers clamped to their range.

parm_eax_mode:
    'off'    SABME is answered with DM (behaviour before P3c)
    'accept' SABME is answered with UA, the link runs modulo 128; we call with SABM (default)
    'try'    we call with SABME, falling back to SABM (DM, FRMR, no answer)
    'only'   we call with SABME only
Incoming SABM is accepted in every mode. Integers 0..3 (first draft) are read as the four modes.
On a DAMA master port (dama_master_wanted) the mode is always 'off': on a modulo-128 link the encoder clears
both reserved bits ('00'), which no decoder reads as DAMA, so slaves would miss the polls (DEV-AX25 review P11b).
"""
EAX_MODES = ('off', 'accept', 'try', 'only')
EAX_MODE_DEFAULT = 'accept'

# key: (default, min, max); max None = no upper limit
EAX_LIMITS = dict(
    parm_eax_maxframe=(32, 1, 63),          # window k at modulo 128 (63: resequencing, PE1CHL)
    parm_eax_fallback_tries=(2, 1, 20),     # SABME tries (T1) before falling back to SABM ('try')
    parm_eax_burst_max_s=(10.0, 0.5, 120.0),  # longest block of I frames on air, s (P3e; 120: k 63 x 256 B at 1200 Bd)
    parm_eax_xid_answer_s=(60, 0, 3600),    # XID before the link (B5): one answer per station in this time, s;
                                            # 0 = every XID. A peer that asks every 5 s and never calls cost 720
                                            # answers an hour (3 h TNN corpus, PLAN-PROTOKOLL>AX25-16 SOLL 1)
)
EAX_BOOLS = dict(
    parm_eax_dm_fallback=True,              # 'try': DM on SABME -> call again with SABM at once
    parm_eax_xid=False,                     # own XID BEFORE the SABME of our connects (P4b, AX.25 2.2 order;
                                            # KOORDINATION>AX25-50: never on a link). Off by default: TNN 1.79
                                            # answers no XID (live TEST03 22.12.), it only costs time
)


# Capability of the peer (PLAN 3.1.4 "Fähigkeit merken", PE1CHL/Dire Wolf call list), so that 'try' does not
# take the SABME detour every time. Memory only for now; MH / user DB later with their owners.
EAX_PEER_TTL_S = 24 * 3600
EAX_PEERS_MAX = 2000
_eax_peers = {}     # call (with SSID) -> (time, True = answers SABME with UA, False = 2.0 only)


def eax_peer(call: str, now: float):
    """ True / False as last seen within EAX_PEER_TTL_S, else None (unknown) """
    entry = _eax_peers.get(call)
    if entry is None:
        return None
    if now - entry[0] > EAX_PEER_TTL_S:
        _eax_peers.pop(call, None)
        return None
    return entry[1]


def eax_peer_set(call: str, capable: bool, now: float):
    if not call:
        return
    _eax_peers.pop(call, None)
    _eax_peers[call] = (now, bool(capable))
    while len(_eax_peers) > EAX_PEERS_MAX:
        _eax_peers.pop(next(iter(_eax_peers)))


def eax_peers_clear():
    _eax_peers.clear()
    _xid_refused.clear()
    _xid_answered.clear()
    _xid_setups.clear()


# Stations that answered our XID with FRMR or DM (TNN-EAX: FRMR, DEV-AX25 8.3 / PLAN R3): no XID to them again
_xid_refused = {}   # call -> time


def xid_refused(call: str, now: float) -> bool:
    t = _xid_refused.get(call)
    if t is None:
        return False
    if now - t > EAX_PEER_TTL_S:
        _xid_refused.pop(call, None)
        return False
    return True


def xid_refused_set(call: str, now: float):
    if not call:
        return
    _xid_refused.pop(call, None)
    _xid_refused[call] = now
    while len(_xid_refused) > EAX_PEERS_MAX:
        _xid_refused.pop(next(iter(_xid_refused)))


# XID before the link (B5): last answer (XID or DM) per (port, call), time.time() (a step back answers)
XID_ANSWERS_MAX = 2000
_xid_answered = {}


def xid_answer_due(port_id, call: str, now: float, interval: float) -> bool:
    """ True: answer this XID (and the time is kept); False: this station had its answer less than interval s
        ago, stay quiet as before B5 (the peer falls back to SABM after its own T1 x N2) """
    key = (port_id, call)
    last = _xid_answered.get(key)
    if last is not None and interval > 0 and 0 <= now - last < interval:
        return False
    _xid_answered.pop(key, None)
    _xid_answered[key] = now
    while len(_xid_answered) > XID_ANSWERS_MAX:
        _xid_answered.pop(next(iter(_xid_answered)))
    return True


# XID before the link (B5), the side that answered: its S1 link object ends after the answer, the SABME that follows
# makes a new one. The peer's values wait here for it (per port and call, XID_SETUP_KEEP_S), taken once.
XID_SETUP_KEEP_S = 120.0
_xid_setups = {}    # (port_id, call) -> (time, (modulo, peer values))


def xid_setup_keep(port_id, call: str, setup, now: float):
    key = (port_id, call)
    _xid_setups.pop(key, None)
    _xid_setups[key] = (now, setup)
    while len(_xid_setups) > XID_ANSWERS_MAX:
        _xid_setups.pop(next(iter(_xid_setups)))


def xid_setup_take(port_id, call: str, now: float):
    """ the kept (modulo, values) of this station's XID before the link, once; None if none or too old """
    entry = _xid_setups.pop((port_id, call), None)
    if entry is None or not 0 <= now - entry[0] <= XID_SETUP_KEEP_S:
        return None
    return entry[1]


def xid_answers_clear():
    _xid_answered.clear()


def dama_master_wanted(port_cfg) -> bool:
    """ The port runs as DAMA master (P11b): parm_dama_master True and no DAMA slave mode (the slave wins).
        One rule for the master hook and for the EAX mode. """
    if not isinstance(port_cfg, dict) or port_cfg.get('parm_dama_master', False) is not True:
        return False
    return str(port_cfg.get('parm_dama_slave_mode', 'off')).strip().lower() == 'off'


def getNew_eax_cfg() -> dict:
    cfg = dict(parm_eax_mode=EAX_MODE_DEFAULT)
    cfg.update({key: spec[0] for key, spec in EAX_LIMITS.items()})
    cfg.update(EAX_BOOLS)
    return cfg


def eax_mode_of(value) -> str:
    """ text (case ignored) or the integers 0..3; anything else -> default """
    if isinstance(value, bool):
        return EAX_MODE_DEFAULT
    if isinstance(value, int):
        return EAX_MODES[value] if 0 <= value < len(EAX_MODES) else EAX_MODE_DEFAULT
    if isinstance(value, str):
        value = value.strip().lower()
        if value in EAX_MODES:
            return value
        if value.isdigit():
            return eax_mode_of(int(value))
    return EAX_MODE_DEFAULT


def normalize_eax_cfg(port_cfg) -> dict:
    """ The EAX keys of a port config, checked and clamped (only these keys are returned) """
    result = getNew_eax_cfg()
    if not isinstance(port_cfg, dict):
        return result
    result['parm_eax_mode'] = eax_mode_of(port_cfg.get('parm_eax_mode', EAX_MODE_DEFAULT))
    for key, (default, low, high) in EAX_LIMITS.items():
        value = port_cfg.get(key, default)
        if isinstance(value, bool):                     # bool is an int, but no number here
            value = default
        try:
            value = type(default)(value)
        except (TypeError, ValueError):
            value = default
        if value != value:                              # NaN
            value = default
        value = max(low, value)
        if high is not None:
            value = min(high, value)
        result[key] = value
    for key, default in EAX_BOOLS.items():
        value = port_cfg.get(key, default)
        result[key] = value if isinstance(value, bool) else default
    if dama_master_wanted(port_cfg):
        result['parm_eax_mode'] = 'off'
    return result
