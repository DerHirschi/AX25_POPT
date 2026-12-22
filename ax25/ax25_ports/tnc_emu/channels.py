"""
Channel buffers of the emulator (spec §7, §8.3, §9).

Channel 0: status messages of channel 0 (CONNECT REQUEST) and monitor frames.
Channel n: one queue with info packets and link status messages in time order; 'G' takes the oldest
entry of the requested kind (G = any, G0 = info, G1 = status).
"""
import time
from collections import deque

INFO, STATUS = 0, 1
MAX_BLOCK = 256                 # bytes per hostmode info block
MONITOR_MAX = 256               # monitor frames kept (oldest dropped, spec §9)
CH0_STATUS_MAX = 64             # [PoPT] channel 0 status lines kept (CONNECT REQUEST flood, HAERTE R40)


class Entry:
    __slots__ = ('kind', 'data', 'stamp')

    def __init__(self, kind: int, data: bytes, stamp: float):
        self.kind = kind
        self.data = data
        self.stamp = stamp


class MessageQueue:
    def __init__(self, max_items: int = 0):
        self._items = deque()
        self.max_items = max_items      # 0: no limit by count (the byte limit is the session's, MUSS-4)
        self.dropped = 0

    def put_info(self, data: bytes, stamp: float):
        data = bytes(data)
        for i in range(0, len(data), MAX_BLOCK):
            self._items.append(Entry(INFO, data[i:i + MAX_BLOCK], stamp))

    def put_status(self, text: str, stamp: float):
        if self.max_items and len(self._items) >= self.max_items:
            self._items.popleft()       # the oldest goes: a flood never grows the queue
            self.dropped += 1
        self._items.append(Entry(STATUS, text, stamp))

    def take(self, kind=None):
        """ Oldest entry of the kind (None = any), removed; None if there is none. """
        for entry in self._items:
            if kind is None or entry.kind == kind:
                self._items.remove(entry)
                return entry
        return None

    def count(self, kind=None) -> int:
        if kind is None:
            return len(self._items)
        return sum(1 for e in self._items if e.kind == kind)

    def byte_count(self) -> int:
        return sum(len(e.data) for e in self._items)

    def clear(self):
        self._items.clear()

    def __bool__(self):
        return bool(self._items)


class MonitorFrame:
    """ One monitored frame: TF header text and info bytes (None = no info part, code 4). """
    __slots__ = ('header', 'info', 'stamp')

    def __init__(self, header: str, info, stamp: float):
        self.header = header
        self.info = info
        self.stamp = stamp


class Channel:
    """ Connection channel 1..n. """

    def __init__(self, number: int):
        self.number = number
        self.queue = MessageQueue()
        self.mycall = ''
        self.dest = ''
        self.digis = []
        self.active = False         # link not disconnected (set on C / incoming, cleared on link down)
        self.up = False             # CONNECTED reported for the current link (cleared on link down / new C)
        self.params = {}
        self.overflow = False       # RX limit reached, link cut (HAERTE R40 MUSS-4)

    def reset(self, mycall: str, params: dict):
        """ Back to the channel 0 values (after disconnect, D on a free channel, reset). """
        self.mycall = mycall
        self.dest = ''
        self.digis = []
        self.active = False
        self.up = False
        self.params = dict(params)
        self.overflow = False


class ChannelTable:
    def __init__(self, count: int, clock=time.time):
        self.clock = clock
        self.ch0_status = MessageQueue(CH0_STATUS_MAX)
        self.monitor = deque(maxlen=MONITOR_MAX)
        self.monitor_rest = None        # info bytes of the last header sent with code 5
        self.channels = [Channel(n) for n in range(1, count + 1)]

    @property
    def count(self) -> int:
        return len(self.channels)

    def get(self, number: int) -> Channel:
        return self.channels[number - 1]

    def active_count(self) -> int:
        return sum(1 for ch in self.channels if ch.active)

    def first_free(self):
        for ch in self.channels:
            if not ch.active:
                return ch
        return None

    def find_link(self, own_call: str, dest: str):
        for ch in self.channels:
            if ch.active and ch.dest == dest and ch.mycall == own_call:
                return ch
        return None

    def pending_list(self) -> list:
        """ XHOST list: 1 for monitor/status of channel 0, n+1 for each channel with data. """
        out = []
        if self.monitor_rest is not None or self.monitor or self.ch0_status:
            out.append(1)
        for ch in self.channels:
            if ch.queue:
                out.append(ch.number + 1)
        return out

    def clear(self):
        self.ch0_status.clear()
        self.monitor.clear()
        self.monitor_rest = None
        for ch in self.channels:
            ch.queue.clear()
