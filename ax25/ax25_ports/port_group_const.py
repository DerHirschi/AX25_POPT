"""
Constants of the port groups (R60): settings, limits and warning names, without the group logic of
ax25/ax25_ports/port_group.py and its GROUP_CHANGE_LOCK. port_group keeps every name (same objects); the config
schema (cfg/schema/ax25.py) and the group window take them from here. Constants only, stdlib-free.
"""
PORTGROUP_RADIO_TYPES = ('KISSSER', 'KISSTCP', 'AX25KERNEL', 'AGWPE-TCP', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL')
# not '6PACK' yet (DEV-AX25, B-0218): its frames wait in the driver for the channel access (DCD), the TX lock
# of the group is held from the hand-over for the estimated time only; first the lock until on_tx_done
PORTGROUP_TX_MODES = ('primary', 'fixed', 'first_rx', 'last_rx', 'best', 'distance')
DISTANCE_FALLBACK_MODES = ('last_rx', 'first_rx', 'best', 'primary')

DEDUP_MS_DEFAULT = 1500
DEDUP_MS_MIN = 200
DEDUP_MS_MAX = 5000
ECHO_MS_DEFAULT = 4000
TX_GUARD_MS_MAX = 2000  # cfg 'tx_guard_ms': the airtime is an estimate (TNC TXD/tail, no persistence/slottime)
# number settings of a group (min, max): normalize_group_cfg and the config schema (cfg/schema/ax25.py)
GROUP_LIMITS = dict(
    dedup_ms=(DEDUP_MS_MIN, DEDUP_MS_MAX),
    echo_ms=(DEDUP_MS_MIN, 60000),         # never below dedup_ms (normalize_group_cfg)
    hold_idle_s=(0, 3600),
    tx_guard_ms=(0, TX_GUARD_MS_MAX),
    best_window_min=(1, 1440),
)

WARN_DOWN = 'down'            # port reports its TNC link down (set_member_up)
WARN_SILENT = 'silent'
WARN_LATE_COPY = 'late_copy'  # copies after dedup_ms: processed twice
WARN_LATE_ECHO = 'late_echo'  # own frames heard back after echo_ms: processed as received
