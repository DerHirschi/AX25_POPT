"""
Limits of the L2 port parameters (port_cfgs.<port>.parm_*): one source for the config schema
(cfg/schema/ax25.py, SC2) and later checks. (min, max), both included. Tk-free.
AX.25 2.2: N1 (PacLen) at most 256; k (MaxFrame) 7 with modulo 8, 63 with modulo 128 (EAX.25,
AX25Conn.k_max clamps to what the link uses). KISS parameters are one byte (KISS spec).
"""

from ax25.ax25_l3.rnr_courtesy import COURTESY_INT

# PRIO 50: which answers may go before the wait after RX (parm_TXD) ran out; 'off' = factory default
RX_WAIT_BYPASS_MODES = ('off', 'poll', 'ack')

# PoPT's factory values of the KISS parameters (cfg/default_config.py) - one source for every place that
# needs a value when a port config has no such key (R41-5: before 35/30, 160/80/16, 30/40 in different places)
KISS_DEFAULTS = dict(parm_kiss_TXD=30, parm_kiss_Pers=80, parm_kiss_Slot=40, parm_kiss_Tail=15,
                     parm_kiss_F_Duplex=0)

# C4 (KOORDINATION>CORE-237, AX25>CORE-34): factory upper limit of the learnt PacLen by port kind
# (cfg/port_kind): radio as TNN/BPQ usually do, IP ports the AX.25 N1 limit. Below PACLEN_AUTO_LOW: no raising
PACLEN_AUTO_BY_KIND = {'radio': 236, 'ip': 256}
PACLEN_AUTO_LOW = 32


def paclen_auto_max(port_cfg) -> int:
    """ C4: the port's upper limit of the learnt PacLen - parm_PacLen_auto_max, 0 (factory) by port kind; a
        value under PACLEN_AUTO_LOW counts as that (the range check of the schema keeps them out) """
    from cfg.port_kind import port_kind
    port_cfg = port_cfg if isinstance(port_cfg, dict) else {}
    try:
        value = int(port_cfg.get('parm_PacLen_auto_max', 0) or 0)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        return PACLEN_AUTO_BY_KIND.get(port_kind(port_cfg), PACLEN_AUTO_BY_KIND['radio'])
    return max(PACLEN_AUTO_LOW, min(value, PORT_LIMITS['parm_PacLen'][1]))


# R83 N3: carrier protection - factory seconds and the range besides 0 (= off); one source for the guard
# (carrier_guard) and the settings (protocol_model)
CARRIER_MAX_S = 60
CARRIER_MIN_S = 5
CARRIER_MAX_RANGE = (CARRIER_MIN_S, 600)

PORT_LIMITS = dict(
    parm_PacLen=(30, 256),            # same lower limit as the port settings window
    parm_PacLen_auto_max=(0, 256),    # C4: learnt PacLen up to this, 0 = by port kind (PACLEN_AUTO_BY_KIND)
    parm_MaxFrame=(1, 63),
    parm_TXD=(0, 5000),               # ms, own TX delay for the RTT/T1 estimate
    parm_digi_max_links=(0, 100),     # managed digi links per port, 0 = no limit (R46 S5)
    parm_digi_TXD_factor=(0, 20),     # digi wait = parm_TXD x factor (PRIO 38 D4)
    parm_baud=(50, 1000000),          # baud for the timer estimate
    parm_T2=(0, 60000),               # ms
    parm_T1_min=(500, 30000),         # ms, lower limit of T1 (R41, factory 3000 = the initial T1 of AX.25 2.2)
    parm_T1_max=(5000, 300000),       # ms, upper limit of the grown T1 (R42 c2, factory 30000)
    parm_T1_jitter=(0, 50),           # percent, random addition to T1 (AX-HT1, R42, factory 30)
    parm_T1_hold_total=(0, 3600),     # s, total T1 hold per link (TX confirmation rule 6, R42, factory 300, 0 = off)
    parm_carrier_max_s=(0, 600),      # s, carrier protection (R83 N3, factory 60, 0 = off; 1-4 count as 5)
    parm_dcd_gpio_pin=(-1, 511),      # BCM number of the GPIO DCD input, -1 = none (P99 B step 2)
    parm_dcd_gpio_debounce_ms=(0, 1000),  # ms
    parm_dcd_gpio_hold_ms=(0, 5000),  # ms
    parm_ptt_gpio_pin=(-1, 511),      # BCM number of the GPIO PTT input, -1 = none (R79 S2)
    parm_ptt_gpio_debounce_ms=(0, 1000),  # ms
    parm_timing_auto_txd_min=(-1, 10000),       # ms, P99 (2) automatic limits, -1 = none (timing_auto.HARD)
    parm_timing_auto_txd_max=(-1, 10000),
    parm_timing_auto_t1_min_min=(-1, 60000),    # ms
    parm_timing_auto_t1_min_max=(-1, 60000),
    parm_timing_auto_maxframe_min=(-1, 7),
    parm_timing_auto_maxframe_max=(-1, 7),
    parm_T3=(0, 86400),               # s
    parm_N2=(1, 255),
    parm_frmr_resets_max=(1, 20),     # own link resets after FRMR without progress, then DISC (AX-FRMR1, factory 3)
    parm_kiss_TXD=(0, 255),           # 10 ms units
    parm_kiss_Pers=(0, 255),
    parm_kiss_Slot=(0, 255),          # 10 ms units
    parm_kiss_Tail=(0, 255),          # 10 ms units
    parm_kiss_F_Duplex=(0, 1),
    parm_kiss_channel=(0, 15),
    parm_axip_i_dupe_s=(0, 60),       # s, AXIP I-frame duplicate filter window (R43 AX25-52, 0 = off = factory)
    parm_axip_block_after=(5, 1440),  # min, AXIP block: finding C this long first (R46 AX25-71, factory 30)
    parm_axip_block_for=(5, 1440),    # min, AXIP block: lasts at most this long (factory 60)
    parm_axip_block_answer_s=(5, 300),  # s, AXIP block: frames to the peer this long after its own still go (30)
    parm_agw_port=(-1, 255),          # AGWPE (G4): -1 = TX on AGW port 0, RX from all; the port is one byte
    parm_agw_outstanding=(1, 64),     # AGWPE flow control: frames waiting at the server
    parm_dev_backoff_max=(1, 30),     # s, longest wait between two device restarts (X3b, AX25Port._backoff_max;
                                      # the backoff steps end at 30 s, more changes nothing)
    parm_tcp_connect_timeout=(1, 60),   # s, building the TCP link to a KISS TCP / AGWPE server (TNC S2, R78)
    # B25 (R82, P39 G2), factory values = the fixed values before
    parm_tcp_send_timeout=(50, 30000),  # ms, KISS TCP: a send may block this long before the link counts as lost
    parm_kiss_banner_wait=(0, 10000),   # ms, KISS serial: wait for the TNC banner after the open
    parm_kiss_close_wait=(0, 10000),    # ms, KISS serial: wait around the KISS end command at close
    parm_serial_write_timeout=(0, 120),  # s, serial TNC write timeout, 0 = from the baud rate
)
# RNR channel courtesy (R43, AX25_RNR_HOEFLICHKEIT 5.7): one source in ax25/ax25_l3/rnr_courtesy.py (s)
TCP_CONNECT_TIMEOUT_S = 3      # factory value of parm_tcp_connect_timeout (before R78 fixed 0.2 s: a slow server
                                # or a VPN link failed the connect, KOORDINATION>CORE-168)
TCP_IO_TIMEOUT_S = 0.2          # the socket timeout after the connect: reads of the port loop wait at most this
B25_DEFAULTS_MS = dict(parm_tcp_send_timeout=200, parm_kiss_banner_wait=1000, parm_kiss_close_wait=2000)


def _ms_key_s(port_cfg, key) -> float:
    """ B25: a ms port key in seconds within PORT_LIMITS; missing or bad: the factory value (as before) """
    low, high = PORT_LIMITS[key]
    try:
        value = float((port_cfg or {}).get(key, B25_DEFAULTS_MS[key]))
    except (TypeError, ValueError, AttributeError):
        value = B25_DEFAULTS_MS[key]
    if value != value:      # NaN
        value = B25_DEFAULTS_MS[key]
    return min(float(high), max(float(low), value)) / 1000


def tcp_send_timeout(port_cfg) -> float:
    return _ms_key_s(port_cfg, 'parm_tcp_send_timeout')


def kiss_banner_wait_s(port_cfg) -> float:
    return _ms_key_s(port_cfg, 'parm_kiss_banner_wait')


def kiss_close_wait_s(port_cfg) -> float:
    return _ms_key_s(port_cfg, 'parm_kiss_close_wait')


def tcp_connect_timeout(port_cfg) -> float:
    """ seconds a KISS TCP / AGWPE port waits for its TCP connect: parm_tcp_connect_timeout within its limits,
    the factory value when missing or not a number """
    low, high = PORT_LIMITS['parm_tcp_connect_timeout']
    try:
        value = float((port_cfg or {}).get('parm_tcp_connect_timeout', TCP_CONNECT_TIMEOUT_S))
    except (TypeError, ValueError, AttributeError):
        return float(TCP_CONNECT_TIMEOUT_S)
    if value != value:      # NaN
        return float(TCP_CONNECT_TIMEOUT_S)
    return min(float(high), max(float(low), value))


PORT_LIMITS.update({'parm_' + _name: (_low, _high) for _name, (_default, _low, _high) in COURTESY_INT.items()})
