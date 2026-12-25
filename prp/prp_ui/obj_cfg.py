"""
PRIO 76, spec appendix C.11: settings of PRP objects over UI, read from prp_cfg (local only: every key starts
with 'ui_', which SET_CONFIG of the remote admin refuses). Unreadable or out-of-range values fall back to the
default or the nearest limit; never raises.
"""
from prp.prp_ui.burst import MODES
from prp.prp_ui.ui_const import BC_FROM_MAX  # noqa: F401  (R61: the settings page reads ui_const)
from prp.prp_ui.obj_frame import PSIZE_MIN, PSIZE_MAX, INDEX_SPACE, L_MAX, n_pieces, n_blocks, n_list_pieces

KIB = 1024
MIB = 1024 * 1024

#        key                      default       min          max
_NUM = (('ui_obj_max',            1 * MIB,      1 * KIB,     8 * MIB),
        ('ui_obj_store_max',      50 * MIB,     1 * MIB,     500 * MIB),
        ('ui_obj_in_max',         200 * MIB,    1 * MIB,     10 * 1024 * MIB),
        ('ui_obj_in_max_sender',  20 * MIB,     1 * MIB,     10 * 1024 * MIB),
        ('ui_obj_psize',          200,          PSIZE_MIN,   PSIZE_MAX),
        ('ui_obj_rounds_max',     6,            1,           10),
        ('ui_obj_bc_resend',      1.0,          0.0,         3.0),        # x (L + N)
        ('ui_obj_gap_beacon_s',   300.0,        120.0,       3600.0),
        ('ui_obj_idle_s',         86400.0,      600.0,       7 * 86400.0))
_BOOL = (('ui_obj_enabled', False), ('ui_obj_passive', False), ('ui_obj_bc_auto', False))
OPEN_PER_SENDER = 4             # obj_open_max
# SECURITY>PRP-48 (2): open objects over all senders and the bytes of their candidate pieces (RAM). Without it
# broadcasts under forged calls of ui_obj_bc_from (SSIDs multiply them) or passive listening grew until
# ui_obj_idle_s (24 h)
OPEN_MAX_TOTAL  = 32
OPEN_BUF_MAX    = 4 * MIB
BC_NAK_SPREAD_S = 20.0
BC_GAP_WAIT_S   = 60.0
GAP_WAIT_MIN_S  = 20.0
BEACONS_MAX     = 6
BC_PER_PORT     = 2


def fit_obj_max(obj_max: int, psize: int) -> int:
    """ largest size <= obj_max whose L fits its 1 byte and L + N stays inside the index space (C.11
    ui_obj_psize; KOORDINATION>PRP-34 S1: at PSIZE ~32-90 a large obj_max needed L > 255) """
    size = int(obj_max)
    while size > 0:
        n = n_pieces(size, psize)
        l_pieces = n_list_pieces(n_blocks(n), psize)
        if l_pieces <= L_MAX and l_pieces + n <= INDEX_SPACE:
            return size
        size -= psize * 64
    return psize


def obj_cfg(prp_cfg) -> dict:
    cfg = prp_cfg if isinstance(prp_cfg, dict) else {}
    out = {}
    for key, default in _BOOL:
        out[key] = cfg.get(key, default) is True
    for key, default, low, high in _NUM:
        kind = type(default)
        try:
            value = kind(cfg.get(key, default))
        except (TypeError, ValueError):     # unreadable: the default (always inside the limits)
            value = default
        out[key] = min(high, max(low, value))
    out['ui_obj_in_max_sender'] = min(out['ui_obj_in_max_sender'], out['ui_obj_in_max'])
    out['ui_obj_max'] = fit_obj_max(out['ui_obj_max'], out['ui_obj_psize'])
    mode = cfg.get('ui_obj_mode', 'passive')
    out['ui_obj_mode'] = mode if mode in MODES else 'passive'
    calls = cfg.get('ui_obj_bc_from', [])
    if not isinstance(calls, (list, tuple)):
        calls = []
    out['ui_obj_bc_from'] = {str(c).strip().upper().split('-')[0] for c in calls[:BC_FROM_MAX] if str(c).strip()}
    return out
