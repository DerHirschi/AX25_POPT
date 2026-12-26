"""
One-line text of routing interlink frames (trace ring buffer entries): used by the GUI
monitor (gui/routing/tab_monitor.py) and the routing debug log (core/routing/debug_log.py).
Stateless, decodes with ax25.ax25_netrom.codec, never raises.
"""
from ax25.ax25_netrom import codec

PROTOCOLS = ('all', 'nodes', 'inp', 'l3rtt', 'l4', 'ip', 'flexnet')


def _rif_alias(rip: dict) -> str:
    alias = str(rip.get('alias') or '')
    return f'{alias}:' if alias else ''


def classify(direction: str, frame: bytes) -> str:
    if frame[:1] == b'F':
        return 'flexnet'
    if 'UI' in direction:
        return 'nodes'
    if frame[:1] == b'\xff':
        return 'inp'
    try:
        dec = codec.decode_l3(frame)
    except Exception:
        return 'l4'
    if dec['call_to'] == codec.L3RTT_CALL:
        return 'l3rtt'
    if dec['dec_opt']['Opcode-Value'] == 0 and dec['cir_index'] == 0x0C and dec['cir_ID'] == 0x0C:
        return 'ip'
    return 'l4'


def describe(direction: str, frame: bytes) -> str:
    """One line per frame, decoded with the stateless codec."""
    try:
        if frame[:1] == b'F':
            return 'FlexNet ' + bytes(frame[1:80]).decode('ascii', 'replace').replace('\r', '\\r')
        if 'UI' in direction:
            dec = codec.decode_nodes_broadcast(frame)
            items = ' '.join(f"{e['dest_id']}:{e['dest_call']}/{e['qual']}" for e in dec['node_entries'][:12])
            return f"NODES {dec['node_id']} ({dec['entry_count']}) {items}"
        if frame[:1] == b'\xff':
            rips = codec.decode_RIF(frame)
            # ALIAS:CALL/hN/tN like the NODES line; the alias only when the entry carries one (INP option 0)
            items = ' '.join(f"{_rif_alias(r['rif_data'])}{r['rif_data'].get('call')}/h{r['rif_data'].get('hop_count')}"
                             f"/t{r['rif_data'].get('transport_time')}" for r in rips[:12])
            return f"INP RIF ({len(rips)}) {items}"
        dec = codec.decode_l3(frame)
        head = f"{dec['call_from']}>{dec['call_to']} ttl={dec['time_to_live']}"
        if codec.is_nrr(frame):
            nrr = codec.decode_nrr(frame)
            hops = ' '.join(codec.nrr_entry_call(raw) + ('*' if lt & codec.NRR_ECHO_FLAG else '')
                            for raw, lt in nrr['entries'])
            return f"{head} NRR uid={nrr['uid']} {hops}"
        if dec['call_to'] == codec.L3RTT_CALL:
            if dec.get('is_broad'):
                return f"{head} BROAD ({len(dec.get('node_nb_list', {}))})"
            text = bytes(dec['information']).decode('ascii', 'replace').strip()
            return f"{head} {text[:110]}"
        opt = dec['dec_opt']
        flags = ''.join(f for f, k in (('C', 'Choke'), ('N', 'NAK'), ('M', 'More_Follows')) if opt.get(k))
        text = (f"{head} cir {dec['cir_index']:02X}/{dec['cir_ID']:02X} {opt['Opcode-Str']} "
                f"tx={dec['tx_seq']} rx={dec['rx_seq']} {flags}")
        if opt['Opcode-Value'] == codec.OP_CONNECT_REQUEST:
            text += f" wnd={dec['window_size']} {dec['user_callsign']} uplink={dec['uplink_node']}"
        elif opt['Opcode-Value'] == codec.OP_CONNECT_ACK:
            text += f" wnd={dec['window_size']}"
        elif dec['information']:
            info = bytes(dec['information'])
            text += f" len={len(info)} " + info[:60].decode('ascii', 'replace').replace('\r', '\\r')
        return text
    except Exception as ex:
        return f'?? {ex} {bytes(frame[:40]).hex()}'


def hexdump(data: bytes) -> str:
    lines = []
    for offset in range(0, len(data), 16):
        chunk = data[offset:offset + 16]
        hexpart = ' '.join(f'{b:02X}' for b in chunk)
        text = ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)
        lines.append(f'{offset:04X}  {hexpart:<48}  {text}')
    return '\n'.join(lines)
