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
"""
from core.routing.ip.ip_codec import netmask, parse_cidr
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
    def _remove_entries(self, call: str, address: int, bits: int):
        # automatic entries are always removed, also if AutoIPR was switched off meanwhile
        if address:
            self.svc.arp.drop(address, NETROM, automatic=True)
            self.svc.routes.drop(address & netmask(bits), bits, automatic=True)

    def _apply(self, call: str, address: int, bits: int):
        reason = self.accept_reason(address)
        if reason:
            if address:
                self.rejected[call] = reason
            else:
                self.rejected.pop(call, None)
            return
        self.rejected.pop(call, None)
        self.svc.arp.add(address, NETROM, call, auto=True)
        self.svc.routes.add(address, bits, gateway=address, iface=NETROM, auto=True, source=call)

    def node_ip(self, call: str, text: str) -> bool:
        """update_options() for the IP part: called whenever options of the node were
        accepted from its best neighbour. `text` '' means: no IP reported (-> removed).
        Returns True if the node's IP changed."""
        address, bits = parse_inp_ip(text)
        old = self.known.get(call, (0, 0))
        # TNN drops and re-adds on every accepted option update (refreshes manual overrides too)
        self._remove_entries(call, *old)
        if address:
            self.known[call] = (address, bits)
        else:
            self.known.pop(call, None)
            self.rejected.pop(call, None)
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
        if old is not None:
            self._remove_entries(call, *old)
            self.svc.log(f'node {call} lost: ip route {parse_text(old)} removed')

    def reapply_all(self):
        """Own IP or AutoIPR changed: rebuild the automatic entries from the known announcements."""
        for call, (address, bits) in list(self.known.items()):
            self.svc.arp.drop(address, NETROM, automatic=True)
            self.svc.routes.drop(address & netmask(bits), bits, automatic=True)
        for call, (address, bits) in list(self.known.items()):
            self._apply(call, address, bits)

    def snapshot(self) -> list:
        from core.routing.ip.ip_codec import int2ip
        return [dict(call=call, ip=f'{int2ip(a)}/{b}', used=call not in self.rejected,
                     reason=self.rejected.get(call, ''))
                for call, (a, b) in sorted(self.known.items())]


def parse_text(entry: tuple) -> str:
    from core.routing.ip.ip_codec import int2ip
    return f'{int2ip(entry[0])}/{entry[1]}'
