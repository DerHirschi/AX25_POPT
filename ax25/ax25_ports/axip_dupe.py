"""
AXIP I-frame duplicate filter (R43, KOORDINATION>AX25-52, doc/protokolle/foreign_protocols_axip_agwpe.md section
"I-frame duplicate filter"). Tk-free, no socket: ax25Port_AXIP asks it for every decoded frame.

IP can deliver a datagram twice, a copy seconds late; with modulo 8 AX.25 takes a late copy as new data once
the sequence numbers have wrapped. A copy = an I frame without P whose bytes (without CRC) equal those of an I frame
from the same IP address and UDP port less than the window ago. The window runs from the first copy.
"""
from collections import OrderedDict

AXIP_I_DUPE_DEFAULT_S = 10
AXIP_I_DUPE_MAX_KEYS = 1024


def i_frame_poll(raw: bytes):
    """ (is an I frame, P bit may be set) from the raw frame (address, control, ...; no CRC).
    The port does not know the modulo of the link: P is bit 4 of the control octet (modulo 8); unless the source SSID
    shows both reserved bits set (a plain modulo-8 frame), bit 0 of the second control octet (modulo 128) counts too.
    When in doubt the frame counts as a poll and is never filtered. """
    raw = bytes(raw or b'')
    end = 0
    while end < len(raw) and not raw[end] & 0x01:
        end += 1
    # address field: 7-octet calls, the last octet has bit 0 set; at least destination and source
    if end >= len(raw) or (end + 1) % 7 or end < 13 or end + 1 >= len(raw):
        return False, True
    ctl0 = raw[end + 1]
    if ctl0 & 0x01:
        return False, True                  # S or U frame
    poll = bool(ctl0 & 0x10)
    if (raw[13] & 0x60) != 0x60 and end + 2 < len(raw):
        poll = poll or bool(raw[end + 2] & 0x01)        # modulo 128 possible: second control octet
    return True, poll


class AxipIDupeFilter:
    def __init__(self, max_keys: int = AXIP_I_DUPE_MAX_KEYS):
        self._seen = OrderedDict()      # (address, frame bytes) -> time of the first copy
        self._max = max_keys
        self.dropped = 0

    def is_copy(self, address, raw: bytes, is_i: bool, poll: bool, window_s: float, now: float) -> bool:
        """ True: drop this frame (a copy within window_s); False: pass it on (and remember it if it is an I frame) """
        if not is_i or poll or window_s <= 0:
            return False
        key = (tuple(address or ('', 0)), bytes(raw))
        first = self._seen.get(key)
        if first is not None and 0 <= now - first < window_s:
            self.dropped += 1
            return True
        self._seen.pop(key, None)
        self._seen[key] = now
        while len(self._seen) > self._max:
            self._seen.popitem(last=False)
        for old_key, t in list(self._seen.items())[:8]:     # a few of the oldest per call: the table stays small
            if now - t >= window_s:
                del self._seen[old_key]
            else:
                break
        return False

    def __len__(self):
        return len(self._seen)
