"""
IP reassembly for datagrams to the own address (RFC 791 3.2, RFC 815; IP-RX2, netrom_popt_deviations.md 3.6).

One buffer per (src, dst, protocol, ident). Fragments never reach the protocol switch on their own. A buffer
lives ip.limits.reasm_timeout seconds from its first fragment; on timeout ICMP time exceeded (code 1, fragment
reassembly) goes back only if fragment 0 was there (RFC 792 / RFC 1122 3.3.2); checked every second and on each
fragment. A datagram grows to 65535 bytes at most, all buffers together to REASM_MEMORY bytes; what does not fit is
dropped and counted (ipReasmFails). With REASM_MAX_BUFFERS in use the oldest buffer gives way (no ICMP), so one
sender of half datagrams cannot block all others. Runs under engine.db.lock like the router.
"""
import time

from core.routing.ip import ip_codec as c

REASM_MAX_DATAGRAM = 65535          # IP total length field
REASM_MEMORY = 256 * 1024           # all buffers together (payload bytes)
REASM_MAX_BUFFERS = 64


class _Buffer:
    __slots__ = ('born', 'first', 'pieces', 'total', 'size')

    def __init__(self, now: float):
        self.born = now
        self.first = None           # (header, payload) of fragment 0, for header and ICMP
        self.pieces = {}            # offset -> payload
        self.total = None           # payload length, known from the last fragment (MF clear)
        self.size = 0

    def complete(self) -> bool:
        if self.total is None or self.first is None:
            return False
        end = 0
        for offset in sorted(self.pieces):
            if offset > end:
                return False
            end = max(end, offset + len(self.pieces[offset]))
        return end >= self.total

    def payload(self) -> bytes:
        data = bytearray(self.total)
        for offset in sorted(self.pieces):
            piece = self.pieces[offset]
            data[offset:offset + len(piece)] = piece
        return bytes(data)


class Reassembly:
    def __init__(self, service, clock=time.monotonic):
        self.svc = service
        self.clock = clock
        self.buffers = {}

    def memory(self) -> int:
        return sum(b.size for b in self.buffers.values())

    def timeout(self) -> int:
        return int(self.svc.limit('reasm_timeout') or 30)

    def add(self, header: c.IpHeader, payload: bytes):
        """one fragment for the own address; returns (header, payload) of the whole datagram or None"""
        svc = self.svc
        now = self.clock()
        self.expire(now)
        svc.count('ipReasmReqds')
        key = (header.src, header.dst, header.protocol, header.ident)
        payload = bytes(payload)
        end = header.offset + len(payload)
        buf = self.buffers.get(key)
        if buf is None:
            if len(self.buffers) >= REASM_MAX_BUFFERS:
                oldest = min(self.buffers, key=lambda k: self.buffers[k].born)
                self._fail(oldest, self.buffers[oldest], 'buffer table full, oldest dropped')
            buf = self.buffers[key] = _Buffer(now)
        if end > REASM_MAX_DATAGRAM - header.ihl or self.memory() + len(payload) > REASM_MEMORY:
            return self._fail(key, buf, f'too large ({end} bytes, buffers {self.memory()})')
        if header.mf and len(payload) % 8:
            return self._fail(key, buf, 'fragment not a multiple of 8')
        if not header.mf:
            if buf.total is not None and buf.total != end:
                return self._fail(key, buf, 'two last fragments')
            if any(off + len(piece) > end for off, piece in buf.pieces.items()):
                return self._fail(key, buf, 'fragment beyond the end')
            buf.total = end
        elif buf.total is not None and end > buf.total:
            return self._fail(key, buf, 'fragment beyond the end')
        if header.offset == 0:
            buf.first = (header, payload)
        if header.offset not in buf.pieces or len(buf.pieces[header.offset]) < len(payload):
            buf.size += len(payload) - len(buf.pieces.get(header.offset, b''))
            buf.pieces[header.offset] = payload
        if not buf.complete():
            return None
        del self.buffers[key]
        first = buf.first[0]
        whole = c.IpHeader(tos=first.tos, ident=first.ident, df=first.df, mf=False, offset=0, ttl=first.ttl,
                           protocol=first.protocol, src=first.src, dst=first.dst, options=first.options)
        data = buf.payload()
        whole.length = whole.ihl + len(data)
        svc.count('ipReasmOKs')
        return whole, data

    def expire(self, now: float = None):
        now = self.clock() if now is None else now
        limit = self.timeout()
        for key in [k for k, b in self.buffers.items() if now - b.born >= limit]:
            buf = self.buffers.pop(key)
            self.svc.count('ipReasmFails')
            self.svc.drop('reasm_timeout', f'{c.int2ip(key[0])} id {key[3]}: {len(buf.pieces)} fragments')
            if buf.first is not None:
                header, payload = buf.first
                self.svc.router.icmp_output(header, payload, c.ICMP_TIME_EXCEED, 1)

    def _fail(self, key, buf, reason: str):
        if buf is not None:
            self.buffers.pop(key, None)
        self.svc.count('ipReasmFails')
        self.svc.drop('reasm_failed', f'{c.int2ip(key[0])} id {key[3]}: {reason}')
        return None

    def clear(self):
        self.buffers.clear()
