from __future__ import annotations
from cfg.logger_config import logger
from ax25.ax25_util.ax25call_codec import encode_ax25call, decode_ax25call


FLEXNET_CTRL_DATA = 0x00
FLEXNET_CTRL_ROUTE_ADD = 0x01
FLEXNET_CTRL_ROUTE_DROP = 0x02
FLEXNET_CTRL_WHO_HAS = 0x03
FLEXNET_CTRL_I_HAVE = 0x04

FLEXNET_CONTROL_NAMES = {
    0x00: 'DATA',
    0x01: 'ROUTE_ADD',
    0x02: 'ROUTE_DROP',
    0x03: 'WHO_HAS',
    0x04: 'I_HAVE',
}


def encode_flexnet_data(src_call: str, dest_call: str = '', payload: bytes = b'') -> bytes:
    frame = bytes([FLEXNET_CTRL_DATA])
    frame += encode_ax25call(src_call)
    frame += encode_ax25call(dest_call)
    frame += payload
    return frame


def encode_flexnet_route_add(announced_call: str, via_call: str, quality: int = 100) -> bytes:
    frame = bytes([FLEXNET_CTRL_ROUTE_ADD])
    frame += encode_ax25call(announced_call)
    frame += bytes(7)
    frame += encode_ax25call(via_call)
    frame += bytes([quality & 0xFF])
    return frame


def encode_flexnet_route_drop(src_call: str, dest_call: str) -> bytes:
    frame = bytes([FLEXNET_CTRL_ROUTE_DROP])
    frame += encode_ax25call(src_call)
    frame += encode_ax25call(dest_call)
    return frame


def encode_flexnet_who_has(src_call: str, target_call: str) -> bytes:
    frame = bytes([FLEXNET_CTRL_WHO_HAS])
    frame += encode_ax25call(src_call)
    frame += encode_ax25call(target_call)
    return frame


def encode_flexnet_i_have(src_call: str, target_call: str, via_call: str = '') -> bytes:
    frame = bytes([FLEXNET_CTRL_I_HAVE])
    frame += encode_ax25call(src_call)
    frame += encode_ax25call(target_call)
    if via_call:
        frame += encode_ax25call(via_call)
        frame += bytes([100])
    return frame


def decode_flexnet_frame(payload: bytes) -> dict:
    if not payload or len(payload) < 15:
        return {}
    result = {}
    result['control'] = payload[0]
    result['control_name'] = FLEXNET_CONTROL_NAMES.get(payload[0], f'UNKNOWN(0x{payload[0]:02x})')
    result['src_call'], _ = decode_ax25call(payload[1:8])
    result['dest_call'], _ = decode_ax25call(payload[8:15])
    remaining = payload[15:]
    ctrl = payload[0]
    if ctrl == FLEXNET_CTRL_DATA:
        result['payload'] = remaining
        result['payload_len'] = len(remaining)
    elif ctrl == FLEXNET_CTRL_ROUTE_ADD:
        if len(remaining) >= 7:
            result['via_call'], _ = decode_ax25call(remaining[:7])
            result['quality'] = remaining[7] if len(remaining) > 7 else 100
        else:
            result['quality'] = 100
    elif ctrl == FLEXNET_CTRL_ROUTE_DROP:
        if len(remaining) >= 7:
            result['drop_call'], _ = decode_ax25call(remaining[:7])
    elif ctrl == FLEXNET_CTRL_WHO_HAS:
        result['target_call'] = result.get('dest_call', '')
        if remaining:
            result['target_info'] = remaining.decode('ASCII', 'ignore').strip('\x00').strip()
    elif ctrl == FLEXNET_CTRL_I_HAVE:
        result['target_call'] = result.get('dest_call', '')
        if len(remaining) >= 7:
            result['via_call'], _ = decode_ax25call(remaining[:7])
    return result
