""" A local converse user. Remote users (via host links): converse/hostlink.py """
from collections import deque


class LocalUser:
    """ State of one local user. Only the engine changes it, under the engine lock. """

    def __init__(self, handle, name: str, call: str, host: str, sink, encoding: str,
                 sysop: bool, now: float):
        self.handle     = handle        # key of the frontend (e.g. the AX25 connection)
        self.name       = name          # call without SSID, lower case (TNN)
        self.call       = call          # full call with SSID, for display in the GUI
        self.host       = host
        self.sink       = sink          # callable(bytes), called outside the engine lock
        self.encoding   = encoding or 'UTF-8'
        self.sysop      = bool(sysop)   # TNN 'operator' (node sysop or converse admin)
        self.node_sysop = bool(sysop)   # logged in as sysop at the node (the admin list adds to it)
        self.may_admin  = False         # proven call: the admin list may apply (engine.login)
        self.login_time = now
        self.last_input = now
        self.channels   = {}            # channel number -> channel op (bool), in join order
        self.channel    = -1            # default (talking) channel
        self.nick       = ''
        self.pers       = ''
        self.away       = ''
        self.away_time  = 0.0
        self.query      = ''
        self.verbose    = False
        self.beep       = False
        self.width      = 80
        self.notify     = set()
        self.filter     = set()
        self.invitation = -1
        self.lines_rx   = 0
        self.lines_tx   = 0
        self.dropped    = 0             # lines dropped by the flood protection
        self.tag        = ''            # shown in /who on this host, e.g. 'web' (PRIO 42)
        self.on_air     = False         # on a radio port: no lines of internet links (radio boundary)
        self.local_only = False         # True: nothing of this user goes to the host links
        self._rate      = deque()
        self._rate_warned = False

    def display_name(self) -> str:
        """ TNN makeName(): 'name' or 'name:nick' """
        return f"{self.name}:{self.nick}" if self.nick else self.name

    def is_op(self, channel: int) -> bool:
        return self.sysop or bool(self.channels.get(channel, False))

    def rate_ok(self, now: float, lines: int, window: float) -> (bool, bool):
        """ Sliding window flood protection. Returns (allowed, warn_now). """
        if lines <= 0:
            return True, False
        while self._rate and now - self._rate[0] >= window:
            self._rate.popleft()
        if len(self._rate) < lines:
            self._rate.append(now)
            self._rate_warned = False
            return True, False
        self.dropped += 1
        warn = not self._rate_warned
        self._rate_warned = True
        return False, warn
