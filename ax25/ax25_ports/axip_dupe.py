"""
AXIP I-frame duplicate filter (R43, KOORDINATION>AX25-52, doc/protokolle/foreign_protocols_axip_agwpe.md section
"I-frame duplicate filter"). Tk-free, no socket: ax25Port_AXIP asks it for every decoded frame.

IP can deliver a datagram twice, a copy seconds late; with modulo 8 AX.25 takes a late copy as new data once
the sequence numbers have wrapped. A copy = an I frame without P whose bytes (without CRC) equal those of an I frame
from the same IP address and UDP port less than the window ago. The window runs from the first copy.
"""
from collections import OrderedDict

from ax25.ax25_ports.axip_dupe_const import AXIP_I_DUPE_DEFAULT_S  # noqa: F401 (R62: for the link page)

AXIP_I_DUPE_MAX_KEYS = 1024
REPEATING_OFF_WINDOWS = 6           # rule 3c: off for this many windows (a file of zero blocks takes long)


_SABM_CTL = (0x2F, 0x6F)            # SABM, SABME without the P bit


def sabm_frame(raw: bytes) -> bool:
    """ True: SABM or SABME (AX-DUPE2: a late copy resets a running link) """
    raw = bytes(raw or b'')
    end = 0
    while end < len(raw) and not raw[end] & 0x01:
        end += 1
    if end >= len(raw) or (end + 1) % 7 or end < 13 or end + 1 >= len(raw):
        return False
    return (raw[end + 1] & 0xEF) in _SABM_CTL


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


def without_p(raw: bytes) -> bytes:
    """ the frame with its P bit cleared (both candidates when modulo 128 is possible, as i_frame_poll): a repeat
    after T1 carries P, the copy we dropped did not """
    raw = bytearray(raw or b'')
    end = 0
    while end < len(raw) and not raw[end] & 0x01:
        end += 1
    if end >= len(raw) or (end + 1) % 7 or end < 13 or end + 1 >= len(raw):
        return bytes(raw)
    raw[end + 1] &= 0xEF
    if not raw[end + 1] & 0x01 and (raw[13] & 0x60) != 0x60 and end + 2 < len(raw):
        raw[end + 2] &= 0xFE
    return bytes(raw)


class AxipIDupeFilter:
    """ Table (address, frame bytes) -> time the link layer took the frame as new. PP AX25-58:
    MUSS 1 - only frames L2 took go in (remember(), called by ax25Connection when V(R) moves): a repeat of a frame L2
             did not take (REJ after a loss, own RNR) is the only useful delivery and must pass;
    MUSS 2 - an entry drops at most ONE copy and is then deleted: real new data may have the same bytes (zero blocks
             modulo 8 in a one-way flow); a wrong drop then costs one REJ round, never a standstill. """
    def __init__(self, max_keys: int = AXIP_I_DUPE_MAX_KEYS):
        self._seen = OrderedDict()      # (address, frame bytes) -> (time the frame was taken, on_copy)
        self._max = max_keys
        self._dropped_raw = {}          # address -> (bytes of the last dropped copy, time)
        self._repeating = {}            # address -> filter off until (the peer sends the same bytes as new data)
        self.dropped = 0
        self.repeating = 0

    @staticmethod
    def _key(address, raw):
        return tuple(address or ('', 0)), bytes(raw or b'')

    def is_copy(self, address, raw: bytes, is_i: bool, poll: bool, window_s: float, now: float, frame=None) -> bool:
        """ True: drop this frame. Within window_s the link that took the frame decides (on_copy(frame) of
        remember(): only a copy it would take as new now is dropped, and it answers with REJ); without on_copy every
        match within the window is dropped. A drop ends the entry (at most one copy per entry, MUSS 2); a match the
        link lets pass keeps it (AX-DUPE3: the real late copy may still come after the wrap) """
        if not is_i or poll or window_s <= 0 or not self._seen:
            return False
        if self._repeating and now < self._repeating.get(tuple(address or ('', 0)), 0):
            return False
        key = self._key(address, raw)
        entry = self._seen.get(key)
        if entry is None:
            return False
        taken, on_copy = entry
        if not 0 <= now - taken < window_s:
            del self._seen[key]
            return False
        if on_copy is not None:
            try:
                if not on_copy(frame):
                    return False
            except Exception:              # noqa: the link may be gone - drop all the same (safe side)
                pass
        del self._seen[key]
        self.dropped += 1
        self._dropped_raw[tuple(address or ('', 0))] = (without_p(raw), now)
        if len(self._dropped_raw) > self._max:
            self._dropped_raw.pop(next(iter(self._dropped_raw)))
        return True

    def remember(self, address, raw: bytes, window_s: float, now: float, on_copy=None, store=True):
        """ L2 took this I frame as new: a copy within window_s from now is dropped once.
        on_copy(frame) -> bool: asked on a match whether to drop it (ax25Connection._axip_copy_dropped).
        store=False (a frame with P, never filtered): only the check of rule 3c """
        if window_s <= 0:
            return
        key = self._key(address, raw)
        last_drop = self._dropped_raw.pop(key[0], None)
        if last_drop is not None and last_drop[0] == without_p(key[1]) and 0 <= now - last_drop[1] < window_s:
            # the link took the very bytes we dropped (REJ repeat): it was new data, the peer repeats its content
            # (zero blocks modulo 8). Filtering this address costs more than it saves: off for six windows
            self._repeating[key[0]] = now + window_s * REPEATING_OFF_WINDOWS
            self.repeating += 1
            for stale in [a for a, t in self._repeating.items() if t <= now]:
                del self._repeating[stale]
        if not store or now < self._repeating.get(key[0], 0):
            return
        self._seen.pop(key, None)
        self._seen[key] = (now, on_copy)
        while len(self._seen) > self._max:
            self._seen.popitem(last=False)
        for old_key, (t, _cb) in list(self._seen.items())[:8]:  # a few of the oldest per call: the table stays small
            if now - t >= window_s:
                del self._seen[old_key]
            else:
                break

    def __len__(self):
        return len(self._seen)
