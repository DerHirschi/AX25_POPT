"""
PRP access port guard (port_guard, PRIO 17 P3): the levels per port key and the timeout limits, without the
rollback store (R62). Standard library only; port_guard keeps every name as the same object.
"""
LEVEL_FREE   = 0
LEVEL_WARN   = 1
LEVEL_DANGER = 2

FREE_KEYS = frozenset({'parm_PortName', 'parm_mon_clr_tx', 'parm_mon_clr_rx', 'parm_mon_clr_bg'})
WARN_KEYS = frozenset({'parm_T2', 'parm_T2_auto', 'parm_T3', 'parm_N2', 'parm_PacLen', 'parm_MaxFrame',
                       'parm_MaxFrameAuto', 'parm_TXD', 'parm_full_duplex'})

TIMEOUT_DEFAULT = 300       # s (decision DEV-Koordination R32)
TIMEOUT_MIN     = 120
TIMEOUT_MAX     = 1800


def key_level(key) -> int:
    key = str(key)
    if key in FREE_KEYS:
        return LEVEL_FREE
    if key in WARN_KEYS:
        return LEVEL_WARN
    return LEVEL_DANGER
