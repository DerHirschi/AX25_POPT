"""
PoPT (PRIO 64 A1, not in TNN): "link disturbed" - a neighbour whose L2 link does not get frames through counts
as quality 0 before L3RTT (180 s) or the L2 retries end the link.

Signals, read only from the routing worker (getattr defaults: fakes, other connection types):
- the port device is down (port.device_up() false: AXIP/KISS-TCP gone),
- the L2 connection has n2 >= FAULT_N2 (T1 ran out that often in a row, 0 again on every acknowledgement),
- the oldest unacknowledged I frame has not moved for FAULT_UNACK_S.
A disturbed neighbour gets quality 0 in getquality(): find_best takes another way and the next reports
(CHANGES, INP every 10 s) tell the neighbours - the same calculation as for the reports, no own message.
Good again only after FAULT_CLEAR_S without any signal (hysteresis: at most one on/off per minute).
The neighbour is not disconnected; the L2 retries and L3RTT go on as before.
Switch: params['link_fault'] (0 = off, the default).
"""
import time

from cfg.logger_config import logger

FAULT_N2 = 3            # T1 expiries in a row
FAULT_UNACK_S = 60.0    # s the oldest unacknowledged frame may stand still
FAULT_CLEAR_S = 60.0    # s without a signal until the neighbour is good again


class LinkFault:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._unack = {}        # peer call -> (oldest unacked seq, since)
        self._last_bad = {}     # peer call -> time the signal was last seen

    @staticmethod
    def _port_up(port) -> bool:
        check = getattr(port, 'device_up', None)
        if not callable(check):
            return True
        try:
            return bool(check())
        except Exception:       # a port without device state counts as up (no signal from it)
            return True

    def signal(self, peer, port, now: float) -> str:
        """'' = fine, else the reason (for the log)."""
        if port is not None and not self._port_up(port):
            return 'device down'
        conn = peer.conn
        if conn is None:
            return ''
        if int(getattr(conn, 'n2', 0) or 0) >= FAULT_N2:
            return f'n2 {int(conn.n2)}'
        unack = getattr(conn, 'tx_buf_unACK', None) or {}
        if not unack:
            self._unack.pop(peer.call, None)
            return ''
        try:
            oldest = min(unack)
        except (TypeError, ValueError):     # keys not comparable: no signal from the buffer
            return ''
        seen = self._unack.get(peer.call)
        if seen is None or seen[0] != oldest:
            self._unack[peer.call] = (oldest, now)
            return ''
        if now - seen[1] >= FAULT_UNACK_S:
            return f'unacked {int(now - seen[1])} s'
        return ''

    def update(self, peers, port_of, log_change, enabled: bool) -> list:
        """Worker, once per second (db.lock held). Returns the peers whose state changed."""
        now = self._clock()
        changed = []
        for peer in peers:
            reason = ''
            if enabled and peer.is_up and not getattr(peer, 'internal', False):
                reason = self.signal(peer, port_of(peer.port_id), now)
            if reason:
                self._last_bad[peer.call] = now
                if not getattr(peer, 'fault', False):
                    peer.fault = True
                    changed.append(peer)
                    logger.info(f'Routing: link {peer.call} port {peer.port_id} disturbed ({reason}), '
                                f'routes over it count as unreachable')
                    log_change('link', f'{peer.call} port {peer.port_id} disturbed: {reason}')
                continue
            if not getattr(peer, 'fault', False):
                continue
            if enabled and peer.is_up and now - self._last_bad.get(peer.call, 0.0) < FAULT_CLEAR_S:
                continue
            peer.fault = False
            changed.append(peer)
            self._last_bad.pop(peer.call, None)
            self._unack.pop(peer.call, None)
            logger.info(f'Routing: link {peer.call} port {peer.port_id} no longer disturbed')
            log_change('link', f'{peer.call} port {peer.port_id} no longer disturbed')
        return changed
