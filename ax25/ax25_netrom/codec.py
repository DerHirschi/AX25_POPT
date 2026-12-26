# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
NET/ROM / INP codec (stateless).

Encodes and decodes the NET/ROM network (L3) and transport (L4) headers,
NODES broadcasts, TNN "BROAD" frames, L3RTT frames and INP RIF frames.

References:
  - doc-other/specs/NetRomProtocol.pdf   (frame layouts, opcodes, NODES)
  - doc-other/specs/internodeprotocolnp.pdf (RIF/RIP, L3RTT)
  - foreign_protocols_netrom.md (wire format as TheNetNode-CB speaks it, from own captures)

This module holds no state. Fragment reassembly belongs to the L4 circuit
(see ax25/ax25_netrom/l4.py), never to the decoder.
"""
from __future__ import annotations
import logging
import string

# the PoPT logger by name: no cfg.logger_config import, the module stays pure (S2 IMPORT_PURE, R58)
logger = logging.getLogger('PoPT')

NETROM_PID = 0xCF
FLEXNET_PID = 0xCE
NODES_SIGNATURE = 0xFF
MAX_INFO_LEN = 236          # 256 - 15 (L3) - 5 (L4)
MAX_FRAME_LEN = 256
MAX_NODES_PER_FRAME = 11
NODES_ENTRY_LEN = 21
L3RTT_CALL = 'L3RTT'
NODES_CALL = 'NODES'

OP_RIF = 0x00               # not a real L4 opcode; RIF starts with 0xFF
OP_CONNECT_REQUEST = 0x01
OP_CONNECT_ACK = 0x02
OP_DISCONNECT_REQUEST = 0x03
OP_DISCONNECT_ACK = 0x04
OP_INFO = 0x05
OP_INFO_ACK = 0x06
OP_PID_CHANGE = 0x07        # TNN extension (NEW_L4)
OP_MASK = 0x0F

FLAG_CHOKE = 0x80
FLAG_NAK = 0x40
FLAG_MORE = 0x20

INP_EOP = 0x00
INP_OPT_ALIAS = 0x00
INP_OPT_IP = 0x01

OPCODE_NAMES = {
    OP_RIF: 'INP Route Record',
    OP_CONNECT_REQUEST: 'conn rqst',
    OP_CONNECT_ACK: 'conn ack',
    OP_DISCONNECT_REQUEST: 'disc rqst',
    OP_DISCONNECT_ACK: 'disc ack',
    OP_INFO: 'info',
    OP_INFO_ACK: 'info ack',
    OP_PID_CHANGE: 'pid chg',
}

_CALL_CHARS = set(string.ascii_uppercase + string.digits + ' ')


class NetRomDecodingERROR(Exception):
    """Raised for frames that are not valid NET/ROM. Does not log by itself."""

    def __init__(self, ax25_frame_conf: dict = None, e_text=''):
        conf = ax25_frame_conf or {}
        self.payload = bytes(conf.get('payload', b'') or b'')
        self.from_call = conf.get('from_call_str', '')
        super().__init__(e_text)

    def log(self):
        logger.debug(f'NetRomDecodingERROR: {self} fm={self.from_call} '
                     f'len={len(self.payload)} hex={self.payload[:64].hex()}')


# ======================== Calls / Alias ======================================
def norm_call(value) -> str:
    """Normalise a call: upper case, strip, drop '-0'."""
    call = str(value or '').strip().upper()
    if call.endswith('-0'):
        call = call[:-2]
    return call


def split_call(call: str) -> tuple[str, int]:
    base, _, ssid = norm_call(call).partition('-')
    try:
        return base, int(ssid or 0) & 0x0F
    except ValueError:
        return base, 0


def decode_ax25call(inp: bytes):
    """Decode a 7 byte shifted AX.25 address. Returns (call, raw_ssid_byte)."""
    if len(inp) != 7:
        return 'INVALID', 0
    call = ''
    for char_byte in inp[:6]:
        if char_byte & 0x01:
            return 'INVALID', int(inp[6])
        char = chr(int(char_byte) >> 1)
        if char not in _CALL_CHARS:
            return 'INVALID', int(inp[6])
        call += char
    call = call.strip()
    if not 1 <= len(call) <= 6 or ' ' in call:
        return 'INVALID', int(inp[6])
    ssid = (int(inp[6]) >> 1) & 0x0F
    return (f'{call}-{ssid}' if ssid else call), int(inp[6])


def encode_ax25call(call: str, eoa: bool = False) -> bytes:
    """Encode a call in shifted AX.25 format (SSID byte 0x60 | ssid<<1 [| EOA])."""
    base, ssid = split_call(call)
    base = base[:6].ljust(6)
    data = bytearray((ord(char) << 1) & 0xFE for char in base)
    status = 0x60 | (ssid << 1)
    if eoa:
        status |= 0x01
    data.append(status)
    return bytes(data)


def is_valid_call(call: str) -> bool:
    base, _ = split_call(call)
    return bool(base) and len(base) <= 6 and all(c in _CALL_CHARS for c in base) and ' ' not in base


def decode_alias(raw: bytes) -> str:
    return ''.join(chr(item) if 32 <= item < 127 else ' ' for item in raw[:6]).strip()


def encode_alias(alias: str) -> bytes:
    value = ''.join(char for char in str(alias or '') if 32 <= ord(char) < 127)
    return value[:6].ljust(6).encode('ASCII')


# ======================== Opcode =============================================
def decode_opcode(opcode_byte: int) -> dict:
    opcode = int(opcode_byte) & 0xFF
    return {
        'Choke': (opcode >> 7) & 1,
        'NAK': (opcode >> 6) & 1,
        'More_Follows': (opcode >> 5) & 1,
        'More-Follows': (opcode >> 5) & 1,
        'Reserved': (opcode >> 4) & 1,
        'Opcode-Value': opcode & OP_MASK,
        'Opcode-Str': OPCODE_NAMES.get(opcode & OP_MASK, f'unknown({hex(opcode & OP_MASK)})'),
    }


def encode_opcode(opcode: int, choke=False, nak=False, more=False) -> int:
    value = int(opcode) & OP_MASK
    if choke:
        value |= FLAG_CHOKE
    if nak:
        value |= FLAG_NAK
    if more:
        value |= FLAG_MORE
    return value


# ======================== L3 header ==========================================
def build_l3(origin: str, destination: str, ttl: int, transport: bytes) -> bytes:
    """Prefix a 5+n byte transport part with the 15 byte network header."""
    return (encode_ax25call(origin)
            + encode_ax25call(destination, eoa=True)
            + bytes([max(0, min(255, int(ttl)))])
            + bytes(transport))


def parse_l3(payload: bytes) -> dict | None:
    """Parse the 15 byte network header. Returns None if invalid."""
    payload = bytes(payload or b'')
    if len(payload) < 15 or payload[0] == NODES_SIGNATURE:
        return None
    origin, _ = decode_ax25call(payload[0:7])
    dest, _ = decode_ax25call(payload[7:14])
    if origin == 'INVALID' or dest == 'INVALID':
        return None
    return dict(origin=origin, destination=dest, ttl=payload[14], transport=payload[15:])


def set_ttl(payload: bytes, ttl: int) -> bytes:
    data = bytearray(payload)
    data[14] = max(0, min(255, int(ttl)))
    return bytes(data)


# ======================== L4 frames ==========================================
def l4_header(idx: int, cid: int, b2: int, b3: int, opcode: int) -> bytes:
    return bytes([int(idx) & 0xFF, int(cid) & 0xFF, int(b2) & 0xFF, int(b3) & 0xFF, int(opcode) & 0xFF])


def encode_connect_request(origin: str, destination: str, ttl: int, my_cir_idx: int, my_cir_id: int,
                           window: int, user_call: str, origin_node: str = '', uplink: str = '',
                           via: list | None = None) -> bytes:
    """CONREQ incl. TNN extension: uplink node + via list, NUL terminated (foreign_protocols_netrom.md §2)."""
    data = bytearray(l4_header(my_cir_idx, my_cir_id, 0, 0, OP_CONNECT_REQUEST))
    data.append(max(1, min(127, int(window))))
    data += encode_ax25call(user_call)
    data += encode_ax25call(origin_node or origin)
    if uplink:
        data += encode_ax25call(uplink)
        for call in (via or []):
            data += encode_ax25call(call)
        data.append(0x00)
    return build_l3(origin, destination, ttl, data)


def encode_connect_ack(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                       my_cir_idx: int, my_cir_id: int, window: int, refused=False) -> bytes:
    opcode = encode_opcode(OP_CONNECT_ACK, choke=bool(refused))
    data = l4_header(your_cir_idx, your_cir_id, my_cir_idx, my_cir_id, opcode) + bytes([int(window) & 0xFF])
    return build_l3(origin, destination, ttl, data)


def encode_disconnect(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                      acknowledge=False) -> bytes:
    opcode = OP_DISCONNECT_ACK if acknowledge else OP_DISCONNECT_REQUEST
    return build_l3(origin, destination, ttl, l4_header(your_cir_idx, your_cir_id, 0, 0, opcode))


def encode_info(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                tx_seq: int, rx_seq: int, information: bytes, choke=False, nak=False, more=False) -> bytes:
    opcode = encode_opcode(OP_INFO, choke=choke, nak=nak, more=more)
    data = l4_header(your_cir_idx, your_cir_id, tx_seq, rx_seq, opcode) + bytes(information or b'')
    return build_l3(origin, destination, ttl, data)


def encode_info_ack(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                    rx_seq: int, choke=False, nak=False) -> bytes:
    opcode = encode_opcode(OP_INFO_ACK, choke=choke, nak=nak)
    return build_l3(origin, destination, ttl, l4_header(your_cir_idx, your_cir_id, 0, rx_seq, opcode))


def encode_pid_change(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                      pid: int) -> bytes:
    return build_l3(origin, destination, ttl, l4_header(your_cir_idx, your_cir_id, 0, pid, OP_PID_CHANGE))


def split_info(data: bytes, max_len: int = MAX_INFO_LEN) -> list[tuple[bytes, bool]]:
    """Split user data into (chunk, more_follows) tuples."""
    data = bytes(data or b'')
    if not data:
        return []
    chunks = [data[i:i + max_len] for i in range(0, len(data), max_len)]
    return [(chunk, index < len(chunks) - 1) for index, chunk in enumerate(chunks)]


def build_info_fragments(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                         tx_seq: int, rx_seq: int, data: bytes) -> list[bytes]:
    """Compatibility helper: encode all fragments with consecutive tx_seq."""
    return [
        encode_info(origin, destination, ttl, your_cir_idx, your_cir_id,
                    (int(tx_seq) + index) & 0xFF, rx_seq, chunk, more=more)
        for index, (chunk, more) in enumerate(split_info(data))
    ]


# ======================== L3RTT (TNN N+) ======================================
def encode_l3rtt(origin: str, tic10: int, srtt: int, rtt: int, ident: int, alias: str,
                 version: str = 'POPT', inp: bool = True, maxtime: int = 0, mtu: int = MAX_FRAME_LEN) -> bytes:
    """L3RTT measure frame like TNN send_l3srtt_frame(). TTL fixed 2, padded to MTU."""
    text = f'L3RTT: {int(tic10):10d} {int(srtt):10d} {int(rtt):10d} {int(ident):10d} '
    text += f'{str(alias or "").ljust(6)[:6]} LEVEL3_V2.1 {version}'
    if inp:
        if maxtime:
            text += f' $M{int(maxtime)}'
        text += ' $N\r'
    frame = build_l3(origin, L3RTT_CALL, 2, l4_header(0, 0, 0, 0, OP_INFO) + text.encode('ASCII', 'replace'))
    if len(frame) < mtu:
        frame += b' ' * (mtu - len(frame))
    return frame[:MAX_FRAME_LEN]


def parse_l3rtt_text(info: bytes) -> dict:
    """Parse the text of an L3RTT frame (after 'L3RTT:'), like TNN rx_l3rtt_frame()."""
    text = bytes(info or b'')
    if text.startswith(b'L3RTT:'):
        text = text[6:]
    text = text[:110].decode('ASCII', 'ignore')
    parts = text.split()
    result = dict(tic10=0, srtt=0, rtt=0, ident=0, alias='', version='', soft='',
                  inp='$N' in text, maxtime=0, flags=[])
    try:
        result['tic10'] = int(parts[0])
        result['srtt'] = int(parts[1])
        result['rtt'] = int(parts[2])
        result['ident'] = int(parts[3])
        result['alias'] = parts[4][:6] if len(parts) > 4 and not parts[4].startswith('LEVEL') else ''
        rest = parts[5:] if result['alias'] else parts[4:]
        if rest:
            result['version'] = rest[0]
        if len(rest) > 1 and not rest[1].startswith('$'):
            result['soft'] = rest[1]
    except (ValueError, IndexError):
        pass
    for item in parts:
        if item.startswith('$') and len(item) > 1:
            result['flags'].append(item[1:])
            if item.startswith('$M'):
                try:
                    result['maxtime'] = int(item[2:])
                except ValueError:
                    pass
    return result


# ======================== NODES (UI) / TNN BROAD =============================
def decode_nodes_entries(data: bytes) -> list[dict]:
    """Decode 21 byte NODES entries (dest, alias, best neighbour, quality)."""
    entries = []
    data = bytes(data or b'')
    for index in range(0, len(data) - NODES_ENTRY_LEN + 1, NODES_ENTRY_LEN):
        raw = data[index:index + NODES_ENTRY_LEN]
        dest, _ = decode_ax25call(raw[0:7])
        neighbour, _ = decode_ax25call(raw[13:20])
        if dest == 'INVALID' or neighbour == 'INVALID':
            break           # TNN stops at the first invalid entry, too
        entries.append(dict(dest_call=dest, dest_id=decode_alias(raw[7:13]),
                            best_neighbor_call=neighbour, qual=int(raw[20])))
    return entries


def encode_nodes_entry(dest_call: str, dest_alias: str, best_neighbor: str, quality: int) -> bytes:
    return (encode_ax25call(dest_call) + encode_alias(dest_alias)
            + encode_ax25call(best_neighbor) + bytes([max(0, min(255, int(quality)))]))


def decode_nodes_broadcast(payload_raw: bytes, from_call: str = '') -> dict:
    payload = bytes(payload_raw or b'')
    if len(payload) < 7:
        raise NetRomDecodingERROR({'payload': payload, 'from_call_str': from_call}, 'NODES payload < 7')
    if payload[0] != NODES_SIGNATURE:
        raise NetRomDecodingERROR({'payload': payload, 'from_call_str': from_call},
                                  f'NODES signature {hex(payload[0])} != 0xff')
    entries = decode_nodes_entries(payload[7:])
    return dict(
        node_call=norm_call(from_call),
        node_id=decode_alias(payload[1:7]),
        node_nb_list={item['dest_call']: item for item in entries},
        node_entries=entries,
        signature=NODES_SIGNATURE,
        entry_count=len(entries),
    )


def NetRom_decode_UI(ax25_frame_conf: dict) -> dict:
    return decode_nodes_broadcast(ax25_frame_conf.get('payload', b''), ax25_frame_conf.get('from_call_str', ''))


def encode_nodes_header(alias: str) -> bytes:
    return bytes([NODES_SIGNATURE]) + encode_alias(alias)


def encode_nodes_broadcast(alias: str, entries: list[dict], signature: int = NODES_SIGNATURE) -> bytes:
    data = bytearray([int(signature) & 0xFF]) + encode_alias(alias)
    for entry in list(entries or [])[:MAX_NODES_PER_FRAME]:
        data += encode_nodes_entry(entry.get('dest_call', ''), entry.get('dest_alias', ''),
                                   entry.get('best_neighbor_call', ''), entry.get('quality', 0))
    return bytes(data)


def encode_broad_header(origin: str) -> bytes:
    """TNN 'BROAD' frame header (foreign_protocols_netrom.md §3)."""
    return build_l3(origin, L3RTT_CALL, 2, l4_header(0, 0, 0, 0, OP_INFO)) + b'BROAD'


# ======================== INP RIF / RIP ======================================
def decode_RIP(rip_payload: bytes, start_index: int = 0) -> dict:
    """Decode one RIP. Returns dict(rif_data=..., bytes_consumed=n) or {}."""
    payload = bytes(rip_payload or b'')
    if len(payload) < 10:
        return {}
    call, _ = decode_ax25call(payload[:7])
    rip = dict(call=call, raw_call=payload[:7], hop_count=int(payload[7]),
               transport_time=int.from_bytes(payload[8:10], 'big'), options=b'')
    index = 10
    unknown = bytearray()
    while index < len(payload):
        length = int(payload[index])
        if length == INP_EOP:
            index += 1
            break
        if length < 2 or index + length > len(payload):
            rip['error'] = 'option length'
            index = len(payload)
            break
        option_type = int(payload[index + 1])
        data = payload[index + 2:index + length]
        if option_type == INP_OPT_ALIAS:
            rip['alias'] = ''.join(chr(c) for c in data if 32 <= c < 127)[:6]     # no control chars, no DEL
        elif option_type == INP_OPT_IP and len(data) == 5:
            rip['ip'] = '.'.join(str(item) for item in data[:4]) + f'/{data[4]}'
        else:
            unknown += payload[index:index + length]
            rip[f'unknown_0x{option_type:02x}'] = dict(length=length - 2, data=data.hex())
        index += length
    rip['options'] = bytes(unknown)
    return dict(rif_data=rip, bytes_consumed=index)


def decode_RIF(payload_raw: bytes) -> list:
    """Decode an INP RIF (0xFF + RIPs). Mirrors TNN rx_inp_broadcast()."""
    payload = bytes(payload_raw or b'')
    if not payload or payload[0] != NODES_SIGNATURE:
        return []
    result = []
    index = 1
    while len(payload) - index > 10:
        decoded = decode_RIP(payload[index:])
        consumed = int(decoded.get('bytes_consumed', 0) or 0)
        if consumed <= 0:
            break
        result.append(decoded)
        index += consumed
    return result


def encode_RIP(call: str, hop_count: int, transport_time: int, alias: str = '', ip: str = '',
               options: bytes = b'') -> bytes:
    data = bytearray(encode_ax25call(call))
    data.append(max(0, min(255, int(hop_count))))
    data += max(0, min(65535, int(transport_time))).to_bytes(2, 'big')
    alias = str(alias or '').rstrip()[:6]
    if alias:
        data += bytes([len(alias) + 2, INP_OPT_ALIAS]) + alias.encode('ASCII', 'replace')
    if ip:
        address, _, bits = str(ip).partition('/')
        try:
            octets = bytes(int(item) & 0xFF for item in address.split('.'))
            if len(octets) == 4:
                data += bytes([7, INP_OPT_IP]) + octets + bytes([int(bits or 32) & 0xFF])
        except ValueError:
            pass
    data += bytes(options or b'')
    data.append(INP_EOP)
    return bytes(data)


def encode_RIF(rips: list[dict], signature: int = NODES_SIGNATURE) -> bytes:
    data = bytearray([int(signature) & 0xFF])
    for rip in list(rips or []):
        data += encode_RIP(rip.get('call', ''), rip.get('hop_count', 0), rip.get('transport_time', 0),
                           rip.get('alias', ''), rip.get('ip', ''), rip.get('options', b''))
    return bytes(data)


def is_rif(payload: bytes) -> bool:
    payload = bytes(payload or b'')
    return len(payload) > 10 and payload[0] == NODES_SIGNATURE


# ======================== Full decoder (monitor / diagnostics) ===============
def decode_l3(payload_raw: bytes, from_call: str = '', defragment: bool = False) -> dict:
    """Decode a PID 0xCF I-frame payload into a dict (monitor format)."""
    payload = bytes(payload_raw or b'')
    if not payload:
        return {}
    if payload[0] == NODES_SIGNATURE:
        return dict(is_rif=True, rif_data=decode_RIF(payload), call_from=norm_call(from_call))
    if len(payload) < 20:
        raise NetRomDecodingERROR({'payload': payload, 'from_call_str': from_call}, 'NET/ROM frame < 20 bytes')
    head = parse_l3(payload)
    if head is None:
        raise NetRomDecodingERROR({'payload': payload, 'from_call_str': from_call}, 'Invalid NET/ROM address')
    opcode_byte = payload[19]
    dec_opt = decode_opcode(opcode_byte)
    opcode_value = dec_opt['Opcode-Value']
    decoded = dict(
        call_from=head['origin'], call_to=head['destination'], time_to_live=payload[14],
        cir_index=payload[15], cir_ID=payload[16], tx_seq=payload[17], rx_seq=payload[18],
        op_code=opcode_byte, dec_opt=dec_opt, information=b'', window_size=0, user_callsign='',
        timeout=0, your_cir_index=payload[15], your_cir_ID=payload[16], my_cir_index=0, my_cir_ID=0,
        choke=dec_opt['Choke'], inp_capable=False, flags=[], is_rif=False,
        is_l3local=False, uplink_node='', via_list=[], pid=0, is_fragmented=bool(dec_opt['More_Follows']),
        inp_route=[], inp_marker=b'', raw_data='', is_broad=False,
    )
    data = payload[20:]
    if head['destination'] == L3RTT_CALL and opcode_value == OP_INFO:
        decoded['information'] = data.rstrip(b' ')
        if data.startswith(b'BROAD'):
            decoded['is_broad'] = True
            decoded['node_nb_list'] = {e['dest_call']: e for e in decode_nodes_entries(data[5:])}
        else:
            parsed = parse_l3rtt_text(data)
            decoded['inp_capable'] = parsed['inp']
            decoded['flags'] = parsed['flags']
        return decoded
    if opcode_value == OP_CONNECT_REQUEST:
        if len(payload) < 35:
            raise NetRomDecodingERROR({'payload': payload}, 'CONREQ too short')
        decoded['window_size'] = payload[20] & 0x7F
        user_call, _ = decode_ax25call(payload[21:28])
        origin_node, _ = decode_ax25call(payload[28:35])
        decoded['user_call'] = user_call
        decoded['origin_node'] = origin_node
        decoded['user_callsign'] = f'{user_call}@{origin_node}'
        offset = 35
        if len(payload) >= offset + 7:
            uplink, _ = decode_ax25call(payload[offset:offset + 7])
            if uplink != 'INVALID':
                decoded['uplink_node'] = uplink
                offset += 7
                while offset + 7 <= len(payload):
                    via, _ = decode_ax25call(payload[offset:offset + 7])
                    if via == 'INVALID':
                        break
                    decoded['via_list'].append(via)
                    offset += 7
    elif opcode_value == OP_CONNECT_ACK:
        decoded['my_cir_index'] = payload[17]
        decoded['my_cir_ID'] = payload[18]
        decoded['window_size'] = payload[20] if len(payload) > 20 else 0
    elif opcode_value == OP_INFO:
        decoded['information'] = data
    elif opcode_value == OP_PID_CHANGE:
        decoded['pid'] = payload[18]
    elif opcode_value == 0 and payload[15] == 0x0C and payload[16] == 0x0C:
        # IP over NET/ROM (TNN L3TCPUDP: 0x0C 0x0C 0 0 0 + IP datagram)
        from core.routing.ip.ip_codec import describe
        decoded['information'] = data
        decoded['ip_info'] = describe(data)
    elif opcode_value not in (OP_DISCONNECT_REQUEST, OP_DISCONNECT_ACK, OP_INFO_ACK):
        decoded['information'] = data
        decoded['raw_data'] = data.hex()
    decoded['last_rx_seq'] = decoded['rx_seq']
    return decoded


def decode_INP_DHLC(ax25_payload: bytes, from_call: str = '') -> dict:
    return decode_l3(ax25_payload, from_call)


def NetRom_decode_I(ax25_payload: bytes, defragment: bool = False) -> dict:
    try:
        return decode_l3(ax25_payload)
    except NetRomDecodingERROR:
        return {}


# ---------------------------------------------------------------------------
# NRR - NET/ROM Record Route (foreign_protocols_netrom.md §5, TNN manual (N)ODES <call>)
#   L3 header + L4 header [0x00, 0x01, uid_hi, uid_lo, 0x00 (L3TCPUDP)]
#   + list of entries: id (7 byte, raw SSID byte) + lt byte (bit7 = echo flag)
#   Return path errors are coded in bits 5..7 of the SSID byte (TNN: (ret-1) << 5).
NRR_ECHO_FLAG = 0x80
NRR_LT_MASK = 0x7F
NRR_REASONS = {0: 'no route', 1: 'local', 2: 'flexgate', 4: 'loop'}


def is_nrr(payload: bytes) -> bool:
    payload = bytes(payload or b'')
    return len(payload) >= 20 and payload[15] == 0 and payload[16] == 1 and (payload[19] & OP_MASK) == 0


def decode_nrr(payload: bytes) -> dict:
    """Returns dict(uid, entries=[(raw_id7, lt_byte)]) - like TNN reading NRRLIST."""
    payload = bytes(payload)
    entries = []
    pos = 20
    while len(payload) - pos >= 8:
        raw = payload[pos:pos + 7]
        if any(b & 0x01 for b in raw[:6]):
            break                                   # TNN getfid: EOA inside call
        entries.append((raw, payload[pos + 7]))
        pos += 8
    return dict(uid=(payload[17] << 8) | payload[18], entries=entries)


def encode_nrr(origin: str, destination: str, ttl: int, l4head: bytes, entries: list) -> bytes:
    data = bytearray(build_l3(origin, destination, ttl, bytes(l4head[:5])))
    for raw, lt in entries:
        data += bytes(raw[:7]) + bytes([int(lt) & 0xFF])
    return bytes(data)


def nrr_entry_call(raw: bytes) -> str:
    base = ''.join(chr(b >> 1) for b in raw[:6]).strip()
    ssid = (raw[6] >> 1) & 0x0F
    return f'{base}-{ssid}' if ssid else base


def nrr_entry_error(raw: bytes) -> str:
    err = raw[6] >> 5
    return NRR_REASONS.get(err, '')


def format_nrr(entries: list, ttl: int, my_call: str) -> tuple[str, list]:
    """TNN nrr2usr(): text line and structured hop list (call, echo, reason, missing)."""
    hops = []
    text = ''
    llt = entries[0][1] & NRR_LT_MASK if entries else 0
    for raw, lt_byte in entries:
        lt = lt_byte & NRR_LT_MASK
        while llt > lt:
            text += ' ?'
            hops.append(dict(call='?', echo=False, reason='', missing=True))
            llt -= 1
        call = nrr_entry_call(raw)
        text += ' ' + call
        hop = dict(call=call, echo=bool(lt_byte & NRR_ECHO_FLAG), reason='', missing=False, lt=lt)
        if lt_byte & NRR_ECHO_FLAG:
            text += '*'
            reason = nrr_entry_error(raw)
            if reason:
                text += f'<{reason}>'
                hop['reason'] = reason
        hops.append(hop)
        llt -= 1
    ttl += 1
    while llt > ttl:
        text += ' ?'
        hops.append(dict(call='?', echo=False, reason='', missing=True))
        llt -= 1
    text += ' ' + my_call
    hops.append(dict(call=my_call, echo=False, reason='', missing=False, lt=ttl))
    return text, hops
