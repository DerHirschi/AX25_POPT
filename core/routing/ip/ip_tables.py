"""
IP route table and ARP table (TheNetNode-CB src/l7ip.c rt_add/route_find/rt_drop/rt_find,
arp_add/find_arp/arp_drop/res_arp/arpsrv).

Owner: the routing worker thread (readers hold engine.db.lock).

Interfaces: NETROM, KERNEL or an AX.25 port id (int).
Deviation from TNN (documented, local only): the destination is always masked when an entry
is added – TNN's KERNELIF SETKIP adds an unmasked route that never matches (BERICHT_PHASE2_IP 2.9.1).
"""
from __future__ import annotations
from dataclasses import dataclass, field

from core.routing.ip.ip_codec import int2ip, netmask

NETROM = 'NETROM'
KERNEL = 'KERNEL'

ARP_TIMER_MIN = 60          # l3ip.c ARPtimer: learned AX.25 entries live 60 minutes


def iface_key(iface) -> str:
    """Stable sort/compare key for an interface (NETROM, KERNEL or port id)."""
    return str(iface)


@dataclass
class IpRoute:
    dest: int
    bits: int
    gateway: int = 0            # 0: the destination itself is the next hop
    iface: object = NETROM      # NETROM | KERNEL | port id
    metric: int = 0
    dynamic: bool = False       # flag 'D' (RTDYNAMIC)
    auto: bool = False          # created by INP / ARP automatics (TNN automatic_flag)
    source: str = ''            # node call for INP routes (debug)

    @property
    def text(self) -> str:
        return f'{int2ip(self.dest)}/{self.bits}'


@dataclass
class ArpEntry:
    dest: int
    iface: object               # NETROM | port id
    call: str
    digis: list = field(default_factory=list)
    mode: int = 0               # 0 = default (by TOS), 1 = DG, 2 = VC (TNN dgmode)
    publish: bool = False
    timer: int = 0              # minutes left, 0 = permanent
    auto: bool = False

    @property
    def hwtype(self) -> int:
        return 0 if self.iface == NETROM else 3


class IpRouteTable:
    """Ordered by bits, longest prefix first (TNN keeps IP_Routes sorted the same way)."""

    def __init__(self):
        self.routes: list[IpRoute] = []

    def __len__(self):
        return len(self.routes)

    def find_exact(self, dest: int, bits: int):
        dest &= netmask(bits)
        for route in self.routes:
            if route.dest == dest and route.bits == bits:
                return route
        return None

    def add(self, dest: int, bits: int, gateway: int = 0, iface=NETROM, metric: int = 0,
            dynamic: bool = False, auto: bool = False, source: str = '') -> IpRoute:
        """rt_add(): update an existing entry (auto flag only set for a new entry) or insert."""
        bits = max(0, min(32, int(bits)))
        dest &= netmask(bits)
        route = self.find_exact(dest, bits)
        if route is None:
            route = IpRoute(dest, bits, auto=auto)
            index = 0
            while index < len(self.routes) and self.routes[index].bits >= bits:
                index += 1
            self.routes.insert(index, route)
        route.gateway, route.iface, route.metric, route.dynamic = int(gateway), iface, int(metric), bool(dynamic)
        if source:
            route.source = source
        return route

    def drop(self, dest: int, bits: int, automatic: bool = False) -> bool:
        """rt_drop(): an automatic call never removes a manual entry."""
        route = self.find_exact(dest, bits)
        if route is None or (automatic and not route.auto):
            return False
        self.routes.remove(route)
        return True

    def lookup(self, target: int):
        """rt_find(): longest matching prefix."""
        for route in self.routes:
            if (target & netmask(route.bits)) == route.dest:
                return route
        return None

    def entries(self) -> list[IpRoute]:
        return list(self.routes)


class ArpTable:
    def __init__(self):
        self.entries_list: list[ArpEntry] = []

    def __len__(self):
        return len(self.entries_list)

    def find(self, dest: int, iface):
        """find_arp(): by address and interface."""
        for entry in self.entries_list:
            if entry.dest == dest and entry.iface == iface:
                return entry
        return None

    def resolve(self, dest: int, netrom: bool):
        """res_arp(): by address and hardware type (NET/ROM or AX.25)."""
        for entry in self.entries_list:
            if entry.dest == dest and (entry.iface == NETROM) == netrom:
                return entry
        return None

    def by_call(self, call: str):
        for entry in self.entries_list:
            if entry.call == call:
                return entry
        return None

    def add(self, dest: int, iface, call: str, digis=None, mode: int = 0, timer: int = 0,
            publish: bool = False, auto: bool = False) -> ArpEntry:
        """arp_add(): update or append (auto flag only set for a new entry)."""
        entry = self.find(dest, iface)
        if entry is None:
            entry = ArpEntry(dest, iface, call, auto=auto)
            self.entries_list.append(entry)
        entry.call = call
        entry.digis = list(digis or [])[:2]
        entry.mode, entry.timer, entry.publish = int(mode), int(timer), bool(publish)
        return entry

    def drop(self, dest: int, iface, automatic: bool = False) -> bool:
        entry = self.find(dest, iface)
        if entry is None or (automatic and not entry.auto):
            return False
        self.entries_list.remove(entry)
        return True

    def minute_tick(self) -> list[ArpEntry]:
        """arpsrv(): count timers down, return the expired entries (already removed)."""
        expired = []
        for entry in list(self.entries_list):
            if entry.timer and entry.timer > 0:
                entry.timer -= 1
                if entry.timer == 0:
                    self.entries_list.remove(entry)
                    expired.append(entry)
        return expired

    def entries(self) -> list[ArpEntry]:
        return list(self.entries_list)
