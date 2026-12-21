"""
    PoPT - AX25 L2
    XID information field (AX.25 2.2, 4.3.3.7 and fig. 4.5/4.6; ISO 8885), codec only (PLAN_PROTOKOLL P2).
    Nothing sends or answers XID yet; that is P4.

    Layout: FI 0x82, GI 0x80, GL (2 octets, high octet first), then PI/PL/PV sets in ascending PI order.

    Bit fields (PI 2 classes of procedures, PI 3 HDLC optional functions): spec bit n is bit (n % 8) of
    PV octet (n // 8), first octet sent first. This gives the spec example for PI 3, '86 A8 02'
    (SREJ/REJ, extended address, modulo 128, TEST, 16-bit FCS, synchronous TX), and matches Dire Wolf
    (xid.c: 0x2100 for ABM + half duplex, written high octet first). The spec example for PI 2, '00 20',
    is a known erratum (no ABM bit, octets swapped); Dire Wolf sends '21 00', so does PoPT.
    Numeric fields (PI 6/8/9/10): unsigned, high octet first; PI 6 counts bits (N1 * 8).
"""
from ax25.ax25Error import logger

XID_FI = 0x82       # format identifier: general purpose XID information
XID_GI = 0x80       # group identifier: parameter negotiation

PI_CLASSES = 0x02           # classes of procedures (2 octets)
PI_OPTIONAL = 0x03          # HDLC optional functions (3 octets)
PI_I_FIELD_LEN_RX = 0x06    # max I field length RX, in bits
PI_WINDOW_RX = 0x08         # window size k RX, 0..127
PI_T1 = 0x09                # wait for ack T1, ms
PI_RETRIES = 0x0A           # retries N2

# PI 2 bits
CLS_ABM = 0
CLS_HALF_DUPLEX = 5
CLS_FULL_DUPLEX = 6
# PI 3 bits
OPT_REJ = 1
OPT_SREJ = 2
OPT_EXT_ADDR = 7
OPT_MOD8 = 10
OPT_MOD128 = 11
OPT_TEST = 13
OPT_FCS16 = 15
OPT_SYNC_TX = 17
OPT_MULTI_SREJ = 21


def bits_to_pv(bits, n_octets: int) -> bytes:
    """ spec bit numbers -> PV octets (bit n in octet n // 8, value 1 << (n % 8)) """
    out = bytearray(n_octets)
    for bit in bits:
        if not 0 <= bit < 8 * n_octets:
            raise ValueError(f'bit {bit} outside {n_octets} octets')
        out[bit // 8] |= 1 << (bit % 8)
    return bytes(out)


def pv_to_bits(pv: bytes) -> set:
    return {i * 8 + b for i, octet in enumerate(bytes(pv)) for b in range(8) if octet & (1 << b)}


def _num_pv(value: int, min_octets: int) -> bytes:
    value = int(value)
    if value < 0:
        raise ValueError(f'negative value {value}')
    n = max(min_octets, (value.bit_length() + 7) // 8)
    return value.to_bytes(n, 'big')


def encode_xid_info(half_duplex=True, rej=True, srej=False, multi_srej=False, modulo=8,
                    n1_rx=None, k_rx=None, t1_ms=None, n2=None) -> bytes:
    """
    XID information field. PI 2 and PI 3 are always sent (like Dire Wolf); PI 6/8/9/10 only when given.
    n1_rx in octets (sent as bits), k_rx 1..127, t1_ms in ms, n2 retries.
    Defaults as the spec: half duplex, modulo 8. REJ and SREJ both off is not allowed (4.3.3.7).
    """
    if not (rej or srej):
        raise ValueError('REJ and SREJ both off is not allowed')
    if modulo not in (8, 128):
        raise ValueError(f'modulo {modulo}')
    params = bytearray()
    cls = {CLS_ABM, CLS_HALF_DUPLEX if half_duplex else CLS_FULL_DUPLEX}
    params += bytes([PI_CLASSES, 2]) + bits_to_pv(cls, 2)
    opt = {OPT_EXT_ADDR, OPT_TEST, OPT_FCS16, OPT_SYNC_TX, OPT_MOD128 if modulo == 128 else OPT_MOD8}
    if rej:
        opt.add(OPT_REJ)
    if srej:
        opt.add(OPT_SREJ)
    if multi_srej:
        opt.add(OPT_MULTI_SREJ)
    params += bytes([PI_OPTIONAL, 3]) + bits_to_pv(opt, 3)
    for pi, value, min_octets in ((PI_I_FIELD_LEN_RX, None if n1_rx is None else int(n1_rx) * 8, 2),
                                  (PI_WINDOW_RX, k_rx, 1),
                                  (PI_T1, t1_ms, 2),
                                  (PI_RETRIES, n2, 1)):
        if value is None:
            continue
        if pi == PI_WINDOW_RX and not 0 <= int(value) <= 127:
            raise ValueError(f'window {value}')
        pv = _num_pv(value, min_octets)
        params += bytes([pi, len(pv)]) + pv
    return bytes([XID_FI, XID_GI]) + len(params).to_bytes(2, 'big') + bytes(params)


def decode_xid_info(info: bytes):
    """
    Inverse of encode_xid_info(). Returns a dict with only the parameters present
    (half_duplex, full_duplex, rej, srej, multi_srej, modulo, n1_rx [octets], k_rx, t1_ms, n2; unknown PIs
    under 'unknown' {pi: pv}), {} for an empty field (all defaults), or None if the field is malformed
    (wrong FI/GI, lengths do not add up). Never raises: the bytes come from the air.
    """
    try:
        info = bytes(info)
        if not info:
            return {}
        if len(info) < 4 or info[0] != XID_FI or info[1] != XID_GI:
            return None
        group_len = int.from_bytes(info[2:4], 'big')
        params = info[4:4 + group_len]
        if len(params) != group_len:
            return None
        out = {}
        i = 0
        while i < len(params):
            if i + 2 > len(params):
                return None
            pi, pl = params[i], params[i + 1]
            pv = params[i + 2:i + 2 + pl]
            if len(pv) != pl:
                return None
            i += 2 + pl
            if not pl:
                continue        # PL 0: parameter keeps its default
            if pi == PI_CLASSES:
                bits = pv_to_bits(pv)
                out.update(half_duplex=CLS_HALF_DUPLEX in bits, full_duplex=CLS_FULL_DUPLEX in bits)
            elif pi == PI_OPTIONAL:
                bits = pv_to_bits(pv)
                out.update(rej=OPT_REJ in bits, srej=OPT_SREJ in bits, multi_srej=OPT_MULTI_SREJ in bits)
                if OPT_MOD128 in bits:
                    out['modulo'] = 128
                elif OPT_MOD8 in bits:
                    out['modulo'] = 8
            elif pi == PI_I_FIELD_LEN_RX:
                out['n1_rx'] = int.from_bytes(pv, 'big') // 8
            elif pi == PI_WINDOW_RX:
                out['k_rx'] = int.from_bytes(pv, 'big') & 0x7F
            elif pi == PI_T1:
                out['t1_ms'] = int.from_bytes(pv, 'big')
            elif pi == PI_RETRIES:
                out['n2'] = int.from_bytes(pv, 'big')
            else:
                out.setdefault('unknown', {})[pi] = pv
        return out
    except Exception as ex:     # noqa: never break the RX path
        logger.debug(f'XID info: {ex}')
    return None


def describe_xid(info: bytes) -> str:
    """ one monitor line for an XID info field (PLAN_PROTOKOLL P4 open point): 'XID mod 128, k 32, N1 256,
        T1 3000 ms, N2 10, REJ, half duplex'; never raises """
    values = decode_xid_info(info)
    if values is None:
        return f'XID <invalid field> {len(bytes(info or b""))} Bytes'
    if not values:
        return 'XID (no parameters: defaults)'
    parts = []
    if 'modulo' in values:
        parts.append(f"mod {values['modulo']}")
    for key, label in (('k_rx', 'k'), ('n1_rx', 'N1'), ('t1_ms', 'T1'), ('n2', 'N2')):
        if key in values:
            parts.append(f"{label} {values[key]}{' ms' if key == 't1_ms' else ''}")
    if 'rej' in values:
        parts.append(' '.join(name for name, on in (('REJ', values['rej']), ('SREJ', values['srej']),
                                                    ('multi-SREJ', values['multi_srej'])) if on) or 'no REJ')
    if 'half_duplex' in values:
        parts.append('full duplex' if values.get('full_duplex') else 'half duplex')
    if values.get('unknown'):
        parts.append('PI ' + ','.join(str(pi) for pi in sorted(values['unknown'])) + ' unknown')
    return 'XID ' + ', '.join(parts)
