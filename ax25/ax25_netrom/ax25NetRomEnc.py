from __future__ import annotations
from cfg.logger_config import logger
from ax25.ax25_util.ax25call_codec import encode_ax25call, decode_ax25call


def encode_opcode(opcode_value: int, choke=0, nak=0, more_follows=0, reserved=0) -> int:
    b = opcode_value & 0x0F
    if choke:    b |= 0x80
    if nak:      b |= 0x40
    if more_follows: b |= 0x20
    if reserved: b |= 0x10
    return b


def encode_netrom_header(call_from: str, call_to: str, ttl: int = 30) -> bytes:
    return encode_ax25call(call_from) + encode_ax25call(call_to) + bytes([ttl & 0xFF])


def encode_transport_header(cir_index: int, cir_id: int, tx_seq: int, rx_seq: int, opcode: int) -> bytes:
    return bytes([cir_index & 0xFF, cir_id & 0xFF, tx_seq & 0xFF, rx_seq & 0xFF, opcode & 0xFF])


def encode_netrom_ui(node_alias: str, neighbors: list) -> bytes:
    if not node_alias or len(node_alias) > 6:
        raise ValueError(f"node_alias must be 1-6 chars, got '{node_alias}'")
    alias_bytes = node_alias.upper().ljust(6)[:6].encode('ASCII')
    payload = b'\xFF' + alias_bytes
    for nb in neighbors:
        call = nb.get('callsign', '')
        alias = nb.get('alias', '').ljust(6)[:6]
        best_nb = nb.get('best_neighbor', '')
        quality = nb.get('quality', 0)
        payload += encode_ax25call(call) + alias.encode('ASCII') + encode_ax25call(best_nb) + bytes([quality & 0xFF])
    logger.debug(f"Encoded NET/ROM UI: {payload.hex()}")
    return payload


def encode_connect_request(call_from: str, call_to: str, ttl: int,
                           cir_index: int, cir_id: int, tx_seq: int, rx_seq: int,
                           window_size: int, user_callsign: str, origin_node: str,
                           uplink_node: str = '', via_list: list = None,
                           timeout: int = 180) -> bytes:
    opcode = encode_opcode(0x01)
    nh = encode_netrom_header(call_from, call_to, ttl)
    th = encode_transport_header(cir_index, cir_id, tx_seq, rx_seq, opcode)
    payload = th + bytes([window_size & 0x7F]) + encode_ax25call(user_callsign) + encode_ax25call(origin_node)
    if uplink_node:
        payload += encode_ax25call(uplink_node)
        if via_list:
            for via in via_list:
                payload += encode_ax25call(via)
    payload += timeout.to_bytes(2, 'big')
    logger.debug(f"Encoded CONN_REQ: src={call_from} dst={call_to} user={user_callsign}")
    return nh + payload


def encode_connect_ack(call_from: str, call_to: str, ttl: int,
                       cir_index: int, cir_id: int, tx_seq: int, rx_seq: int,
                       your_cir_index: int, your_cir_id: int,
                       my_cir_index: int, my_cir_id: int,
                       window_size: int, choke: bool = False) -> bytes:
    opcode = encode_opcode(0x01, choke=choke) if choke else encode_opcode(0x02)
    nh = encode_netrom_header(call_from, call_to, ttl)
    th = encode_transport_header(cir_index, cir_id, tx_seq, rx_seq, opcode)
    payload = th + bytes([your_cir_index & 0xFF, your_cir_id & 0xFF,
                          my_cir_index & 0xFF, my_cir_id & 0xFF,
                          window_size & 0xFF])
    return nh + payload


def encode_disconnect(call_from: str, call_to: str, ttl: int,
                      cir_index: int, cir_id: int, tx_seq: int, rx_seq: int) -> bytes:
    opcode = encode_opcode(0x03)
    nh = encode_netrom_header(call_from, call_to, ttl)
    th = encode_transport_header(cir_index, cir_id, tx_seq, rx_seq, opcode)
    return nh + th


def encode_disconnect_ack(call_from: str, call_to: str, ttl: int,
                          cir_index: int, cir_id: int, tx_seq: int, rx_seq: int) -> bytes:
    opcode = encode_opcode(0x04)
    nh = encode_netrom_header(call_from, call_to, ttl)
    th = encode_transport_header(cir_index, cir_id, tx_seq, rx_seq, opcode)
    return nh + th


def encode_info_frame(call_from: str, call_to: str, ttl: int,
                      cir_index: int, cir_id: int, tx_seq: int, rx_seq: int,
                      data: bytes, more_follows: bool = False) -> bytes:
    opcode = encode_opcode(0x05, more_follows=more_follows)
    nh = encode_netrom_header(call_from, call_to, ttl)
    th = encode_transport_header(cir_index, cir_id, tx_seq, rx_seq, opcode)
    return nh + th + data


def encode_info_ack(call_from: str, call_to: str, ttl: int,
                    cir_index: int, cir_id: int, tx_seq: int, rx_seq: int) -> bytes:
    opcode = encode_opcode(0x06)
    nh = encode_netrom_header(call_from, call_to, ttl)
    th = encode_transport_header(cir_index, cir_id, tx_seq, rx_seq, opcode)
    return nh + th


def encode_pid_change(call_from: str, call_to: str, ttl: int,
                      cir_index: int, cir_id: int, tx_seq: int, rx_seq: int,
                      new_pid: int) -> bytes:
    opcode = encode_opcode(0x07)
    nh = encode_netrom_header(call_from, call_to, ttl)
    th = encode_transport_header(cir_index, cir_id, tx_seq, rx_seq, opcode)
    return nh + th + bytes([new_pid & 0xFF])


def encode_L3RTT(node_info: str, inp_capable: bool = True, flags: list = None) -> bytes:
    data = node_info.encode('ASCII', 'ignore')
    if inp_capable:
        data += b'$N'
        if flags:
            for flag in flags or []:
                data += b'$' + flag.encode('ASCII', 'ignore')
        else:
            data += b'N0'
    return data


def encode_inp_route_record(call_from: str, call_to: str, ttl: int,
                            cir_index: int, cir_id: int, tx_seq: int, rx_seq: int,
                            route: list, marker: bytes = b'') -> bytes:
    opcode = encode_opcode(0x00)
    nh = encode_netrom_header(call_from, call_to, ttl)
    th = encode_transport_header(cir_index, cir_id, tx_seq, rx_seq, opcode)
    route_data = b''
    for hop in route:
        if isinstance(hop, tuple) and len(hop) >= 2:
            call = hop[0]
            hop_cnt = hop[1] if isinstance(hop[1], int) else hop[1] if hop[1] != 'INVALID' else 0
            echo_flag = 0x80 if (len(hop) > 2 and hop[2]) else 0x00
            route_data += encode_ax25call(call)
            route_data += bytes([(hop_cnt & 0x1F) | echo_flag])
        elif isinstance(hop, dict):
            call = hop.get('call', '')
            hop_cnt = hop.get('hop_count', 0)
            echo_flag = 0x80 if hop.get('echo', False) else 0x00
            route_data += encode_ax25call(call)
            route_data += bytes([(hop_cnt & 0x1F) | echo_flag])
    if marker:
        route_data += marker
    logger.debug(f"Encoded INP Route Record: {route_data.hex()}")
    return nh + th + route_data


def encode_RIF(routes: list) -> bytes:
    payload = b'\xFF'
    for route in routes:
        if isinstance(route, dict):
            call = route.get('call', '')
            hop_count = route.get('hop_count', 0)
            transport_time = route.get('transport_time', 0)
            alias = route.get('alias')
            ip = route.get('ip')
            payload += encode_ax25call(call) + bytes([hop_count & 0xFF])
            payload += transport_time.to_bytes(2, 'big')
            if alias:
                alias_bytes = alias.encode('ASCII', 'ignore')
                payload += bytes([len(alias_bytes) + 2, 0x00]) + alias_bytes
            if ip:
                parts = ip.split('/')
                ip_bytes = bytes(int(x) for x in parts[0].split('.')) + bytes([int(parts[1]) if len(parts) > 1 else 0])
                payload += bytes([len(ip_bytes) + 2, 0x01]) + ip_bytes
            payload += b'\x00'
        elif isinstance(route, tuple) and len(route) >= 3:
            call, hop_count, transport_time = route[0], route[1], route[2]
            payload += encode_ax25call(call) + bytes([hop_count & 0xFF])
            payload += transport_time.to_bytes(2, 'big')
            if len(route) > 3 and route[3]:
                alias_bytes = route[3].encode('ASCII', 'ignore')
                payload += bytes([len(alias_bytes) + 2, 0x00]) + alias_bytes
            payload += b'\x00'
    logger.debug(f"Encoded RIF: {payload.hex()}")
    return payload


def encode_RIP(call: str, hop_count: int, transport_time: int,
               alias: str = None, ip: str = None) -> bytes:
    payload = encode_ax25call(call) + bytes([hop_count & 0xFF])
    payload += transport_time.to_bytes(2, 'big')
    if alias:
        alias_bytes = alias.encode('ASCII', 'ignore')
        payload += bytes([len(alias_bytes) + 2, 0x00]) + alias_bytes
    if ip:
        parts = ip.split('/')
        ip_bytes = bytes(int(x) for x in parts[0].split('.')) + bytes([int(parts[1]) if len(parts) > 1 else 0])
        payload += bytes([len(ip_bytes) + 2, 0x01]) + ip_bytes
    payload += b'\x00'
    logger.debug(f"Encoded RIP: {payload.hex()}")
    return payload


def decode_netrom_ui_compat(payload: bytes) -> dict:
    try:
        from ax25.ax25_netrom.ax25NetRom import NetRom_decode_UI
        result = NetRom_decode_UI({'payload': payload, 'from_call_str': ''})
        neighbors = []
        for nb in result.get('neighbors', []):
            neighbors.append({
                'callsign': nb.get('call', ''),
                'alias': nb.get('alias_nb', ''),
                'best_neighbor': nb.get('best_nb', ''),
                'quality': nb.get('qual', 0),
            })
        return {
            'alias': result.get('alias', ''),
            'neighbors': neighbors,
        }
    except (ImportError, AttributeError):
        pass
    return decode_netrom_ui_payload(payload)


def decode_netrom_ui_payload(payload: bytes) -> dict:
    if len(payload) < 7 or payload[0] != 0xFF:
        return {'alias': '', 'neighbors': []}
    alias = payload[1:7].decode('ASCII', 'ignore').strip()
    neighbors = []
    pos = 7
    while pos + 21 <= len(payload):
        call = decode_ax25call(payload[pos:pos + 7])[0]
        alias_nb = payload[pos + 7:pos + 13].decode('ASCII', 'ignore').strip()
        best_nb = decode_ax25call(payload[pos + 13:pos + 20])[0] if pos + 20 <= len(payload) else ''
        quality = payload[pos + 20] if pos + 20 < len(payload) else 0
        if not call:
            break
        neighbors.append({
            'callsign': call,
            'alias': alias_nb,
            'best_neighbor': best_nb,
            'quality': quality,
        })
        pos += 21
    return {'alias': alias, 'neighbors': neighbors}
