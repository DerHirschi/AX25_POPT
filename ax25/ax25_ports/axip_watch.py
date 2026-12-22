"""
PRIO 44: AXIP - is the UDP port of the other station open? (DEV-AX25, review DEV-Security)

Per AXIP port and per IP address of a peer. Three findings, each logged as a throttled WARNING with a hint for the
sysop of the other side, and an INFO line when it ends:

A 'port closed (ICMP)': ICMP port unreachable for that address, UNREACH_COUNT times in UNREACH_WINDOW_S without a
  frame from it in between (nothing listens there, or a firewall rejects with ICMP). Only a suspicion: anyone who
  knows our AXIP port can forge such ICMP (SECURITY>AX25-3 SOLL-1), so A never blocks, and ICMP counts only for
  addresses we sent to within UNREACH_WINDOW_S (SOLL-2: forged ICMP for other addresses cannot fill the table).
B 'source port wanders': the UDP source port of a call changes PORT_CHANGES times in PORT_WINDOW_S (NAT without a
  fixed port forwarding: our answers get through only while its NAT mapping is fresh).
C 'reachable only after its own transmission': our attempts (a frame to it after ATTEMPT_QUIET_S without a frame
  from it) stay unanswered for ATTEMPT_ANSWER_S, while the station keeps sending to us on its own between our
  attempts: FAILS_NEEDED of the last FAILS_OF attempts (firewall/NAT of the other side closed for incoming).

Being away for a while is no finding (Koordination): no frames alone never trigger anything; A needs ICMP answers
(a station that is off sends none); an attempt counts for C only if the station sent to us after it and before
our next attempt (one outage gives one such attempt at most). This module never says 'dead': dead neighbours stay
with the NET/ROM router.

Optional block (port key parm_axip_watch_block, off; not in the schema: the router does not use the query yet,
NETROM>AX25-19): C for BLOCK_AFTER_S without a break -> unreachable() is True for BLOCK_FOR_S at most (or until C
ends). A never blocks (forgeable). Only a query for the router; the L2 traffic itself is not blocked.

Log (LOG_LEITFADEN, SECURITY>AX25-3 KANN-1): WARNING with calls and the masked address (fmt_addr, as the other
AXIP lines), at most WARN_MAX_PER_HOUR per port, then one line with the number left out; INFO without address.

Tk-free, clock injectable, tables bounded (MAX_PEERS, LRU). Not thread safe on its own: the AXIP port thread
calls rx/tx/unreachable/cron; readers from other threads use snapshot() (copies under a lock).
"""
import logging
import threading
import time
from collections import OrderedDict, deque

from ax25.ax25Error import fmt_addr
from cfg.log_helpers import Throttle

UNREACH_COUNT = 3
UNREACH_WINDOW_S = 600.0
PORT_CHANGES = 3
PORT_WINDOW_S = 1800.0
ATTEMPT_QUIET_S = 120.0         # an own frame after this long without a frame from the peer starts an attempt
ATTEMPT_ANSWER_S = 30.0         # answered if a frame from the peer comes within this time
ATTEMPT_GAP_S = 120.0           # attempts at least this far apart (T1 repeats of one connect are one attempt)
FAILS_OF = 4
FAILS_NEEDED = 3
ALIVE_S = 1800.0                # C: the peer sent to us within this time
BLOCK_AFTER_S = 1800.0
BLOCK_FOR_S = 3600.0
WARN_EVERY_S = 3600.0           # one WARNING per peer, finding and hour
WARN_MAX_PER_HOUR = 20          # all WARNINGs of one port per hour (SOLL-2)
MAX_PEERS = 256
CRON_EVERY_S = 1.0

FINDING_TEXT = {
    'A': 'ICMP reports the UDP port closed (nothing listens there or a firewall rejects?)',
    'B': 'UDP source port keeps changing (NAT without a fixed port forwarding?)',
    'C': 'only reachable shortly after its own transmission (firewall/NAT closed for incoming?)',
}


class _Peer:
    __slots__ = ('ip', 'port', 'calls', 'last_rx', 'last_tx', 'unreach', 'call_ports', 'port_changes',
                 'attempt', 'attempt_last', 'awaiting_alive', 'results', 'since', 'warned', 'block_until',
                 'block_used')

    def __init__(self, ip):
        self.ip = ip
        self.port = 0                   # last UDP port we sent to / heard from
        self.calls = OrderedDict()      # call -> last seen (at most 4)
        self.last_rx = None
        self.last_tx = None
        self.unreach = deque()          # times of ICMP port unreachable (A)
        self.call_ports = {}            # call -> last source port (B)
        self.port_changes = deque()     # times of source port changes (B)
        self.attempt = None             # start of the open attempt (C)
        self.attempt_last = None        # start of the last attempt
        self.awaiting_alive = False     # last attempt unanswered: counts if the peer sends before the next one
        self.results = deque(maxlen=FAILS_OF)   # True = answered, False = failed while the peer was alive
        self.since = {}                 # finding -> time it started
        self.warned = set()             # findings whose start was logged: only these log their end
        self.block_until = None
        self.block_used = False         # this episode of A/C has had its block


class AxipWatch:
    def __init__(self, port_id, logger: logging.Logger, clock=time.monotonic, block=lambda: False):
        self.port_id = port_id
        self._log = logger
        self._clock = clock
        self._block = block             # callable: parm_axip_watch_block of the port right now
        self._peers = OrderedDict()     # ip -> _Peer (LRU)
        self._warn = Throttle(interval=WARN_EVERY_S, clock=clock)
        self._lock = threading.Lock()
        self._cron_next = 0.0
        self._warn_times = deque()      # WARNINGs of this port in the last hour
        self._warn_left_out = 0
        self.icmp_seen = 0              # ICMP errors seen at all (also without address)
        self.icmp_dropped = 0           # ... for an address we did not send to (forged or old): not counted

    # --- input from the AXIP port
    def rx(self, call: str, addr):
        """ a frame from addr (ip, udp port) with the sender call """
        if not addr or not addr[0]:
            return
        now = self._clock()
        with self._lock:
            peer = self._peer(addr[0])
            peer.port = int(addr[1])
            peer.calls[call] = now
            peer.calls.move_to_end(call)
            while len(peer.calls) > 4:
                peer.calls.popitem(last=False)
            peer.last_rx = now
            peer.unreach.clear()                            # A: it answers from there
            self._end(peer, 'A', now, 'frames come from there again')
            # C: open attempt answered, or a failed attempt followed by its own transmission
            self._resolve_attempt(peer, now)
            if peer.attempt is not None and now - peer.attempt <= ATTEMPT_ANSWER_S:
                peer.attempt = None
                peer.results.append(True)
                self._end(peer, 'C', now, 'answered our call')
            elif peer.awaiting_alive:
                peer.awaiting_alive = False
                peer.results.append(False)
                self._check_c(peer, now)
            # B
            last = peer.call_ports.get(call)
            peer.call_ports[call] = int(addr[1])
            if last is not None and last != int(addr[1]):
                peer.port_changes.append(now)
                self._prune(peer.port_changes, now, PORT_WINDOW_S)
                if len(peer.port_changes) >= PORT_CHANGES:
                    self._start(peer, 'B', now)

    def tx(self, addr):
        """ a frame sent to addr """
        if not addr or not addr[0]:
            return
        now = self._clock()
        with self._lock:
            peer = self._peer(addr[0])
            peer.port = int(addr[1])
            peer.last_tx = now
            self._resolve_attempt(peer, now)
            quiet = peer.last_rx is None or now - peer.last_rx >= ATTEMPT_QUIET_S
            gap = peer.attempt_last is None or now - peer.attempt_last >= ATTEMPT_GAP_S
            if peer.attempt is None and quiet and gap and peer.last_rx is not None:
                # only peers we have heard: a never heard address is no finding of this kind
                peer.attempt = peer.attempt_last = now
                peer.awaiting_alive = False

    def count_icmp(self):
        """ an ICMP error without a usable address (Windows WSAECONNRESET): only counted (KANN-2) """
        with self._lock:
            self.icmp_seen += 1

    def unreachable_icmp(self, addr):
        """ ICMP port unreachable for a datagram we sent to addr """
        now = self._clock()
        with self._lock:
            self.icmp_seen += 1
            peer = self._peers.get(addr[0]) if addr and addr[0] else None
            if peer is None or peer.last_tx is None or now - peer.last_tx > UNREACH_WINDOW_S:
                self.icmp_dropped += 1      # not sent there lately: no entry, no line (SOLL-2)
                return
            self._peers.move_to_end(addr[0])
            peer.unreach.append(now)
            self._prune(peer.unreach, now, UNREACH_WINDOW_S)
            if len(peer.unreach) >= UNREACH_COUNT:
                self._start(peer, 'A', now, port=int(addr[1]))

    def cron(self):
        """ from the port loop: ends of findings by time, open attempts, block expiry (at most every 1 s) """
        now = self._clock()
        if now < self._cron_next:
            return
        self._cron_next = now + CRON_EVERY_S
        with self._lock:
            for peer in list(self._peers.values()):
                self._resolve_attempt(peer, now)
                self._prune(peer.unreach, now, UNREACH_WINDOW_S)
                if 'A' in peer.since and not peer.unreach:
                    self._end(peer, 'A', now, f'no ICMP for {int(UNREACH_WINDOW_S / 60)} min')
                self._prune(peer.port_changes, now, PORT_WINDOW_S)
                if 'B' in peer.since and not peer.port_changes:
                    self._end(peer, 'B', now, f'source port stable for {int(PORT_WINDOW_S / 60)} min')
                if 'C' in peer.since and (peer.last_rx is None or now - peer.last_rx > ALIVE_S):
                    self._end(peer, 'C', now, 'no longer heard (finding not confirmed)')
                self._block_check(peer, now)

    # --- queries
    def unreachable(self, ip: str = '', call: str = '') -> bool:
        """ block query for the router (DEV-NetRom): only with parm_axip_watch_block """
        if not self._block():
            return False
        now = self._clock()
        with self._lock:
            for peer in self._peers.values():
                if (ip and peer.ip == ip) or (call and call in peer.calls):
                    if peer.block_until is not None and now < peer.block_until:
                        return True
        return False

    def snapshot(self) -> list:
        """ copies for GUI/CLI: one dict per peer with a finding or a block """
        now = self._clock()
        with self._lock:
            res = []
            for peer in self._peers.values():
                if not peer.since and peer.block_until is None:
                    continue
                res.append(dict(ip=peer.ip, port=peer.port, calls=list(peer.calls),
                                findings={k: round(now - v) for k, v in peer.since.items()},
                                blocked=bool(self._block() and peer.block_until is not None
                                             and now < peer.block_until)))
            return res

    # --- internals
    def _peer(self, ip) -> _Peer:
        peer = self._peers.get(ip)
        if peer is None:
            peer = self._peers[ip] = _Peer(ip)
            while len(self._peers) > MAX_PEERS:
                self._peers.popitem(last=False)
        else:
            self._peers.move_to_end(ip)
        return peer

    @staticmethod
    def _prune(times: deque, now: float, window: float):
        while times and now - times[0] > window:
            times.popleft()

    def _resolve_attempt(self, peer, now):
        if peer.attempt is not None and now - peer.attempt > ATTEMPT_ANSWER_S:
            peer.attempt = None
            peer.awaiting_alive = True      # counts as failed once the peer sends on its own before our next try

    def _check_c(self, peer, now):
        if list(peer.results).count(False) >= FAILS_NEEDED:
            self._start(peer, 'C', now)

    def _who(self, peer, port=None, addr=True):
        calls = ','.join(peer.calls) or '?'
        where = f" {fmt_addr((peer.ip, port or peer.port))}" if addr else ''
        return f"Port {self.port_id}: AXIP {calls}{where}"

    def _warning(self, now, msg) -> bool:
        """ at most WARN_MAX_PER_HOUR per port; the next one after a full hour says how many were left out.
            True: the line was written """
        self._prune(self._warn_times, now, 3600.0)
        if len(self._warn_times) >= WARN_MAX_PER_HOUR:
            self._warn_left_out += 1
            return False
        if self._warn_left_out:
            msg += f" (+{self._warn_left_out} AXIP warnings of this port left out in the last hour)"
            self._warn_left_out = 0
        self._warn_times.append(now)
        self._log.warning(msg)
        return True

    def _start(self, peer, finding, now, port=None):
        if finding not in peer.since:
            peer.since[finding] = now
        if self._warn.allow((peer.ip, finding))[0]:
            hint = f" - ask the sysop to open UDP {port or peer.port}" if finding in ('A', 'C') else \
                " - ask the sysop for a fixed UDP port forwarding"
            if self._warning(now, f"{self._who(peer, port)}: {FINDING_TEXT[finding]}{hint}"):
                peer.warned.add(finding)        # an end line only for a start line that was written

    def _end(self, peer, finding, now, why):
        if peer.since.pop(finding, None) is None:
            return
        what = {'A': 'ICMP port closed', 'B': 'source port changes', 'C': 'reachable only after own transmission'}
        if finding in peer.warned:      # no end line for a throttled start (CLEANUP R39: forged ICMP, frame, ...)
            peer.warned.discard(finding)
            self._log.info(f"{self._who(peer, addr=False)}: {what[finding]} - ended, {why}")
        if finding == 'C':
            peer.block_until = None
            peer.block_used = False
            peer.results.clear()

    def _block_check(self, peer, now):
        if peer.block_until is not None and now >= peer.block_until:
            peer.block_until = None
            if self._block():
                self._log.info(f"{self._who(peer, addr=False)}: block lifted after {int(BLOCK_FOR_S / 60)} min")
        if peer.block_used:
            return
        if 'C' in peer.since and now - peer.since['C'] >= BLOCK_AFTER_S:     # never A alone (forgeable)
            peer.block_used = True
            peer.block_until = now + BLOCK_FOR_S
            if self._block():
                self._warning(now, f"{self._who(peer)}: not used as a route for {int(BLOCK_FOR_S / 60)} min "
                                   f"(parm_axip_watch_block)")
