""" State of the host links: one HostLink per neighbour, remote users, the destination table.

Only the engine changes these objects, under the engine lock. No I/O here: a HostLink has a
sink (bytes out) and a closer (ask the transport to disconnect), both called outside the lock.
"""
from collections import deque

ST_UNKNOWN = 'unknown'      # connected, waiting for /..HOST
ST_HOST    = 'host'         # handshake done


class HostLink:

    def __init__(self, link_id, sink, closer, peer: str, outgoing: bool, encoding: str, now: float):
        self.link_id    = link_id
        self.sink       = sink              # callable(bytes)
        self.closer     = closer            # callable(reason) or None
        self.peer       = str(peer or '').lower()   # configured partner name ('' = any)
        self.expect     = ''                # host name the partner must announce ('' = take it)
        self.outgoing   = bool(outgoing)
        self.encoding   = encoding
        self.state      = ST_UNKNOWN
        # radio boundary (PRIO 56): on_air = the link goes over radio (AX.25, NET/ROM); net = an
        # internet link (TCP) whose lines must stay off the air (sysop switch 'to_radio' clears it)
        self.on_air     = True
        self.net        = False
        self.host       = ''                # announced host name
        self.rev        = ''
        self.features   = ''
        self.since      = now
        self.statetime  = now
        # PING/PONG (TNN permlink test*/rx/txtime)
        self.rxtime     = 0
        self.txtime     = 0
        self.test_wait  = 0.0
        self.test_next  = 0.0
        self.pong_time  = 0.0              # last PONG (converse window)
        # counters
        self.lines_rx   = 0
        self.lines_tx   = 0
        self.bytes_rx   = 0
        self.bytes_tx   = 0
        self.dropped    = 0
        # state dump to this new neighbour, passed on in pieces (and the lines behind it)
        self.backlog    = deque()
        self.backlog_bytes = 0
        self.burst      = 0                 # bytes for this link in the current delivery (_lsend/_pump)
        self.pending    = None              # callable() -> bytes the transport still has to send
        self._rate      = deque()
        self._rate_warned = False
        self._fwd_rate  = deque()

    # Output of the engine goes through _flush like that of a user
    @property
    def call(self) -> str:
        return f"link {self.host or self.peer or self.link_id}"

    @property
    def nick_ok(self) -> bool:
        return 'n' in self.features

    @property
    def name(self) -> str:
        return self.host or self.peer

    def rtt(self) -> int:
        return (self.rxtime + self.txtime) // 2

    @staticmethod
    def _window(dq, now: float, lines: int, window: float) -> bool:
        while dq and now - dq[0] >= window:
            dq.popleft()
        if len(dq) < lines:
            dq.append(now)
            return True
        return False

    def rate_ok(self, now: float, lines: int, window: float) -> (bool, bool):
        """ Inbound lines per window. Returns (allowed, warn_now). """
        if lines <= 0:
            return True, False
        if self._window(self._rate, now, lines, window):
            self._rate_warned = False
            return True, False
        self.dropped += 1
        warn = not self._rate_warned
        self._rate_warned = True
        return False, warn

    def fwd_ok(self, now: float, lines: int, window: float) -> bool:
        """ Unknown host commands passed on, per window """
        if lines <= 0:
            return True
        return self._window(self._fwd_rate, now, lines, window)


class RemoteUser:
    """ A user on another host, learnt from one link (TNN: CT_USER with via). """

    def __init__(self, link_id, name: str, host: str, now: float):
        self.link_id    = link_id
        self.name       = name
        self.host       = host
        self.call       = name
        self.nick       = ''
        self.pers       = ''
        self.away       = ''
        self.away_time  = 0.0
        self.operator   = False     # remote global operator: display only, never local rights
        self.channels   = {}        # channel -> channel op
        self.join_time  = {}        # channel -> time of the USER line
        self.login_time = now
        self.sysop      = False
        self.notify     = set()     # local-user API used by the distribution code
        self.filter     = set()

    def display_name(self) -> str:
        return f"{self.name}:{self.nick}" if self.nick else self.name

    def is_op(self, channel: int) -> bool:
        return bool(self.channels.get(channel, False))

    @property
    def channel(self) -> int:
        return next(iter(self.channels), -1)


class Destination:
    __slots__ = ('name', 'link_id', 'rtt', 'rev', 'last_sent')

    def __init__(self, name: str, link_id, rev: str):
        self.name      = name
        self.link_id   = link_id
        self.rtt       = 0
        self.rev       = rev
        self.last_sent = 0
