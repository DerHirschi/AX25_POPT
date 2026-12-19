"""
L3 heard list (TNN mh.c 'l3heard', command L3MHEARD).

TNN l3netrom.c netrom_rx(): every NET/ROM L3 frame updates the entry of its
origin node (time, port, received bytes); frames routed on to a destination
add to the transmitted bytes of that destination's entry (l3netrom.c and
l3misc.c). The list keeps the last `max` nodes (TNN default 10, 0..5000,
'L3MH = <n>' as sysop).

Written by the routing worker thread, read by the CLI: callers hold
RoutingDB.lock.
"""
from __future__ import annotations
import time
from dataclasses import dataclass, field

L3MH_DEFAULT = 10
L3MH_MAX = 5000


@dataclass
class L3HeardEntry:
    call: str
    port_id: int = 0
    last: float = field(default_factory=time.time)
    rx_bytes: int = 0
    tx_bytes: int = 0


class L3Heard:
    def __init__(self, max_entries: int = L3MH_DEFAULT):
        self.max = int(max_entries)
        self.entries: dict[str, L3HeardEntry] = {}
        self.start = time.time()

    def rx(self, call: str, port_id: int, nbytes: int):
        """mh_update() + rx_bytes: L3 frame received from node `call`."""
        if self.max <= 0 or not call:
            return
        entry = self.entries.pop(call, None)
        if entry is None:
            entry = L3HeardEntry(call=call)
        entry.port_id = int(port_id)
        entry.last = time.time()
        entry.rx_bytes += int(nbytes)
        self.entries[call] = entry          # most recent last
        while len(self.entries) > self.max:
            del self.entries[next(iter(self.entries))]

    def tx(self, call: str, nbytes: int):
        """mh_lookup() + tx_bytes: L3 frame routed to node `call` (only known entries)."""
        entry = self.entries.get(call)
        if entry is not None:
            entry.tx_bytes += int(nbytes)

    def set_max(self, num: int) -> int:
        self.max = max(0, min(L3MH_MAX, int(num)))
        while len(self.entries) > self.max:
            del self.entries[next(iter(self.entries))]
        return self.max

    def clear(self, call: str = '') -> int:
        """'L3MH -' : all counters reset (entries without traffic removed), 'L3MH - <call>' deletes one."""
        if call:
            return 1 if self.entries.pop(call, None) is not None else 0
        for key in list(self.entries):
            if not (self.entries[key].rx_bytes or self.entries[key].tx_bytes):
                del self.entries[key]
            else:
                self.entries[key].rx_bytes = self.entries[key].tx_bytes = 0
        self.start = time.time()
        return len(self.entries)

    def newest_first(self) -> list[L3HeardEntry]:
        return list(reversed(list(self.entries.values())))
