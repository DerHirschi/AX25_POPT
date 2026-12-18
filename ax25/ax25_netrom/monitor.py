from cfg.constant import PARAM_MAX_MON_WIDTH
from cfg.logger_config import logger
from fnc.str_fnc import try_decode


def NetRom_decode_UI_mon(netrom_cfg: dict):
    call_of_sending_node = netrom_cfg.get('node_call', '')
    id_of_sending_node = netrom_cfg.get('node_id', '')
    node_nb_list = netrom_cfg.get('node_nb_list', {})
    monitor_str = f"┌──┴─▶ NET/ROM Routing▽ {id_of_sending_node}:{call_of_sending_node}\n"
    monitor_str += "├►Neighbors - Alias  - BestNeighbor - BestQual\n"
    remaining = len(node_nb_list)
    for de, item in node_nb_list.items():
        de_id = item.get('dest_id', '')
        best_nb = item.get('best_neighbor_call', '')
        qual = item.get('qual', '')
        remaining -= 1
        prefix = '├' if remaining else '└'
        monitor_str += f"{prefix}►{de.ljust(9)} - {de_id.ljust(6)} - {best_nb.ljust(12)} - {qual}\n"
    return monitor_str


def NetRom_decode_RIF_mon(netrom_cfg: dict) -> str:
    rif_data = netrom_cfg.get('rif_data', [])
    monitor_str = "┌──┴─▶ NET/ROM RIF▽\n"
    max_str_len = len(monitor_str)
    if netrom_cfg.get('inp_capable', False):
        new_str = "├►INP Capable: Yes\n"
        max_str_len = max(max_str_len, len(new_str))
        monitor_str += new_str
    if not rif_data:
        monitor_str += "├►Error: No valid RIP segments decoded\n"
    for rip in rif_data:
        rif = rip['rif_data']
        call = rif.get('call', 'INVALID')
        if call == 'INVALID':
            call = f"INVALID({rif.get('raw_call', 'unknown').hex()})"
        if 'hop_count' in rif and 'transport_time' in rif:
            new_str = f"├►RIP: Call={call.ljust(9)} Hop={str(rif['hop_count']).ljust(2)} RTT={rif['transport_time']}\n"
        else:
            new_str = f"├►Node: {call.ljust(9)}\n"
        max_str_len = max(max_str_len, len(new_str))
        monitor_str += new_str
        if 'alias' in rif:
            new_str = f"├►  Alias: {rif['alias']}\n"
            max_str_len = max(max_str_len, len(new_str))
            monitor_str += new_str
        if 'ip' in rif:
            new_str = f"├►  IP: {rif['ip']}\n"
            max_str_len = max(max_str_len, len(new_str))
            monitor_str += new_str
        for key, value in rif.items():
            if key.startswith('unknown_'):
                new_str = f"├►  Unknown Option ({key}, length={value['length']}): {value['data']}\n"
                max_str_len = max(max_str_len, len(new_str))
                monitor_str += new_str
    monitor_str += f"└{'─' * (max_str_len - 1)}┘\n"
    return monitor_str


def NetRom_decode_I_mon(netrom_cfg: dict) -> str:
    if netrom_cfg.get('is_rif', False) or 'rif_data' in netrom_cfg:
        return NetRom_decode_RIF_mon(netrom_cfg)
    call_to = netrom_cfg.get('call_to', '')
    monitor_str = f"┌──┴─▶ NET/ROM▽ {netrom_cfg.get('call_from', '')}->{call_to} ttl {netrom_cfg.get('time_to_live', '')}\n"
    cir_index = f"{netrom_cfg.get('cir_index', 0):02x}"
    cir_id = f"{netrom_cfg.get('cir_ID', 0):02x}"
    dec_opt = netrom_cfg.get('dec_opt', {})
    opcode_str = dec_opt.get('Opcode-Str', 'unknown')
    opcode_value = dec_opt.get('Opcode-Value', 0)
    base_info = f"CID {cir_index}/{cir_id} txseq {netrom_cfg.get('tx_seq', 0)} rxseq {netrom_cfg.get('rx_seq', 0)}"
    opt_info = (
        f"OPT: Choke({dec_opt.get('Choke', 0)}) NAK({dec_opt.get('NAK', 0)}) "
        f"More({dec_opt.get('More-Follows', 0)}) Res({dec_opt.get('Reserved', 0)})"
    )
    if call_to == 'L3RTT':
        monitor_str += f"├►L3RTT Frame: INP Capable={'Yes' if netrom_cfg.get('inp_capable', False) else 'No'}\n"
        if netrom_cfg.get('flags'):
            monitor_str += f"├►Other Flags: {netrom_cfg['flags']}\n"
        information = netrom_cfg.get('information', b'')
        info_str = information.decode('ASCII', 'ignore') if isinstance(information, (bytes, bytearray)) else str(information)
        monitor_str += f"├────▶ Payload▽ (ASCII) len={len(info_str)}\n└►{info_str}\n"
        return monitor_str
    if opcode_value == 0x01:
        via_str = f" via {', '.join(netrom_cfg.get('via_list', []))}" if netrom_cfg.get('via_list') else ''
        monitor_str += (
            f"└►{opcode_str}: my ckt {cir_index}/{cir_id} wnd {netrom_cfg.get('window_size', 0)} "
            f"{netrom_cfg.get('user_callsign', '')} uplink {netrom_cfg.get('uplink_node', '')}{via_str} "
            f"timeout {netrom_cfg.get('timeout', 0)} {'L3LOCAL' if netrom_cfg.get('is_l3local') else ''}\n"
        )
        return monitor_str
    if opcode_value == 0x02:
        your_index = f"{netrom_cfg.get('your_cir_index', 0):02x}"
        your_id = f"{netrom_cfg.get('your_cir_ID', 0):02x}"
        my_index = f"{netrom_cfg.get('my_cir_index', 0):02x}"
        my_id = f"{netrom_cfg.get('my_cir_ID', 0):02x}"
        refused = 'refused' if netrom_cfg.get('choke', 0) else ''
        monitor_str += (
            f"└►{opcode_str}: ur ckt {your_index}/{your_id} my ckt {my_index}/{my_id} "
            f"wnd {netrom_cfg.get('window_size', 0)} {refused} "
            f"{'L3LOCAL' if netrom_cfg.get('is_l3local') else ''}\n"
        )
        return monitor_str
    if opcode_value in (0x03, 0x04, 0x06):
        monitor_str += f"└►{opcode_str}({hex(opcode_value)}): {base_info}\n"
        return monitor_str
    if opcode_value == 0x07:
        monitor_str += f"└►{opcode_str}({hex(opcode_value)}): {base_info} PID {netrom_cfg.get('pid', 0):02x}\n"
        return monitor_str
    if opcode_value == 0x00 and netrom_cfg.get('ip_info'):
        monitor_str += f"└►{netrom_cfg['ip_info']}\n"
        return monitor_str
    if opcode_value == 0x00:
        max_str_len = 0
        monitor_str += f"├►{opcode_str}({hex(opcode_value)}): {base_info}\n├►{opt_info}\n"
        if netrom_cfg.get('inp_capable'):
            monitor_str += "├►INP Capable: Yes\n"
        route_str = ''
        count = 0
        for route_hop in netrom_cfg.get('inp_route', []):
            call, hop_counter, marker = route_hop
            route_str += f"{call.ljust(9)}({hop_counter}){'*' if marker else ''}"
            count += 1
            if count > 5 or marker:
                count = 0
                new_str = f"├►Route:   {route_str} ▽\n"
                monitor_str += new_str
                max_str_len = max(max_str_len, len(new_str))
                route_str = '->'
            else:
                route_str += '->'
        if route_str:
            new_str = f"├►Route: {route_str[:-2]}\n"
            monitor_str += new_str
            max_str_len = max(max_str_len, len(new_str))
        if monitor_str.endswith('->\n'):
            monitor_str = monitor_str[:-3] + '\n'
        if netrom_cfg.get('flags'):
            monitor_str += f"├►Flags: {netrom_cfg['flags']}\n"
        marker = netrom_cfg.get('inp_marker', b'')
        if marker:
            marker_str = marker.hex() if isinstance(marker, (bytes, bytearray)) else str(marker)
            monitor_str += f"├────▶ Marker▽ (Hex) len={len(marker)}\n└►{marker_str}\n"
        elif netrom_cfg.get('raw_data'):
            monitor_str += f"├────▶ Raw Data▽ (Hex) len={len(netrom_cfg['raw_data'])//2}\n└►{netrom_cfg['raw_data']}\n"
        elif max_str_len:
            monitor_str += f"└{'─' * (max_str_len - 1)}┘\n"
        else:
            monitor_str += "└►No marker or data\n"
        return monitor_str
    monitor_str += f"├►{opcode_str}({hex(opcode_value)}): {base_info}\n├►{opt_info}\n"
    if netrom_cfg.get('is_fragmented'):
        monitor_str += f"├►Fragmented: {'Pending' if dec_opt.get('More-Follows') else 'Complete'}\n"
    information = netrom_cfg.get('information', b'')
    if information:
        try:
            if isinstance(information, (bytes, bytearray)):
                # same text detection as the AX.25 monitor (UTF-8, CP437, Latin-1 ...): umlauts stay
                info_str, decoding = try_decode(bytes(information), ignore=True)
            else:
                info_str, decoding = str(information), 'Text'
            monitor_str += f"├────▶ Payload▽ ({decoding}) len={len(information)}\n"
            payload_lines = info_str.replace('\r\n', '\n').replace('\r', '\n').split('\n')
            while '' in payload_lines:
                payload_lines.remove('')
            count = len(payload_lines)
            for line in payload_lines:
                while len(line) > PARAM_MAX_MON_WIDTH:
                    monitor_str += f"├►{line[:PARAM_MAX_MON_WIDTH]}\n"
                    line = line[PARAM_MAX_MON_WIDTH:]
                if line:
                    count -= 1
                    monitor_str += f"├►{line}\n" if count else f"└►{line}\n"
        except Exception as error:
            logger.warning(f'Failed to decode information: {error}', exc_info=True)
            raw = information.hex() if isinstance(information, (bytes, bytearray)) else str(information)
            monitor_str += f"└►RAW: {raw}\n"
    elif netrom_cfg.get('raw_data'):
        monitor_str += f"├────▶ Raw Data▽ (Hex) len={len(netrom_cfg['raw_data'])//2}\n└►{netrom_cfg['raw_data']}\n"
    if not monitor_str.endswith('\n'):
        monitor_str += '\n'
    return monitor_str
