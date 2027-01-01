"""
AX.25 segmentation with PID 0x08 on routing interlinks (TheNetNode-CB src/l3misc.c
i3tolnk(), src/l2rx.c pid8frag()).

L3 payloads longer than 256 bytes (e.g. IP datagrams up to 1500 bytes – TNN does not
fragment IP on NET/ROM routes) are sent as PID 0x08 I-frames of at most 256 bytes:
    first:     0x80 | n, original PID, data...
    following: n, data...                   (n = number of segments still to come)
The receiver collects them per link until n == 0.
"""
from __future__ import annotations
PID_SEGMENT = 0x08
MAX_INFO = 256
MAX_SEGMENTS = 127


def segment(pid: int, payload: bytes) -> list[tuple[int, bytes]]:
    """i3tolnk(): [(pid, payload)] for <= 256 bytes, else PID 8 segments; [] if too large."""
    payload = bytes(payload)
    if len(payload) <= MAX_INFO:
        return [(int(pid) & 0xFF, payload)]
    count = len(payload) // 255            # TNN: anz_frag = info / 255 following segments
    if count > MAX_SEGMENTS:
        return []
    frames = []
    pos = 0
    first = True
    while True:
        if first:
            head = bytes([0x80 | count, int(pid) & 0xFF])
            first = False
        else:
            head = bytes([count])
        chunk = payload[pos:pos + MAX_INFO - len(head)]
        pos += len(chunk)
        frames.append((PID_SEGMENT, head + chunk))
        if count == 0:
            break
        count -= 1
    return frames


class Pid8Reassembler:
    """pid8frag(): one per link; feed PID 8 info fields, get (pid, payload) when complete."""

    def __init__(self, max_len: int = MAX_INFO * (MAX_SEGMENTS + 1)):
        self._pid = None
        self._buf = bytearray()
        self._next = None                   # AX83-5: the count the next segment must carry
        self.max_len = max_len
        self.errors = 0

    def reset(self):
        self._pid = None
        self._buf = bytearray()
        self._next = None

    def rx(self, data: bytes):
        data = bytes(data)
        if not data:
            self.reset()
            return None
        remaining = data[0]
        if remaining & 0x80:
            if self._pid is not None:
                self.errors += 1            # previous packet incomplete
            if len(data) < 2:
                self.reset()
                return None
            self._pid = data[1]
            self._buf = bytearray(data[2:])
            remaining &= 0x7F
        else:
            if self._pid is None:
                self.errors += 1            # following segment without a first one
                return None
            if remaining != self._next:
                # AX83-5 (KOORDINATION>CORE-343): a segment lost, doubled or out of order - the count says so.
                # The packet is dropped (no wrong data to L3); the rest of it is ignored until the next first
                # segment. Before: every following segment was appended, a gap or a copy gave one wrong packet
                self.errors += 1
                self.reset()
                return None
            self._buf += data[1:]
        if len(self._buf) > self.max_len:
            self.errors += 1
            self.reset()
            return None
        if remaining:
            self._next = remaining - 1
            return None
        result = (self._pid, bytes(self._buf))
        self.reset()
        return result
