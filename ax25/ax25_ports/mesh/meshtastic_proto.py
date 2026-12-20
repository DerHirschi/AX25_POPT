"""
Meshtastic client API, own code (MS1): stream framing and the subset of ToRadio / FromRadio that PoPT uses.

Interface facts only (field numbers, message layout, framing), taken from the published Meshtastic interface
description - no code and no .proto file copied, nothing generated:
    meshtastic/protobufs v2.8.3 (commit 62b09edf): meshtastic/mesh.proto, meshtastic/portnums.proto
    meshtastic.org docs, development/device/client-api ("Streaming version")
Byte layouts with sources: planung/MESHTASTIC/AUFWAND_EIGENCODE_MESHTASTIC.md, appendix A (outside the repo).

Stream (serial and TCP): 0x94 0xC3 <length MSB> <length LSB> <protobuf>, length <= 512. Towards the device only
ToRadio, from the device FromRadio; bytes outside frames are the device's debug console.

    ToRadio   1 packet MeshPacket | 3 want_config_id uint32 | 4 disconnect bool | 7 heartbeat Heartbeat
    FromRadio 1 id | 2 packet | 3 my_info | 4 node_info | 7 config_complete_id | 8 rebooted | 11 queueStatus
    MeshPacket 1 from fixed32 | 2 to fixed32 | 3 channel | 4 decoded Data | 5 encrypted bytes | 6 id fixed32 |
               7 rx_time fixed32 | 8 rx_snr float | 9 hop_limit | 10 want_ack | 12 rx_rssi int32 | 15 hop_start
    Data       1 portnum | 2 payload bytes (<= 233)
    MyNodeInfo 1 my_node_num        NodeInfo 1 num | 2 user User      User 1 id | 2 long_name | 3 short_name
    QueueStatus 1 res int32 | 2 free | 3 maxlen | 4 mesh_packet_id
    Heartbeat  1 nonce
    MeshPacket.to 0xFFFFFFFF: not for one node, but for the channel (broadcast)

Packets are returned as dicts in the key names the library uses (fromId, toId, decoded.portnum ...), so the
driver of MS2 can hand them to link.normalize_packet() like the library's packets.
"""
from ax25.ax25_ports.mesh import protowire as pw
from ax25.ax25_ports.mesh.config import BROADCAST_ID, is_node_id

START1 = 0x94
START2 = 0xC3
HEADER_LEN = 4
MAX_FRAME = 512                 # longer: corrupt, look for START1 again (client API docs)
DATA_PAYLOAD_LEN = 233          # Constants.DATA_PAYLOAD_LEN
BROADCAST_NUM = 0xFFFFFFFF
DEBUG_MAX = 4096                # bytes of device debug output kept until taken

# ToRadio
TO_PACKET = 1
TO_WANT_CONFIG_ID = 3
TO_DISCONNECT = 4
TO_HEARTBEAT = 7
# FromRadio
FROM_ID = 1
FROM_PACKET = 2
FROM_MY_INFO = 3
FROM_NODE_INFO = 4
FROM_CONFIG_COMPLETE_ID = 7
FROM_REBOOTED = 8
FROM_QUEUE_STATUS = 11
FROM_NAMES = {FROM_PACKET: 'packet', FROM_MY_INFO: 'my_info', FROM_NODE_INFO: 'node_info',
              FROM_CONFIG_COMPLETE_ID: 'config_complete_id', FROM_REBOOTED: 'rebooted',
              FROM_QUEUE_STATUS: 'queue_status'}
# MeshPacket
MP_FROM, MP_TO, MP_CHANNEL, MP_DECODED, MP_ENCRYPTED, MP_ID = 1, 2, 3, 4, 5, 6
MP_RX_TIME, MP_RX_SNR, MP_HOP_LIMIT, MP_WANT_ACK, MP_RX_RSSI, MP_HOP_START = 7, 8, 9, 10, 12, 15
# Data
DATA_PORTNUM, DATA_PAYLOAD = 1, 2

NAME_MAX = 40


class FrameError(ValueError):
    """ A message that does not fit into one stream frame. """


# ---------------------------------------------------------------------- framing
def frame(message: bytes) -> bytes:
    message = bytes(message)
    if len(message) > MAX_FRAME:
        raise FrameError(f'message of {len(message)} bytes > {MAX_FRAME}')
    return bytes((START1, START2, len(message) >> 8, len(message) & 0xFF)) + message


class Deframer:
    """ Byte stream -> protobuf messages. Resyncs on garbage; keeps device debug output (bounded). """

    def __init__(self):
        self._buf = bytearray()
        self._debug = bytearray()
        self.stats = dict(frames=0, resync=0, debug_bytes=0)

    def feed(self, data: bytes) -> list:
        self._buf.extend(data)
        out = []
        buf = self._buf
        while buf:
            start = buf.find(START1)
            if start < 0:
                self._to_debug(buf)
                buf.clear()
                break
            if start:
                self._to_debug(buf[:start])
                del buf[:start]
            if len(buf) < 2:
                break
            if buf[1] != START2:
                self._to_debug(buf[:1])
                del buf[:1]
                continue
            if len(buf) < HEADER_LEN:
                break
            size = (buf[2] << 8) | buf[3]
            if size > MAX_FRAME:
                self.stats['resync'] += 1
                del buf[:1]
                continue
            if len(buf) < HEADER_LEN + size:
                break
            out.append(bytes(buf[HEADER_LEN:HEADER_LEN + size]))
            del buf[:HEADER_LEN + size]
            self.stats['frames'] += 1
        return out

    def _to_debug(self, data):
        self.stats['debug_bytes'] += len(data)
        self._debug.extend(data)
        if len(self._debug) > DEBUG_MAX:
            del self._debug[:len(self._debug) - DEBUG_MAX]

    def take_debug(self) -> bytes:
        data = bytes(self._debug)
        self._debug.clear()
        return data


# ---------------------------------------------------------------------- ToRadio
def node_num(node_id: str) -> int:
    """ '!0000abcd' -> 0x0000abcd, '^all' -> broadcast. ValueError for anything else: signs, spaces, the
    broadcast number written as a node, the anonymous placeholder (review R20b). """
    if node_id == BROADCAST_ID:
        return BROADCAST_NUM
    if is_node_id(node_id):
        return int(str(node_id)[1:], 16)
    raise ValueError(f'node id {node_id!r}')


def node_id(num: int) -> str:
    return BROADCAST_ID if num == BROADCAST_NUM else f'!{num & pw.UINT32:08x}'


def to_want_config(nonce: int) -> bytes:
    return pw.field_varint(TO_WANT_CONFIG_ID, nonce & pw.UINT32)


def to_heartbeat(nonce: int = 0) -> bytes:
    inner = pw.field_varint(1, nonce & pw.UINT32) if nonce else b''
    return pw.field_bytes(TO_HEARTBEAT, inner)


def to_disconnect() -> bytes:
    return pw.field_bool(TO_DISCONNECT, True)


def to_packet(payload: bytes, portnum: int, dest: str, channel: int, hop_limit: int, want_ack: bool,
              packet_id: int) -> bytes:
    """ ToRadio.packet with a decoded Data. 'from' stays unset (the connected node sends it). """
    payload = bytes(payload)
    if len(payload) > DATA_PAYLOAD_LEN:
        raise FrameError(f'payload of {len(payload)} bytes > {DATA_PAYLOAD_LEN}')
    data = pw.field_varint(DATA_PORTNUM, portnum) + pw.field_bytes(DATA_PAYLOAD, payload)
    packet = (pw.field_fixed32(MP_TO, node_num(dest))
              + (pw.field_varint(MP_CHANNEL, channel) if channel else b'')
              + pw.field_bytes(MP_DECODED, data)
              + pw.field_fixed32(MP_ID, packet_id)
              + (pw.field_varint(MP_HOP_LIMIT, hop_limit) if hop_limit else b'')
              + (pw.field_bool(MP_WANT_ACK, True) if want_ack else b''))
    message = pw.field_bytes(TO_PACKET, packet)
    if len(message) > MAX_FRAME:
        raise FrameError('ToRadio too long')
    return message


# ---------------------------------------------------------------------- FromRadio
def parse_from_radio(message: bytes) -> tuple:
    """ (kind, value) of one FromRadio. kind: packet | my_info | node_info | config_complete_id | rebooted |
    queue_status | other ('' value). Raises pw.ProtoError on malformed bytes. """
    kind, value = 'other', ''
    for field, wire_type, raw in pw.fields(message):
        if field == FROM_ID:
            continue
        name = FROM_NAMES.get(field)
        if name is None:
            continue
        if field == FROM_PACKET and wire_type == pw.WT_LEN:
            kind, value = name, parse_mesh_packet(raw)
        elif field == FROM_MY_INFO and wire_type == pw.WT_LEN:
            kind, value = name, parse_my_info(raw)
        elif field == FROM_NODE_INFO and wire_type == pw.WT_LEN:
            kind, value = name, parse_node_info(raw)
        elif field == FROM_QUEUE_STATUS and wire_type == pw.WT_LEN:
            kind, value = name, parse_queue_status(raw)
        elif field in (FROM_CONFIG_COMPLETE_ID, FROM_REBOOTED) and wire_type == pw.WT_VARINT:
            kind, value = name, (raw & pw.UINT32 if field == FROM_CONFIG_COMPLETE_ID else bool(raw))
    return kind, value


def parse_mesh_packet(data: bytes) -> dict:
    """ MeshPacket -> dict in the library's key names. 'decoded' only for packets the device could decrypt. """
    packet = {}
    for field, wire_type, raw in pw.fields(data):
        if field == MP_FROM and wire_type == pw.WT_FIXED32:
            packet['from'] = raw
            packet['fromId'] = node_id(raw)
        elif field == MP_TO and wire_type == pw.WT_FIXED32:
            packet['to'] = raw
            packet['toId'] = node_id(raw)
        elif field == MP_CHANNEL and wire_type == pw.WT_VARINT:
            packet['channel'] = raw & pw.UINT32
        elif field == MP_DECODED and wire_type == pw.WT_LEN:
            packet['decoded'] = parse_data(raw)
        elif field == MP_ENCRYPTED and wire_type == pw.WT_LEN:
            packet['encrypted'] = True          # not for us / no key: the bytes are not kept
        elif field == MP_ID and wire_type == pw.WT_FIXED32:
            packet['id'] = raw
        elif field == MP_RX_TIME and wire_type == pw.WT_FIXED32:
            packet['rxTime'] = raw
        elif field == MP_RX_SNR and wire_type == pw.WT_FIXED32:
            packet['rxSnr'] = round(pw.as_float(raw), 2)
        elif field == MP_HOP_LIMIT and wire_type == pw.WT_VARINT:
            packet['hopLimit'] = raw & pw.UINT32
        elif field == MP_WANT_ACK and wire_type == pw.WT_VARINT:
            packet['wantAck'] = bool(raw)
        elif field == MP_RX_RSSI and wire_type == pw.WT_VARINT:
            packet['rxRssi'] = pw.as_int32(raw)
        elif field == MP_HOP_START and wire_type == pw.WT_VARINT:
            packet['hopStart'] = raw & pw.UINT32
    packet.setdefault('channel', 0)
    if 'to' not in packet:
        packet['to'], packet['toId'] = 0, node_id(0)
    return packet


def parse_data(data: bytes) -> dict:
    decoded = dict(portnum=0, payload=b'')
    for field, wire_type, raw in pw.fields(data):
        if field == DATA_PORTNUM and wire_type == pw.WT_VARINT:
            decoded['portnum'] = raw & pw.UINT32
        elif field == DATA_PAYLOAD and wire_type == pw.WT_LEN:
            decoded['payload'] = bytes(raw)
    return decoded


def parse_my_info(data: bytes) -> dict:
    info = dict(my_node_num=0)
    for field, wire_type, raw in pw.fields(data):
        if field == 1 and wire_type == pw.WT_VARINT:
            info['my_node_num'] = raw & pw.UINT32
    return info


def parse_node_info(data: bytes) -> dict:
    """ Only the number and the names (no position, no keys, no MAC: not needed, not kept). """
    info = dict(num=0, id='', long_name='', short_name='')
    for field, wire_type, raw in pw.fields(data):
        if field == 1 and wire_type == pw.WT_VARINT:
            info['num'] = raw & pw.UINT32
        elif field == 2 and wire_type == pw.WT_LEN:
            for user_field, user_type, value in pw.fields(raw):
                if user_type != pw.WT_LEN:
                    continue
                if user_field == 1:
                    info['id'] = pw.as_text(value, NAME_MAX)
                elif user_field == 2:
                    info['long_name'] = pw.as_text(value, NAME_MAX)
                elif user_field == 3:
                    info['short_name'] = pw.as_text(value, 8)
    return info


def parse_queue_status(data: bytes) -> dict:
    status = dict(res=0, free=0, maxlen=0, mesh_packet_id=0)
    names = {1: 'res', 2: 'free', 3: 'maxlen', 4: 'mesh_packet_id'}
    for field, wire_type, raw in pw.fields(data):
        if field in names and wire_type == pw.WT_VARINT:
            status[names[field]] = pw.as_int32(raw) if field == 1 else raw & pw.UINT32
    return status
