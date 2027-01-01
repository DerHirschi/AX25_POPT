"""
APRS limits and defaults that settings dialogs and the core both need (R58, way to S2 ratchet 0).
Plain values only: no imports, no state. The modules that use them import them from here.
"""

# built-in APRS server: fixed limits (SECURITY>APRS-2 MUSS-P3: no setting goes beyond them)
MAX_CLIENTS = 16
MAX_PER_IP = 2
LOOPBACK_MAX = 4                # own slots of clients on this machine (R40 SOLL-3)
PBKDF2_BUDGET = 6               # password checks for all clients together per window (R40 MUSS-1)
PBKDF2_WINDOW = 10.0
SECRET_MAX_LEN = 128
LOGIN_TIMEOUT_LOCAL = 15.0
LOGIN_TIMEOUT_PUBLIC = 10.0
IDLE_TIMEOUT = 30 * 60.0
STALL_TIMEOUT = 60.0
KEEPALIVE = 20.0
RX_LINES_PER_SEC = 10
LINE_MAX = 510
INBUF_MAX = 4096
OUT_LINES_MAX = 256
OUT_BYTES_MAX = 64 * 1024
FEED_QUEUE_MAX = 5000
SECRET_MIN_LEN = 12
DEFAULT_PORT = 14580

# node table (aprs_ais 'aprs_node_keep_days' / 'aprs_node_max')
APRS_NODE_KEEP_DAYS_DEFAULT = 30
APRS_NODE_MAX_DEFAULT = 20000           # stations in the node table (CORE>APRS-4: without it the table grew
NODE_MAX_RANGE = (1000, 200000)         # without end with a world wide APRS-IS filter)
NODE_KEEP_DAYS_RANGE = (0, 3650)

# WX packets in the DB (aprs_ais 'aprs_wx_keep_days')
WX_KEEP_DAYS_DEFAULT = 365      # PRIO 23 F2; 0 = keep forever

# digipeater: total WIDEn-N / TRACEn-N hops we help a packet to (R80, doc/protokolle/aprs_digi_hops.md)
DIGI_MAX_HOPS_DEFAULT = 2
DIGI_MAX_HOPS_RANGE = (1, 7)

# C1 (user decision N8/7): weather reports that come over APRS-IS are kept only up to this distance from the own
# position (km); from radio all of them. Without an own position the distance is not known: kept
WX_IS_MAX_KM = 200
