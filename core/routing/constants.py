"""
Routing constants. Values that TNN users see are documented in the TNN manual ((P)ARMS) or
were checked in own captures; see netrom_popt_deviations.md for PoPT's own values.

All route qualities inside PoPT are *transport times in 10 ms units*,
exactly like TNN. 0 means "no route". NET/ROM qualities (0..255) only
exist at the protocol border (rtt2qual / qual2rtt).
"""

# ---- L3 routing -------------------------------------------------------------
HORIZON = 60000           # everything >= is unreachable (600 s)
LEARN = 59999             # fast-learn transport time
DIRTY = 60001             # reported_quality marker: options must be resent
RTT_MIN = 1
RTT_MAX = 59999
RTT_ALPHA1 = 7
RTT_ALPHA2 = 8
RTT_BETA = 3
AUTOQUAL = 10             # NET/ROM quality <-> time factor
LEARNQUAL = 2             # quality of a fast-learned route
DEFAULT_LT = 10           # hop/lifetime for unknown destinations
# ---- TNN-CB behaviour variants the reference node shows (names as TNN calls them)
THENETMOD = True          # N- (THENET) handling of TNN-CB: own minute broadcast,
                          # UI NODES from a 'N' neighbour turn it into N-, mini beacon only to N+
L4NOBAKE = True           # 'N' neighbour with unknown type: no L3RTT, no broadcasts, $N -> INP
OBC_INI = 60              # THENETMOD obcini: route lifetime (minutes)
OBC_BRO = 60              # THENETMOD obcbro: lifetime of a N- neighbour after its last UI broadcast
ROUTE_TIMEOUT = OBC_INI if THENETMOD else 21   # minutes, timeout of unsecured routes
L3_RTT_TIME = 180         # seconds between L3RTT measurements
L3_RTT_TIMEOUT = 180      # seconds without RTT answer -> link reset
# PoPT (NR-F4, not TNN): past L3_RTT_TIMEOUT the link is only reset if L2 made no progress (V(A) or V(R)
# moved) within the last L3_RTT_TIMEOUT s. On a slow link the echo waits behind the user data in both L2
# queues; TNN reset such a live link and killed its circuits. Hard limit for one measurement: L3_RTT_DEFER_MAX.
L3_RTT_DEFER_MAX = 1800
# AX25Conn.l3_state_id from this on is the data state (S5 ready ... S16, also busy, REJ, waiting for final)
L2_DATA_STATE = 5
# TNN takes an echo only if it is younger than this (10 ms ticks); PoPT also takes an older one while L2
# makes progress (NR-F4), up to L3_RTT_DEFER_MAX
L3_RTT_ECHO_MAX = 10000
# PoPT (not TNN): the first measurements of a new or reset link come every L3_RTT_FAST_TIME s. The
# smoothing starts at 3x the first value and only loses 1/8 per measurement; every 180 s a new
# neighbour needed ~30 min until its time was below half the MaxTime of an INP neighbour, the
# limit for a first report - meanwhile that network had no way back to it.
L3_RTT_FAST_TIME = 10
L3_RTT_FAST_COUNT = 12
# Security review R25 SOLL-2: at most L3_RTT_FAST_MAX fast phases per neighbour within
# L3_RTT_FAST_WINDOW s; a flapping link (or a forged neighbour call) is measured every 180 s again.
L3_RTT_FAST_MAX = 3
L3_RTT_FAST_WINDOW = 3600
DONT_CHANGE_QUAL = 65535

# ---- link / peer types (TNN manual (L)INKS) ---------------------------------
# Order matters: everything <= NETROM is handled as NET/ROM class (datagram).
INP = 0         # 'I'   Internode protocol
TNN = 1         # 'N+'  TNN (L3RTT measurement, BROAD frames)
THENET = 2      # 'N-'  old NET/ROM, UI broadcasts, no measurement
NETROM = 3      # 'N'   NET/ROM (auto upgrades to TNN when the peer measures)
FLEXNET = 4     # 'F'
LOCAL = 5       # 'L'   local, no measurement
LOCAL_M = 6     # 'L+'  local with measurement
LOCAL_P = 7     # 'L-'  local, quiet measurement with data probe (PRIO 112, doc/protokolle/linkprobe_lmin.md)

TYPE_CODES = {INP: 'I', TNN: 'N+', THENET: 'N-', NETROM: 'N', FLEXNET: 'F', LOCAL: 'L', LOCAL_M: 'L+', LOCAL_P: 'L-'}
CODE_TYPES = {code: typ for typ, code in TYPE_CODES.items()}
TYPE_NAMES = {
    LOCAL: 'Lokal', LOCAL_M: 'Lokal+', LOCAL_P: 'Lokal-', THENET: 'NetRom-', NETROM: 'NetRom',
    TNN: 'NetRom+', INP: 'INP', FLEXNET: 'FlexNet',
}
# local links without a routing protocol (L, L+, L-) and the measured ones (L+, L-)
LOCAL_TYPES = (LOCAL, LOCAL_M, LOCAL_P)
MEASURED_LOCAL = (LOCAL_M, LOCAL_P)
# Display order in GUI/CLI
TYPE_ORDER = [LOCAL, LOCAL_M, LOCAL_P, THENET, NETROM, TNN, INP, FLEXNET]

# route option masks
DG = 1          # datagram (NET/ROM class)
VC = 2          # virtual connect (local)
VC_FAR = 4      # FlexNet
HOST_MASK = DG | VC | VC_FAR
FLEX_MASK = VC | VC_FAR    # FlexNet reports / route tests


def is_netrom_class(typ: int) -> bool:
    return typ <= NETROM


def type_options(typ: int) -> int:
    if typ <= NETROM:
        return DG
    if typ == FLEXNET:
        return VC_FAR
    return VC


def is_secured(typ: int) -> bool:
    """Routes over secured peers have no timeout."""
    return typ in (LOCAL_M, LOCAL_P, LOCAL, FLEXNET, INP)


def rtt2qual(rtt: int) -> int:
    """Transport time -> NET/ROM quality."""
    if rtt:
        qual = 255 - int(rtt) // AUTOQUAL
        return max(3, min(254, qual))
    return 0


def qual2rtt(qual: int) -> int:
    """NET/ROM quality -> transport time."""
    if int(qual) < 2:
        return 0
    return (256 - int(qual)) * AUTOQUAL


# ---- L4 ---------------------------------------------------------------------
L4_ACKDEL = 2             # s
L4_BSYDEL = 180           # s
L4_ALPHA1 = 2
L4_ALPHA2 = 3
L4_IRTT = 1000            # start SRTT
L4_RETRY = 3
L4_MAX_CIRCUITS = 200     # most circuits at once
L4_MAX_TXQUEUE = 150      # overload protection
L4_L2_WAIT_MAX = 600       # s, PoPT (NR-F1): default params l4_l2_wait
# PoPT (NR-F5): an L4 frame in the L2 window of the link (numbered, not yet acknowledged by L2) holds its T1 while
# the link's L2 made progress (V(A) or V(R) moved) within this time
L4_L2_PROGRESS = 120
L4_GONE_KEEP = 900.0      # s, PoPT (NR-F2): partner address of an ended circuit kept for a late DISREQ
L4_NODE_GONE = 60         # s, PoPT (R42): default params l4_node_gone (circuits to a node gone from the table)
L4_GRACE_GAP = 60.0       # s, PoPT (PRIO 64 A2): at most one retry grace per circuit in this time
DEMAND_QUEUE_MAX = 50     # N- on demand: L3 frames kept while the link is being set up

# ---- default parameters (names follow TNN PARMS) ----------------------------
DEFAULT_PARAMS = dict(
    min_quality=40,       # 17: Min-Quality (worqua) for NET/ROM broadcasts
    l3_max_lt=30,         # 18: L3-MaxLT (hop limit, max_lt)
    infocast=60,          # 19: Infocast  (x10 s, TNN-type peers, BROAD)
    broadcast=30,         # 20: Broadcast (THENETMOD: minutes, N- UI broadcasts; else x10 s)
    lifetime=30,          # 21: Lifetime  (TTL of own L3 frames, timliv)
    t_window=10,          # 22: T-Window  (L4 window, trawir)
    l4_bsytim=20,         # 23: L4-Bsytim (l4_beta3)
    l4_retrans=3,         # 24: L4-Retrans (l4_beta1)
    l4_acktim=1,          # 25: L4-Acktim (l4_beta2)
    timeout=3600,         # 13: Timeout   (L4 no-activity, ininat, s)
    l4_timeout=900,       # L4PAR L4-Timeout (THENETMOD L4Timeout, s): N- link on demand is dropped
                          # after this time without L3 traffic
    l3_max_time=0,        # 02: L3-MaxTime (mymaxtime, 0 = off)
    test_ssid=15,         # 10: TestSSID (testid, SSID of the L+ test connect)
    autoipr=3,            # 12: AutoIPR (IP routes from INP: 0 off, 1 on, 2 +host check, 3 +same /8)
    max_nodes=500,
    cir_hang=90,          # PoPT monitoring: a circuit in Setup/DiscReq longer than this (s) counts as hanging
    link_fault=0,         # PoPT (PRIO 64 A1): 1 = a disturbed L2 link counts as quality 0 (link_fault.py)
    # PoPT (B1, dead neighbour): connect tries of a routing link that is down
    # New configs and unset values only; saved values stay (R42: before 5 SABM and 1800 s for every port).
    link_sabm=3,          # SABM per try of a routing link we call (0 = N2 of the port; the AX.25 side asks)
    link_tries_fast=6,    # failed tries in a row with the short pause (30 s doubling up to 600 s)
    link_pause_max=0,     # after that the pause keeps doubling up to this (s); 0 = by the port type
    # PoPT (NR-F1, slow links): L4 over a link that drains slower than the L4 T1
    l4_l2_queue=4,        # L4 hands no new frame to a link whose L2 queue holds this many L3 frames (0 = off)
    l4_irtt=L4_IRTT,      # start SRTT of a new circuit (x10 ms, TNN fixed 1000)
    l4_l2_wait=L4_L2_WAIT_MAX,    # s, longest wait of an L4 frame in the L2 queue before its T1 runs
    l4_node_gone=L4_NODE_GONE,    # s, circuits to a node gone from the node table end after this (0 = off)
)
MESSTIME = 180            # L+ test interval (s)
# link_pause_max 0: longest pause by the port type. IP ports (AXIP, TNC emulator over TCP) cost no channel
# time and come back after 5 min at most (TNN calls a dead neighbour every ~2 min); on radio every try takes
# the channel.
LINK_PAUSE_IP, LINK_PAUSE_RADIO, LINK_PAUSE_MIN = 300, 900, 120

PARAM_LIMITS = dict(
    min_quality=(0, 255), l3_max_lt=(5, 50), infocast=(6, 960), broadcast=(1, 240),
    lifetime=(4, 127), t_window=(4, 127), l4_bsytim=(1, 1000), l4_retrans=(1, 1000),
    l4_acktim=(1, 1000), timeout=(60, 54000), l4_timeout=(60, 54000), l3_max_time=(0, 60000), test_ssid=(0, 15), autoipr=(0, 3),
    max_nodes=(10, 5000), cir_hang=(10, 3600), link_fault=(0, 1),
    link_sabm=(0, 20), link_tries_fast=(1, 50), link_pause_max=(0, 7200),
    l4_l2_queue=(0, 50), l4_irtt=(100, 10000), l4_l2_wait=(60, 3600),
    l4_node_gone=(0, 3600),
)
# 0 (= automatic) or at least this
PARAM_ZERO_OR_MIN = dict(link_pause_max=LINK_PAUSE_MIN, l4_node_gone=10)

# statistics history (core/routing/history.py): upper bounds of the round trip classes 0..6 in 10 ms; class 7 is
# everything above. Here so the GUI's pure helpers (history_stats) need not load the history writer.
RTT_CLASSES = (10, 20, 50, 100, 200, 500, 1000)
