from collections import defaultdict
from threading import RLock
import string
import time

from cfg.logger_config import logger


NETROM_PID = 0xCF
NODES_SIGNATURE = 0xFF
MAX_INFO_LEN = 236
MAX_NODES_PER_FRAME = 11
OP_RIF = 0x00
OP_CONNECT_REQUEST = 0x01
OP_CONNECT_ACK = 0x02
OP_DISCONNECT_REQUEST = 0x03
OP_DISCONNECT_ACK = 0x04
OP_INFO = 0x05
OP_INFO_ACK = 0x06
OP_PID_CHANGE = 0x07
FLAG_CHOKE = 0x80
FLAG_NAK = 0x40
FLAG_MORE = 0x20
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


class NetRomDecodingERROR(Exception):
    def __init__(self, ax25_frame_conf: dict, e_text=''):
        payload = ax25_frame_conf.get('payload', b'')
        node_call = ax25_frame_conf.get('from_call_str', '')
        message = (
            f'NetRomDecodingERROR: {e_text}\n'
            f'node_call: {node_call}\n'
            f'payload: {bytes(payload).hex()}\n'
            f'payload length: {len(payload)}\n'
        )
        logger.error(message)
        super().__init__(e_text)


def decode_ax25call(inp: bytes):
    if len(inp) != 7:
        return 'INVALID', 0
    call = ''
    for char_byte in inp[:-1]:
        char = chr(int(char_byte) >> 1)
        if char not in string.ascii_letters + string.digits + ' -':
            return 'INVALID', int(inp[-1])
        call += char
    call = call.strip().upper()
    if not 2 <= len(call) <= 6:
        return 'INVALID', int(inp[-1])
    ssid = (int(inp[-1]) >> 1) & 0x0F
    return (f'{call}-{ssid}' if ssid else call), int(inp[-1])


def encode_ax25call(call: str, eoa: bool = False) -> bytes:
    call = str(call or '').strip().upper()
    base, _, ssid_text = call.partition('-')
    base = base[:6].ljust(6)
    try:
        ssid = int(ssid_text or 0) & 0x0F
    except (TypeError, ValueError):
        ssid = 0
    data = bytearray((ord(char) << 1) & 0xFE for char in base)
    status = 0x60 | (ssid << 1)
    if eoa:
        status |= 0x80
    data.append(status)
    return bytes(data)


def _printable(value: bytes) -> str:
    return ''.join(chr(item) if 32 <= item < 127 else ' ' for item in value).strip().upper()


def decode_alias(raw: bytes) -> str:
    return _printable(raw[:6])


def encode_alias(alias: str) -> bytes:
    value = ''.join(char for char in str(alias or '').upper() if 32 <= ord(char) < 127)
    return value[:6].ljust(6).encode('ASCII')


def decode_opcode(opcode_byte: int) -> dict:
    opcode = int(opcode_byte) & 0xFF
    return dict(
        Choke=(opcode >> 7) & 1,
        NAK=(opcode >> 6) & 1,
        More_Follows=(opcode >> 5) & 1,
        Reserved=(opcode >> 4) & 1,
        **{
            'More-Follows': (opcode >> 5) & 1,
            'Opcode-Value': opcode & 0x0F,
            'Opcode-Str': OPCODE_NAMES.get(opcode & 0x0F, f'unknown({hex(opcode & 0x0F)})'),
        },
    )


def encode_opcode(opcode: int, choke=False, nak=False, more=False) -> int:
    flags = 0
    if choke:
        flags |= FLAG_CHOKE
    if nak:
        flags |= FLAG_NAK
    if more:
        flags |= FLAG_MORE
    return (int(opcode) & 0x0F) | flags


class FragmentBuffer:
    def __init__(self, timeout: float = 300):
        self.timeout = float(timeout)
        self._lock = RLock()
        self.fragments: dict[tuple, list[tuple[bytes, bool, float]]] = defaultdict(list)

    def add_fragment(self, key: tuple, data: bytes, more_follows: bool) -> bytes:
        with self._lock:
            fragments = self.fragments[key]
            if not fragments and not more_follows:
                return b''
            fragments.append((bytes(data), bool(more_follows), time.time()))
            if more_follows:
                return b''
            combined = b''.join(item[0] for item in fragments)
            del self.fragments[key]
            return combined

    def clear(self, key: tuple | None = None):
        with self._lock:
            if key is None:
                self.fragments.clear()
            else:
                self.fragments.pop(key, None)

    def expire(self, timestamp: float | None = None):
        timestamp = float(timestamp or time.time())
        with self._lock:
            for key, fragments in list(self.fragments.items()):
                if not fragments:
                    del self.fragments[key]
                    continue
                if timestamp - fragments[-1][2] > self.timeout:
                    del self.fragments[key]


fragment_buffer = FragmentBuffer()


def decode_nodes_broadcast(payload_raw: bytes, from_call: str = '') -> dict:
    payload = bytes(payload_raw or b'')
    if len(payload) < 7:
        raise NetRomDecodingERROR({'payload': payload}, 'Payload < 7')
    if payload[0] != NODES_SIGNATURE:
        raise NetRomDecodingERROR({'payload': payload}, f'UI no valid Sig {hex(payload[0])} should be 0xFF')
    entries = {}
    chunks = payload[7:]
    for raw in (chunks[index:index + 21] for index in range(0, len(chunks), 21)):
        if len(raw) < 21:
            logger.debug(f'NetRom UI: incomplete entry ({len(raw)} bytes)')
            continue
        dest_call, _ = decode_ax25call(raw[:7])
        best_neighbor, _ = decode_ax25call(raw[13:20])
        if dest_call == 'INVALID' or best_neighbor == 'INVALID':
            continue
        entries[dest_call] = dict(
            dest_call=dest_call,
            dest_id=decode_alias(raw[7:13]),
            best_neighbor_call=best_neighbor,
            qual=int(raw[20]),
        )
    return dict(
        node_call=str(from_call or '').strip().upper(),
        node_id=decode_alias(payload[1:7]),
        node_nb_list=entries,
        signature=NODES_SIGNATURE,
        entry_count=len(entries),
    )


def NetRom_decode_UI(ax25_frame_conf: dict) -> dict:
    return decode_nodes_broadcast(
        ax25_frame_conf.get('payload', b''),
        ax25_frame_conf.get('from_call_str', ''),
    )


def encode_nodes_broadcast(alias: str, entries: list[dict], signature: int = NODES_SIGNATURE) -> bytes:
    data = bytearray([int(signature) & 0xFF])
    data += encode_alias(alias)
    for entry in list(entries or [])[:MAX_NODES_PER_FRAME]:
        data += encode_ax25call(entry.get('dest_call', ''))
        data += encode_alias(entry.get('dest_alias', ''))
        data += encode_ax25call(entry.get('best_neighbor_call', ''))
        data.append(max(0, min(255, int(entry.get('quality', 0)))))
    return bytes(data)


def decode_RIP(rip_payload: bytes, start_index: int = 0) -> dict:
    payload = bytes(rip_payload or b'')
    if len(payload) < 8:
        return {}
    call, _ = decode_ax25call(payload[:7])
    if call == 'INVALID':
        return {}
    rip = dict(call=call, raw_call=payload[:7], hop_count=int(payload[7]))
    index = 8
    if len(payload) >= 10:
        rip['transport_time'] = int.from_bytes(payload[8:10], byteorder='big')
        index = 10
    else:
        rip['raw_data'] = payload[index:].hex()
        return dict(rif_data=rip, bytes_consumed=len(payload))
    while index < len(payload):
        if payload[index] == 0x00:
            index += 1
            break
        if index + 1 >= len(payload):
            break
        length = int(payload[index])
        if length < 2 or index + length > len(payload):
            break
        option_type = int(payload[index + 1])
        data = payload[index + 2:index + length]
        if option_type == 0x00:
            rip['alias'] = decode_alias(data)
        elif option_type == 0x01 and len(data) >= 5:
            rip['ip'] = '.'.join(str(int(item)) for item in data[:4]) + f'/{int(data[4])}'
        else:
            rip[f'unknown_0x{option_type:02x}'] = dict(length=length - 2, data=data.hex())
        index += length
    return dict(rif_data=rip, bytes_consumed=index)


def decode_RIF(payload_raw: bytes) -> list:
    payload = bytes(payload_raw or b'')
    if not payload:
        return []
    if payload[0] != NODES_SIGNATURE:
        logger.debug(f'Invalid RIF signature: {payload[0]:02x}')
        return []
    result = []
    index = 1
    while index < len(payload):
        decoded = decode_RIP(payload[index:], index)
        rip = decoded.get('rif_data', {})
        consumed = int(decoded.get('bytes_consumed', 0))
        if consumed <= 0:
            break
        if rip.get('call', 'INVALID') != 'INVALID':
            result.append(decoded)
        index += consumed
        if index < len(payload) and payload[index] == 0x00:
            index += 1
    if index < len(payload):
        result.append(dict(rif_data=dict(raw_data=payload[index:].hex()), bytes_consumed=len(payload) - index))
    return result


def encode_RIF(rips: list[dict], signature: int = NODES_SIGNATURE) -> bytes:
    data = bytearray([int(signature) & 0xFF])
    for rip in list(rips or []):
        data += encode_ax25call(rip.get('call', ''), eoa=True)
        data.append(max(0, min(255, int(rip.get('hop_count', 0)))))
        rtt = max(0, min(65535, int(rip.get('transport_time', 0))))
        data += rtt.to_bytes(2, byteorder='big')
        alias = encode_alias(rip.get('alias', ''))
        if alias.strip(b' '):
            data += bytes([len(alias) + 2, 0x00]) + alias
        ip = str(rip.get('ip', ''))
        if ip:
            address, _, mask = ip.partition('/')
            try:
                octets = bytes(int(item) & 0xFF for item in address.split('.'))
            except (TypeError, ValueError):
                octets = b''
            if len(octets) == 4:
                value = bytes([7, 0x01]) + octets + bytes([int(mask or 24) & 0xFF])
                data += value
        data.append(0x00)
    return bytes(data)


def _l3_header(origin: str, destination: str, ttl: int, field_a: int, field_b: int,
               field_c: int, field_d: int, opcode: int, eoa=False) -> bytearray:
    return bytearray(
        encode_ax25call(origin)
        + encode_ax25call(destination, eoa=eoa)
        + bytes([
            max(0, min(255, int(ttl))),
            max(0, min(255, int(field_a))),
            max(0, min(255, int(field_b))),
            max(0, min(255, int(field_c))),
            max(0, min(255, int(field_d))),
            max(0, min(255, int(opcode))),
        ])
    )


def encode_connect_request(origin: str, destination: str, ttl: int, my_cir_idx: int, my_cir_id: int,
                           window: int, user_call: str, origin_node: str = '', uplink: str = '',
                           via: list | None = None, timeout: int = 0) -> bytes:
    data = _l3_header(origin, destination, ttl, my_cir_idx, my_cir_id, 0, 0, OP_CONNECT_REQUEST)
    data.append(max(0, min(255, int(window))) & 0x7F)
    data += encode_ax25call(user_call)
    data += encode_ax25call(origin_node or origin)
    if uplink:
        data += encode_ax25call(uplink)
        for call in (via or []):
            data += encode_ax25call(call)
    if timeout:
        data += max(0, min(65535, int(timeout))).to_bytes(2, byteorder='big')
    return bytes(data)


def encode_connect_ack(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                       my_cir_idx: int, my_cir_id: int, window: int, refused=False) -> bytes:
    opcode = encode_opcode(OP_CONNECT_ACK, choke=bool(refused))
    data = _l3_header(origin, destination, ttl, your_cir_idx, your_cir_id, my_cir_idx, my_cir_id, opcode)
    data.append(max(0, min(255, int(window))))
    return bytes(data)


def encode_disconnect(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                      acknowledge=False) -> bytes:
    opcode = OP_DISCONNECT_ACK if acknowledge else OP_DISCONNECT_REQUEST
    return bytes(_l3_header(origin, destination, ttl, your_cir_idx, your_cir_id, 0, 0, opcode))


def encode_info(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                tx_seq: int, rx_seq: int, information: bytes, choke=False, nak=False, more=False) -> bytes:
    opcode = encode_opcode(OP_INFO, choke=choke, nak=nak, more=more)
    data = _l3_header(origin, destination, ttl, your_cir_idx, your_cir_id, tx_seq, rx_seq, opcode)
    data += bytes(information or b'')
    return bytes(data)


def encode_info_ack(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                    rx_seq: int, choke=False, nak=False) -> bytes:
    opcode = encode_opcode(OP_INFO_ACK, choke=choke, nak=nak)
    return bytes(_l3_header(origin, destination, ttl, your_cir_idx, your_cir_id, 0, rx_seq, opcode))


def encode_pid_change(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int, pid: int) -> bytes:
    data = _l3_header(origin, destination, ttl, your_cir_idx, your_cir_id, 0, 0, OP_PID_CHANGE)
    data.append(max(0, min(255, int(pid))))
    return bytes(data)


def build_info_fragments(origin: str, destination: str, ttl: int, your_cir_idx: int, your_cir_id: int,
                         tx_seq: int, rx_seq: int, data: bytes) -> list[bytes]:
    payload = bytes(data or b'')
    chunks = [payload[index:index + MAX_INFO_LEN] for index in range(0, len(payload), MAX_INFO_LEN)] or [b'']
    result = []
    for index, chunk in enumerate(chunks):
        seq = (int(tx_seq) + index) % 256
        result.append(encode_info(
            origin, destination, ttl, your_cir_idx, your_cir_id,
            seq, rx_seq, chunk, more=index < len(chunks) - 1,
        ))
    return result


def decode_l3(payload_raw: bytes, from_call: str = '', defragment: bool = True) -> dict:
    payload = bytes(payload_raw or b'')
    if not payload:
        return {}
    if payload[0] == NODES_SIGNATURE:
        return dict(is_rif=True, rif_data=decode_RIF(payload))
    if len(payload) < 20:
        raise NetRomDecodingERROR({'payload': payload}, 'Payload too short for NET/ROM decoding')
    call_from, _ = decode_ax25call(payload[0:7])
    call_to, status = decode_ax25call(payload[7:14])
    if call_from == 'INVALID':
        raise NetRomDecodingERROR({'payload': payload, 'from_call_str': from_call}, 'Invalid source AX.25 call')
    if call_to == 'INVALID':
        raise NetRomDecodingERROR({'payload': payload, 'from_call_str': from_call}, 'Invalid destination AX.25 call')
    opcode_byte = payload[19]
    dec_opt = decode_opcode(opcode_byte)
    opcode_value = dec_opt['Opcode-Value']
    if opcode_value > OP_PID_CHANGE:
        raise NetRomDecodingERROR({'payload': payload, 'from_call_str': from_call}, f'Unknown NetRom opcode {hex(opcode_value)}')
    decoded = dict(
        call_from=call_from or str(from_call or '').upper(),
        call_to=call_to,
        destination_status=status,
        time_to_live=payload[14],
        cir_index=payload[15],
        cir_ID=payload[16],
        tx_seq=payload[17],
        rx_seq=payload[18],
        op_code=opcode_byte,
        dec_opt=dec_opt,
        information=b'',
        window_size=0,
        user_callsign='',
        timeout=0,
        your_cir_index=payload[15],
        your_cir_ID=payload[16],
        my_cir_index=0,
        my_cir_ID=0,
        choke=dec_opt['Choke'],
        inp_capable=False,
        flags=[],
        is_rif=False,
        is_l3local=bool(call_to and call_to == call_from),
        uplink_node='',
        via_list=[],
        pid=0,
        is_fragmented=False,
        inp_route=[],
        inp_marker=b'',
        raw_data='',
    )
    offset = 20
    if opcode_value == OP_CONNECT_REQUEST:
        if len(payload) < 34:
            raise NetRomDecodingERROR({'payload': payload}, 'Payload too short for Connect Request')
        decoded['cir_index'] = payload[15]
        decoded['cir_ID'] = payload[16]
        decoded['window_size'] = payload[20] & 0x7F
        user_call, _ = decode_ax25call(payload[21:28])
        origin_node, _ = decode_ax25call(payload[28:35])
        if user_call == 'INVALID' or origin_node == 'INVALID':
            raise NetRomDecodingERROR({'payload': payload, 'from_call_str': from_call}, 'Invalid connect request call field')
        decoded['user_callsign'] = f'{user_call}@{origin_node}'
        offset = 35
        if len(payload) >= 42:
            uplink_node, _ = decode_ax25call(payload[35:42])
            if uplink_node != 'INVALID':
                decoded['uplink_node'] = uplink_node
                offset = 42
                while offset + 7 <= len(payload):
                    via_call, _ = decode_ax25call(payload[offset:offset + 7])
                    if via_call == 'INVALID':
                        break
                    decoded['via_list'].append(via_call)
                    offset += 7
        if len(payload) >= offset + 2:
            decoded['timeout'] = int.from_bytes(payload[offset:offset + 2], byteorder='big')
    elif opcode_value == OP_CONNECT_ACK:
        if len(payload) < 21:
            raise NetRomDecodingERROR({'payload': payload}, 'Payload too short for Connect Acknowledge')
        decoded['your_cir_index'] = payload[15]
        decoded['your_cir_ID'] = payload[16]
        decoded['my_cir_index'] = payload[17]
        decoded['my_cir_ID'] = payload[18]
        decoded['cir_index'] = payload[15]
        decoded['cir_ID'] = payload[16]
        decoded['window_size'] = payload[20]
        decoded['choke'] = dec_opt['Choke']
    elif opcode_value in (OP_DISCONNECT_REQUEST, OP_DISCONNECT_ACK):
        decoded['your_cir_index'] = payload[15]
        decoded['your_cir_ID'] = payload[16]
    elif opcode_value == OP_INFO:
        decoded['your_cir_index'] = payload[15]
        decoded['your_cir_ID'] = payload[16]
        decoded['tx_seq'] = payload[17]
        decoded['rx_seq'] = payload[18]
        information = payload[offset:]
        if len(information) > MAX_INFO_LEN:
            raise NetRomDecodingERROR({'payload': payload, 'from_call_str': from_call}, 'Info field exceeds maximum length')
        if call_to == 'L3RTT':
            decoded['information'] = information
            if b'$N' in information:
                decoded['inp_capable'] = True
                parts = information.split(b'$N', 1)
                decoded['information'] = parts[0].rstrip()
                decoded['flags'] = [item.decode('ASCII', 'ignore') for item in parts[1].split(b'$') if item.strip()]
            else:
                decoded['flags'] = [item.decode('ASCII', 'ignore') for item in information.split(b'$') if item.strip()]
        else:
            key = (call_from, call_to, payload[15], payload[16], payload[17])
            decoded['is_fragmented'] = bool(dec_opt['More_Follows'])
            if defragment:
                complete = fragment_buffer.add_fragment(key, information, bool(dec_opt['More_Follows']))
                decoded['information'] = complete if complete else information
            else:
                decoded['information'] = information
    elif opcode_value == OP_INFO_ACK:
        decoded['your_cir_index'] = payload[15]
        decoded['your_cir_ID'] = payload[16]
        decoded['rx_seq'] = payload[18]
        decoded['choke'] = dec_opt['Choke']
    elif opcode_value == OP_PID_CHANGE:
        if len(payload) < 21:
            raise NetRomDecodingERROR({'payload': payload}, 'Payload too short for PID Change')
        decoded['pid'] = payload[20]
    elif opcode_value == OP_RIF:
        decoded['is_rif'] = True
        decoded['rif_data'] = decode_RIF(payload[20:])
        decoded['information'] = payload[20:]
    else:
        logger.debug(f'Unknown NetRom opcode: {hex(opcode_value)}')
        decoded['information'] = payload[offset:]
        decoded['raw_data'] = payload[offset:].hex()
    decoded['last_rx_seq'] = decoded['rx_seq']
    return decoded


def decode_INP_DHLC(ax25_payload: bytes, from_call: str = '') -> dict:
    return decode_l3(ax25_payload, from_call)


def NetRom_decode_I(ax25_payload: bytes, defragment: bool = True) -> dict:
    try:
        return decode_l3(ax25_payload, defragment=defragment)
    except NetRomDecodingERROR:
        return {}
