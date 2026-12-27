"""
PRIO 104 K4: output throttle of the shell by the port of the connection (plan §3, SECURITY>PRP-29 §8).

Radio port: per answer at most baud / 8 x INTERVAL_S x share bytes ON AIR (at least CHUNK_MIN; the encoded
answer counts, SECURITY>PRP-32 SOLL-1), and after an answer of n bytes the next one waits its air time
(estimate_airtime with TXD and tail, NIT-1) / share: on average the shell output takes at most
`admin_shell_rate_pct` (10..50 %) of the port's air time. Over NET/ROM the port of the link to us counts.
AXIP / Telnet / intern: no radio channel, NET_CHUNK bytes per NET_INTERVAL_S.
Unknown port or any error: the slowest assumption (FALLBACK_BAUD), logged.
"""
import logging

from ax25.ax25_ports.port_group import estimate_airtime
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

INTERVAL_S = 4.0
CHUNK_MIN = 32
NET_CHUNK = 4096
NET_INTERVAL_S = 2.0
FALLBACK_BAUD = 300
NET_PORT_TYPES = ('AXIP', 'TELNET', 'INTERN')


def port_of(prp_root):
    conn = getattr(prp_root, 'connection', None)
    return getattr(conn, 'own_port', None)


def plan(port, pct: int) -> tuple:
    """ -> (bytes on air per answer, pause(n): seconds to wait after an answer of n bytes on air) """
    share = min(max(int(pct), 10), 50) / 100.0
    txd_ms = tail_ms = 0.0
    try:
        if port is not None and getattr(port, 'port_typ', None) in NET_PORT_TYPES:
            return NET_CHUNK, lambda n: max(0, int(n)) / (NET_CHUNK / NET_INTERVAL_S)
        cfg = getattr(port, '_port_cfg', None) or {}
        baud = int(cfg.get('parm_baud'))
        if baud <= 0:
            raise ValueError('baud')
        txd_ms = float(cfg.get('parm_kiss_TXD', 30)) * 10
        tail_ms = float(cfg.get('parm_kiss_Tail', 15)) * 10
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_shell_rate', type(ex).__name__),
                      f"PRP shell: port speed unknown ({type(ex).__name__}), {FALLBACK_BAUD} Bd assumed")
        baud, txd_ms, tail_ms = FALLBACK_BAUD, 300.0, 150.0
    chunk = max(CHUNK_MIN, int(baud / 8.0 * share * INTERVAL_S))
    return chunk, lambda n: estimate_airtime(n, baud, txd_ms=txd_ms, tail_ms=tail_ms) / share
