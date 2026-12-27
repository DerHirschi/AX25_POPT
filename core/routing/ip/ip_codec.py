# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
IPv4 / ICMP / ARP (AX.25) codec for IP over NET/ROM and AX.25 – pure functions, no state.

Reference: RFC 791 (IP), RFC 792 (ICMP), RFC 826 (ARP), RFC 1122; foreign_protocols_netrom.md §7.
"""
from __future__ import annotations
from dataclasses import dataclass

from ax25.ax25_netrom.codec import decode_ax25call, encode_ax25call

IPVERSION = 4
IPLEN = 20                  # standard IP header
ICMPLEN = 8
MAXTTL = 255
DEFAULT_TTL = 32            # TNN ipDefaultTTL (Ip_mib[2]) default; also the TTL TNN's own pings carry
NETROM_MTU = 236            # NET/ROM: 256 info bytes minus L3 + L4 header (20)

ICMP_PTCL = 1
TCP_PTCL = 6
UDP_PTCL = 17

# NET/ROM transport header for IP (foreign_protocols_netrom.md §7: index = id = 0x0C, opcode PID)
NR_PROTO_IP = 0x0C
NR4_OP_PID = 0x00
NR_IP_HEADER = bytes([NR_PROTO_IP, NR_PROTO_IP, 0, 0, NR4_OP_PID])

# TOS bits (RFC 791)
LOW_DELAY = 0x10
THROUGHPUT = 0x08
RELIABILITY = 0x04

# ICMP types / codes
ICMP_ECHO_REPLY = 0
ICMP_DEST_UNREACH = 3
ICMP_QUENCH = 4
ICMP_REDIRECT = 5
ICMP_ECHO = 8
ICMP_TIME_EXCEED = 11
ICMP_PARAM_PROB = 12
ICMP_TIMESTAMP = 13
ICMP_TIME_REPLY = 14
ICMP_INFO_RQST = 15
ICMP_INFO_REPLY = 16
ICMP_NET_UNREACH = 0
ICMP_HOST_UNREACH = 1
ICMP_PROT_UNREACH = 2
ICMP_PORT_UNREACH = 3
ICMP_FRAG_NEEDED = 4
ICMP_ROUTE_FAIL = 5
ICMP_ADMIN_PROHIB = 13      # RFC 1812 5.2.7.1: communication administratively prohibited
# RFC 1122 3.2.2: an ICMP message is only answered with an error if it is one of these
ICMP_SAFE_TYPES = frozenset((ICMP_ECHO_REPLY, ICMP_ECHO, ICMP_TIMESTAMP, ICMP_TIME_REPLY,
                             ICMP_INFO_RQST, ICMP_INFO_REPLY))

# ARP (RFC 826, RFC 903)
ARP_NETROM = 0              # hardware type used for NET/ROM ARP table entries (never on the air)
ARP_AX25 = 3
ARP_REQUEST = 1
ARP_REPLY = 2
REVARP_REQUEST = 3
REVARP_REPLY = 4
PID_IP = 0xCC
PID_ARP = 0xCD
AX25_HWALEN = 7
QST_HWADDR = bytes(AX25_HWALEN)     # unknown target hardware address in a request (zeros)
QST_CALL = 'QST'                    # ARP requests are sent as UI to QST (arp_request -> arp_send(QST))

# IP options (RFC 791)
IP_EOL = 0
IP_NOOP = 1
IP_LSROUTE = 3
IP_RROUTE = 7
IP_SSROUTE = 9
OPT_NUMBER = 0x1F
OPT_COPY = 0x80                # option copied into every fragment (RFC 791)


class IpError(ValueError):
    """Malformed datagram; .reason is a short counter name (ipInHdrErrors …)."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# ---- addresses ----------------------------------------------------------------
def ip2int(text: str) -> int:
    parts = str(text).strip().split('.')
    if len(parts) != 4:
        raise ValueError(f'invalid IP address: {text}')
    value = 0
    for part in parts:
        if not part.isdigit() or int(part) > 255:
            raise ValueError(f'invalid IP address: {text}')
        value = (value << 8) | int(part)
    return value


def int2ip(value: int) -> str:
    value = int(value) & 0xFFFFFFFF
    return f'{value >> 24}.{(value >> 16) & 0xFF}.{(value >> 8) & 0xFF}.{value & 0xFF}'


def netmask(bits: int) -> int:
    bits = max(0, min(32, int(bits)))
    return (0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF if bits else 0


def parse_cidr(text: str, default_bits: int = 32) -> tuple[int, int]:
    """'a.b.c.d[/n]' -> (address, bits). Raises ValueError."""
    address, _, bits = str(text).strip().partition('/')
    bits = int(bits) if bits.strip() else default_bits
    if not 0 <= bits <= 32:
        raise ValueError(f'invalid bits: {text}')
    return ip2int(address), bits


# ---- checksum -------------------------------------------------------------------
def checksum(data: bytes) -> int:
    """Internet checksum (one's complement of the one's complement sum)."""
    data = bytes(data)
    if len(data) & 1:
        data += b'\x00'
    total = 0
    for index in range(0, len(data), 2):
        total += (data[index] << 8) | data[index + 1]
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return (~total) & 0xFFFF


# ---- IP header ---------------------------------------------------------------------
@dataclass
class IpHeader:
    tos: int = 0
    length: int = IPLEN
    ident: int = 0
    df: bool = False
    mf: bool = False
    offset: int = 0             # fragment offset in bytes
    ttl: int = DEFAULT_TTL
    protocol: int = 0
    src: int = 0
    dst: int = 0
    options: bytes = b''

    @property
    def ihl(self) -> int:
        return IPLEN + len(self.options)

    @property
    def is_fragment(self) -> bool:
        return self.mf or self.offset != 0


def parse_ip(datagram: bytes) -> tuple[IpHeader, bytes]:
    """Check and decode a datagram (ip_route() header checks). Returns (header, payload)."""
    data = bytes(datagram)
    if len(data) < IPLEN:
        raise IpError('ipInHdrErrors')
    version, ihl = data[0] >> 4, (data[0] & 0x0F) << 2
    if version != IPVERSION or ihl < IPLEN or len(data) < ihl:
        raise IpError('ipInHdrErrors')
    if checksum(data[:ihl]) != 0:
        raise IpError('ipInHdrErrors')
    length = (data[2] << 8) | data[3]
    if length < ihl or length > len(data):
        raise IpError('ipInHdrErrors')
    flags_offset = (data[6] << 8) | data[7]
    header = IpHeader(
        tos=data[1], length=length, ident=(data[4] << 8) | data[5],
        df=bool(flags_offset & 0x4000), mf=bool(flags_offset & 0x2000),
        offset=(flags_offset & 0x1FFF) << 3, ttl=data[8], protocol=data[9],
        src=int.from_bytes(data[12:16], 'big'), dst=int.from_bytes(data[16:20], 'big'),
        options=data[IPLEN:ihl])
    return header, data[ihl:length]


def build_ip(header: IpHeader, payload: bytes) -> bytes:
    """htonip(): header in network order with a fresh checksum, payload appended."""
    options = bytes(header.options)
    if len(options) & 3:
        options += bytes(4 - (len(options) & 3))
    ihl = IPLEN + len(options)
    length = ihl + len(payload)
    flags_offset = ((header.offset >> 3) & 0x1FFF) | (0x4000 if header.df else 0) | (0x2000 if header.mf else 0)
    head = bytearray([(IPVERSION << 4) | (ihl >> 2), header.tos & 0xFF, length >> 8, length & 0xFF,
                      (header.ident >> 8) & 0xFF, header.ident & 0xFF, flags_offset >> 8, flags_offset & 0xFF,
                      header.ttl & 0xFF, header.protocol & 0xFF, 0, 0])
    head += (header.src & 0xFFFFFFFF).to_bytes(4, 'big') + (header.dst & 0xFFFFFFFF).to_bytes(4, 'big')
    head += options
    csum = checksum(head)
    head[10], head[11] = csum >> 8, csum & 0xFF
    return bytes(head) + bytes(payload)


def fragment(header: IpHeader, payload: bytes, mtu: int) -> list[bytes]:
    """IP fragmentation (RFC 791; TNN manual (ARP) for NET/ROM): fragment size (mtu - ihl) & 0xFFF8. The first
    fragment keeps all options, later ones only those with the copy bit (RFC 791 3.1). The caller checks DF."""
    payload = bytes(payload)
    ihl = header.ihl
    if ihl + len(payload) <= mtu:
        return [build_ip(header, payload)]
    step = (mtu - ihl) & 0xFFF8
    if step <= 0:
        raise IpError('ipFragFails')
    later_options = copied_options(header.options)
    result = []
    offset, last_mf, index = header.offset, header.mf, 0
    while index < len(payload):
        rest = len(payload) - index
        if rest + ihl <= mtu:
            size, mf = rest, last_mf
        else:
            size, mf = step, True
        part = IpHeader(tos=header.tos, ident=header.ident, df=header.df, mf=mf, offset=offset,
                        ttl=header.ttl, protocol=header.protocol, src=header.src, dst=header.dst,
                        options=header.options if index == 0 else later_options)
        result.append(build_ip(part, payload[index:index + size]))
        offset += size
        index += size
    return result


def copied_options(options: bytes) -> bytes:
    """the options with the copy bit (0x80), padded to 32 bits; for fragments after the first (RFC 791 3.1)"""
    opts, out, index = bytes(options), bytearray(), 0
    while index < len(opts):
        kind = opts[index]
        if kind & OPT_NUMBER == IP_EOL:
            break
        if kind & OPT_NUMBER == IP_NOOP:
            index += 1
            continue
        if index + 1 >= len(opts) or opts[index + 1] < 2:
            break
        size = opts[index + 1]
        if kind & OPT_COPY:
            out += opts[index:index + size]
        index += size
    out += bytes(-len(out) % 4)
    return bytes(out)


def process_options(header: IpHeader, my_ip: int) -> tuple[bool, str]:
    """ip_route() option handling (LSRR/SSRR/RR) on a copy of header.options.
    Returns (strict_route, error) with error '' or 'param_prob'. Modifies header in place."""
    opts = bytearray(header.options)
    strict = False
    index = 0
    while index < len(opts):
        number = opts[index] & OPT_NUMBER
        if number == IP_EOL:
            break
        if number == IP_NOOP:
            index += 1
            continue
        if index + 1 >= len(opts):
            break
        opt_len = opts[index + 1]
        if opt_len < 2 or index + opt_len > len(opts):
            break
        if number in (IP_SSROUTE, IP_LSROUTE):
            if number == IP_SSROUTE:
                strict = True
            pointer = opts[index + 2] if index + 2 < len(opts) else opt_len
            if header.dst == my_ip and pointer < opt_len:
                pos = index + pointer - 1
                if pos + 4 <= len(opts):
                    next_hop = int.from_bytes(opts[pos:pos + 4], 'big')
                    opts[pos:pos + 4] = (my_ip & 0xFFFFFFFF).to_bytes(4, 'big')
                    header.dst = next_hop
                    opts[index + 2] = pointer + 4
        elif number == IP_RROUTE:
            pointer = opts[index + 2] if index + 2 < len(opts) else opt_len
            if pointer >= opt_len:
                return strict, 'param_prob'
            pos = index + pointer - 1
            if pos + 4 <= len(opts):
                opts[pos:pos + 4] = (my_ip & 0xFFFFFFFF).to_bytes(4, 'big')
                opts[index + 2] = pointer + 4
        index += opt_len
    header.options = bytes(opts)
    return strict, ''


# ---- ICMP --------------------------------------------------------------------------
def build_icmp(icmp_type: int, code: int, rest: bytes, data: bytes = b'') -> bytes:
    rest = (bytes(rest) + bytes(4))[:4]
    body = bytearray([icmp_type & 0xFF, code & 0xFF, 0, 0]) + rest + bytes(data)
    csum = checksum(body)
    body[2], body[3] = csum >> 8, csum & 0xFF
    return bytes(body)


def parse_icmp(payload: bytes) -> dict:
    payload = bytes(payload)
    if len(payload) < ICMPLEN or checksum(payload) != 0:
        raise IpError('icmpInErrors')
    return dict(type=payload[0], code=payload[1], rest=payload[4:8],
                ident=(payload[4] << 8) | payload[5], seq=(payload[6] << 8) | payload[7], data=payload[8:])


def build_echo(icmp_type: int, ident: int, seq: int, data: bytes) -> bytes:
    rest = bytes([(ident >> 8) & 0xFF, ident & 0xFF, (seq >> 8) & 0xFF, seq & 0xFF])
    return build_icmp(icmp_type, 0, rest, data)


def icmp_error_body(header: IpHeader, payload: bytes, icmp_type: int, code: int, rest: bytes = b'') -> bytes | None:
    """icmp_output(): None if no error may be sent about this datagram (an ICMP error itself),
    else the ICMP message: offending header + up to 8 payload bytes."""
    if header.protocol == ICMP_PTCL and payload and payload[0] not in ICMP_SAFE_TYPES:
        return None
    offending = build_ip(IpHeader(tos=header.tos, ident=header.ident, df=header.df, mf=header.mf,
                                  offset=header.offset, ttl=header.ttl, protocol=header.protocol,
                                  src=header.src, dst=header.dst, options=header.options), b'')
    # the original total length, not the empty rebuild
    offending = bytearray(offending)
    offending[2], offending[3] = (header.length >> 8) & 0xFF, header.length & 0xFF
    csum_hdr = bytearray(offending)
    csum_hdr[10] = csum_hdr[11] = 0
    csum = checksum(csum_hdr)
    offending[10], offending[11] = csum >> 8, csum & 0xFF
    return build_icmp(icmp_type, code, rest, bytes(offending) + bytes(payload[:8]))


# ---- ARP (AX.25, hardware type 3) ------------------------------------------------------
@dataclass
class ArpPacket:
    opcode: int
    sender_call: str
    sender_ip: int
    target_call: str
    target_ip: int
    target_hw: bytes = b''       # raw target hardware address (zeros in a request)


def parse_arp(data: bytes) -> ArpPacket:
    """arp_service() checks: hardware AX.25, protocol IP, address lengths."""
    data = bytes(data)
    if len(data) < 8:
        raise IpError('arp_badlen')
    hardware, protocol = (data[0] << 8) | data[1], (data[2] << 8) | data[3]
    hwalen, pralen = data[4], data[5]
    if hardware != ARP_AX25 or protocol != PID_IP:
        raise IpError('arp_badtype')
    if hwalen != AX25_HWALEN or pralen != 4 or len(data) < 8 + 2 * (hwalen + pralen):
        raise IpError('arp_badlen')
    opcode = (data[6] << 8) | data[7]
    pos = 8
    sha = data[pos:pos + 7]
    spa = int.from_bytes(data[pos + 7:pos + 11], 'big')
    tha = data[pos + 11:pos + 18]
    tpa = int.from_bytes(data[pos + 18:pos + 22], 'big')
    sender, _ = decode_ax25call(sha)
    target, _ = decode_ax25call(tha) if any(tha) else ('', 0)
    return ArpPacket(opcode, sender, spa, target if target != 'INVALID' else '', tpa, bytes(tha))


def build_arp(opcode: int, sender_call: str, sender_ip: int, target_call: str, target_ip: int) -> bytes:
    """arp_send(); a reply's target address gets the end bit set (arp_service)."""
    tha = encode_ax25call(target_call, eoa=opcode in (ARP_REPLY, REVARP_REPLY)) if target_call else QST_HWADDR
    return (bytes([0, ARP_AX25, 0, PID_IP, AX25_HWALEN, 4, (opcode >> 8) & 0xFF, opcode & 0xFF])
            + encode_ax25call(sender_call) + (sender_ip & 0xFFFFFFFF).to_bytes(4, 'big')
            + tha + (target_ip & 0xFFFFFFFF).to_bytes(4, 'big'))


def describe_arp(data: bytes) -> str:
    try:
        arp = parse_arp(data)
    except IpError as ex:
        return f'ARP invalid ({ex.reason})'
    kind = {ARP_REQUEST: 'request', ARP_REPLY: 'reply'}.get(arp.opcode, f'op={arp.opcode}')
    return (f'ARP {kind} {arp.sender_call} ({int2ip(arp.sender_ip)}) -> '
            f'{arp.target_call or "?"} ({int2ip(arp.target_ip)})')


def describe(datagram: bytes) -> str:
    """One line for monitor / debug log."""
    try:
        header, payload = parse_ip(datagram)
    except IpError as ex:
        return f'IP invalid ({ex.reason}) len={len(datagram)}'
    proto = {ICMP_PTCL: 'ICMP', TCP_PTCL: 'TCP', UDP_PTCL: 'UDP'}.get(header.protocol, f'proto={header.protocol}')
    text = f'IP {int2ip(header.src)} > {int2ip(header.dst)} {proto} len={header.length} ttl={header.ttl}'
    if header.is_fragment:
        text += f' frag off={header.offset}{" MF" if header.mf else ""}'
    if header.protocol == ICMP_PTCL and not header.offset and len(payload) >= 2:
        text += f' type={payload[0]} code={payload[1]}'
    return text
