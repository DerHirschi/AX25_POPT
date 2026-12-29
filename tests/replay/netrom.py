"""
replay.netrom - PRIO 178 (KOORDINATION>PRP-105, shared with DEV-Core's replay.corpus): the NET/ROM payload of a
decoded corpus frame, as the routing layer takes it (l3.rx_ui_broadcast / l3.rx_frame): NODES broadcasts, INP3
RIFs (hop count and time raw, the alias option), L3RTT frames (the corpus keeps only the form of their text: an
L3RTT of the TNN layout with the frame's origin and TTL).

    from replay import netrom
    data = netrom.payload_of(line['frame']['ax25'])    # the info field (PID 0xCF) or None (DEV-Core ax25.frame_bytes)
    got = netrom.classify(line['frame']['ax25'])       # (kind, payload, ui) or None
"""
from ax25.ax25_netrom import codec
from l3_replay import nodes_ui, rif
from replay.corpus import call_str


def _rip(item) -> bytes:
    """ one INP3 RIP from the decoded entry: the call, the raw hop count and time, the alias option (type 0) """
    data = bytearray(codec.encode_ax25call(call_str(item.get('call', ['NOCALL', 0]))))
    data.append(int(item.get('hops', 0)) & 0xFF)
    data += (int(item.get('tt', 0)) & 0xFFFF).to_bytes(2, 'big')
    for opt in item.get('opt') or ():
        alias = opt.get('alias') if isinstance(opt, dict) else None
        if opt.get('type') == 0 and alias:
            data += bytes([len(alias) + 2, codec.INP_OPT_ALIAS]) + str(alias).encode('ascii', 'replace')
    data.append(codec.INP_EOP)
    return bytes(data)


def classify(ax25: dict):
    """ (kind, payload, ui) of a frame the routing layer takes, or None """
    nr = ax25.get('netrom') or {}
    kind = nr.get('kind')
    ui = ax25.get('type') == 'UI'
    if kind == 'nodes':
        entries = [(call_str(d.get('call')), str(d.get('alias', '')), call_str(d.get('via')), int(d.get('q', 0)))
                   for d in nr.get('dest') or ()]
        return 'nodes', nodes_ui(str(nr.get('alias', '')), *entries), True
    if kind == 'inp3':
        return 'inp3', rif(*(_rip(item) for item in nr.get('rip') or ())), ui
    if kind == 'l3' and call_str(nr.get('dest')) == codec.L3RTT_CALL:
        # the text is not in the corpus (only its form): an L3RTT of the TNN layout with its origin and TTL
        frame = codec.encode_l3rtt(call_str(nr.get('origin')), 1, 0, 0, 1, 'AL0000',
                                   mtu=min(int((nr.get('l3rtt') or {}).get('len', 0)) + 20, codec.MAX_FRAME_LEN))
        frame = frame[:14] + bytes([int(nr.get('ttl', 2)) & 0xFF]) + frame[15:]
        return 'l3rtt', frame, False
    return None


def payload_of(ax25: dict):
    """ the info field of a NET/ROM frame the routing layer takes (PID 0xCF): bytes, or None for any other frame
    (replay.ax25.frame_bytes(ax25, netrom=payload_of)) """
    got = classify(ax25)
    return got[1] if got is not None else None
