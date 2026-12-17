"""
PING (TheNetNode-CB src/l7ip.c ccpping(), src/l3ip.c pingem(), icmp_input()).

Echo request: id 0, seq 0, data = tic10 (4 bytes) + request token (4 bytes), like TNN
(tic10 + user pointer). The reply is delivered asynchronously:
    'Ping response from a.b.c.d rtt = Nms, ttl = N'
"""
from collections import deque

from core.routing.ip import ip_codec as c

RESULTS_MAX = 100


class PingService:
    def __init__(self, service):
        self.svc = service
        self._token = 0
        self._pending = {}          # token -> dict(requester, target, tic)
        self._results = deque(maxlen=RESULTS_MAX)
        self._seq = 0

    def ping(self, target: int, requester: str = '') -> int:
        """pingem(): 0 = no route, else the request token."""
        svc = self.svc
        if svc.routes.lookup(target) is None and target != svc.my_ip:
            return 0
        self._token = (self._token % 0xFFFFFFFF) + 1
        tic = svc.engine.tic10() & 0xFFFFFFFF
        self._pending[self._token] = dict(requester=requester, target=target, tic=tic)
        if len(self._pending) > 64:
            for key in sorted(self._pending)[:32]:
                del self._pending[key]
        data = tic.to_bytes(4, 'big') + self._token.to_bytes(4, 'big')
        svc.router.send(svc.my_ip, target, c.ICMP_PTCL, c.build_echo(c.ICMP_ECHO, 0, 0, data),
                        tos=c.LOW_DELAY)
        return self._token

    def reply(self, header: c.IpHeader, icmp: dict):
        data = icmp['data']
        if len(data) < 8:
            return
        tic = int.from_bytes(data[:4], 'big')
        token = int.from_bytes(data[4:8], 'big')
        pending = self._pending.pop(token, None)
        if pending is None:
            return
        rtt = max(10, ((self.svc.engine.tic10() - tic) & 0xFFFFFFFF) * 10)
        self._add(token, pending['requester'],
                  f'Ping response from {c.int2ip(header.src)} rtt = {rtt}ms, ttl = {header.ttl}')

    def icmp_error(self, header: c.IpHeader, icmp: dict):
        """An ICMP error about one of our echo requests: report it to the requester (PoPT
        extension of the TNN text; TNN ignores ICMP errors)."""
        data = bytes(icmp['data'])      # offending header (original length field) + 8 bytes
        ihl = (data[0] & 0x0F) << 2 if data else 0
        if ihl < c.IPLEN or len(data) < ihl + 1 or data[9] != c.ICMP_PTCL or data[ihl] != c.ICMP_ECHO:
            return
        inner_dst = int.from_bytes(data[16:20], 'big')
        names = {(c.ICMP_DEST_UNREACH, c.ICMP_HOST_UNREACH): 'host unreachable',
                 (c.ICMP_DEST_UNREACH, c.ICMP_NET_UNREACH): 'net unreachable',
                 (c.ICMP_DEST_UNREACH, c.ICMP_FRAG_NEEDED): 'fragmentation needed'}
        reason = names.get((icmp['type'], icmp['code']),
                           'time exceeded' if icmp['type'] == c.ICMP_TIME_EXCEED
                           else f'icmp type {icmp["type"]} code {icmp["code"]}')
        for token, pending in list(self._pending.items()):
            if pending['target'] == inner_dst:
                del self._pending[token]
                self._add(token, pending['requester'],
                          f'Ping to {c.int2ip(inner_dst)}: {reason} (from {c.int2ip(header.src)})')
                break

    def _add(self, token: int, requester: str, text: str):
        self._seq += 1
        self._results.append(dict(seq=self._seq, token=token, requester=requester, text=text))

    def results(self, after_seq: int = 0) -> list:
        return [dict(r) for r in self._results if r['seq'] > after_seq]
