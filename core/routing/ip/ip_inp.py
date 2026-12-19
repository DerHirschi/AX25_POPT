"""
INP option 'IP' <-> IP route/ARP tables (TheNetNode-CB src/l3inp.c update_options(),
rx_inp_broadcast(), src/l3tab.c del_node(), src/l7ip.c ccpipa()).

A node announcing a.b.c.d/n becomes the gateway for (a.b.c.d & mask)/n over NET/ROM:
    ARP  a.b.c.d  NET/ROM  -> node call      (automatic)
    IPR  net/n    NET/ROM  gateway a.b.c.d   (automatic)
only if we have an IP ourselves and AutoIPR (PARMS 12) allows it:
    0 = never, 1 = always, 2 = not host byte .0/.255, 3 = additionally same first octet.

Deviation from TNN (local only, no protocol change): when our own IP is set or changed, the
already known node addresses are applied at once (TNN only applies announcements received
after that, BERICHT_PHASE2_IP 2.9.3).

Several nodes announcing the same network (live network 2026-12-18: 192.168.24.0/24 from
three nodes), local only as well:
    - TNN rt_add() overwrites the route with every announcement (last one wins) and
      rt_drop()/arp_drop() of a leaving node removes it although others still announce it.
    - PoPT: the first announcer keeps the route/ARP entry, the others are kept as standby
      (shown with the holder, counter inp_ip_shared). Only the entries a node owns are
      removed; then the next standby announcer (sorted by call) takes over
      (counter inp_ip_takeover). Every case goes into the change log ('ip').
"""
from __future__ import annotations
from core.routing.ip.ip_codec import int2ip, netmask, parse_cidr
from core.routing.ip.ip_tables import NETROM


def parse_inp_ip(text: str) -> tuple[int, int]:
    """INP option text 'a.b.c.d/n' -> (ip, bits); (0, 0) if empty or bits 0 / > 32
    (rx_inp_broadcast(): invalid subnet bits -> ip not stored)."""
    if not text:
        return 0, 0
    try:
        address, bits = parse_cidr(text)
    except ValueError:
        return 0, 0
    if bits == 0 or bits > 32:
        return 0, 0
    return address, bits


class IpInpBinding:
    def __init__(self, service):
        self.svc = service
        self.known = {}             # node call -> (ip, bits) as announced (also when not applied)
        self.rejected = {}          # node call -> reason (AutoIPR check), for debugging
        self.standby = {}           # node call -> call holding the same network (shared)
        self._standby_seen = {}     # node call -> holder already reported (no repeat per broadcast)

    # ---- checks ---------------------------------------------------------------
    def accept_reason(self, address: int) -> str:
        """'' if the announcement may become a route, else the reason."""
        svc = self.svc
        autoipr = svc.autoipr()
        if not address:
            return 'no ip'
        if not svc.my_ip:
            return 'own ip not set'
        if autoipr == 0:
            return 'AutoIPR 0'
        if autoipr >= 2 and (address & 0xFF) in (0, 0xFF):
            return 'host byte 0/255'
        if autoipr >= 3 and (address & 0xFF000000) != (svc.my_ip & 0xFF000000):
            return 'other network (AutoIPR 3)'
        return ''

    # ---- apply / remove ---------------------------------------------------------
    def _holder(self, address: int, bits: int) -> str:
        """Node whose automatic route for this network is installed ('' if none)."""
        route = self.svc.routes.find_exact(address & netmask(bits), bits)
        return route.source if route is not None and route.auto else ''

    def _remove_entries(self, call: str, address: int, bits: int, takeover: bool = True) -> bool:
        """Remove the automatic entries this node owns (also if AutoIPR was switched off
        meanwhile); entries of another announcer of the same network stay.
        True if the node's route was removed."""
        self.standby.pop(call, None)
        if not address:
            return False
        net = address & netmask(bits)
        arp = self.svc.arp.find(address, NETROM)
        if arp is not None and arp.auto and arp.call == call:
            self.svc.arp.drop(address, NETROM, automatic=True)
        if self._holder(address, bits) != call:
            return False
        self.svc.routes.drop(net, bits, automatic=True)
        if not takeover:
            return True
        for other in sorted(c for c, (a, b) in self.known.items()
                            if c != call and b == bits and a & netmask(bits) == net and c in self.standby):
            self.standby.pop(other, None)
            if self._apply(other, *self.known[other]):
                self.svc.count('inp_ip_takeover')
                self.svc.log(f'INP {call}: ip route {int2ip(net)}/{bits} now via {other} (shared network)')
                break
        return True

    def _apply(self, call: str, address: int, bits: int) -> bool:
        """True if the node's route was installed."""
        self.standby.pop(call, None)
        reason = self.accept_reason(address)
        if reason:
            if address:
                self.rejected[call] = reason
            else:
                self.rejected.pop(call, None)
            return False
        self.rejected.pop(call, None)
        holder = self._holder(address, bits)
        if holder and holder != call and holder in self.known:
            self.standby[call] = holder
            if self._standby_seen.get(call) != holder:
                self._standby_seen[call] = holder
                self.svc.count('inp_ip_shared')
                self.svc.log(f'INP {call}: ip {int2ip(address & netmask(bits))}/{bits} also announced by '
                             f'{holder}, route stays via {holder}')
            return False
        self._standby_seen.pop(call, None)
        arp = self.svc.arp.find(address, NETROM)
        if arp is None or not arp.auto or arp.call == call or arp.call not in self.known:
            self.svc.arp.add(address, NETROM, call, auto=True)
        self.svc.routes.add(address, bits, gateway=address, iface=NETROM, auto=True, source=call)
        return True

    def node_ip(self, call: str, text: str) -> bool:
        """update_options() for the IP part: called whenever options of the node were
        accepted from its best neighbour. `text` '' means: no IP reported (-> removed).
        Returns True if the node's IP changed."""
        address, bits = parse_inp_ip(text)
        old = self.known.get(call, (0, 0))
        # TNN drops and re-adds on every accepted option update (refreshes manual overrides too).
        # An unchanged announcement keeps its network (no takeover by a standby announcer).
        self._remove_entries(call, *old, takeover=(address, bits) != old)
        if address:
            self.known[call] = (address, bits)
        else:
            self.known.pop(call, None)
            self.rejected.pop(call, None)
            self._standby_seen.pop(call, None)
        self._apply(call, address, bits)
        changed = (address, bits) != old
        if changed:
            self.svc.log(f'INP {call}: ip {text or "-"}' + (f' (not used: {self.rejected[call]})'
                                                            if call in self.rejected else ''))
        return changed

    def node_removed(self, call: str):
        """del_node(): the node is gone -> its automatic ARP and IP route are removed."""
        old = self.known.pop(call, None)
        self.rejected.pop(call, None)
        self._standby_seen.pop(call, None)
        if old is not None:
            owned = self._remove_entries(call, *old)
            self.svc.log(f'node {call} lost: ip route {parse_text(old)} '
                         f'{"removed" if owned else "was not used by this node"}')

    def reapply_all(self):
        """Own IP or AutoIPR changed: rebuild the automatic entries from the known announcements."""
        for call, (address, bits) in list(self.known.items()):
            self.svc.arp.drop(address, NETROM, automatic=True)
            self.svc.routes.drop(address & netmask(bits), bits, automatic=True)
        self.standby.clear()
        self._standby_seen.clear()
        for call, (address, bits) in list(self.known.items()):
            self._apply(call, address, bits)

    def shared_networks(self) -> dict:
        """(net, bits) -> sorted calls, for networks announced by more than one node."""
        nets = {}
        for call, (a, b) in self.known.items():
            nets.setdefault((a & netmask(b), b), []).append(call)
        return {key: sorted(calls) for key, calls in nets.items() if len(calls) > 1}

    def snapshot(self) -> list:
        shared = {}
        for (net, bits), calls in self.shared_networks().items():
            for call in calls:
                shared[call] = [c for c in calls if c != call]
        result = []
        for call, (a, b) in sorted(self.known.items()):
            reason = self.rejected.get(call, '')
            if call in self.standby:
                reason = f'shared network, route via {self.standby[call]}'
            result.append(dict(call=call, ip=f'{int2ip(a)}/{b}',
                               used=call not in self.rejected and call not in self.standby,
                               standby=call in self.standby, shared_with=shared.get(call, []),
                               reason=reason))
        return result


def parse_text(entry: tuple) -> str:
    return f'{int2ip(entry[0])}/{entry[1]}'
