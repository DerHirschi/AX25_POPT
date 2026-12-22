"""
Envelope of PoPT data in a mesh packet (backend neutral: Meshtastic and MeshCore).

    byte 0      MAGIC 0xF5 – never valid in UTF-8, so phone chat text is never taken for PoPT data
    byte 1      high nibble: version (1), low nibble: type
    byte 2..    body; for TYPE_AX25 the raw AX.25 frame (address, control, PID, info) without FCS

The mesh has its own CRC; no X.25 FCS is added. Types 2..4 are reserved for the datagram transport
(phase 3). A frame that does not fit into one mesh packet is refused (no fragmentation in phase 1),
counted and logged (throttled warning). PacLen of each backend is max_info_len(0, payload) or less, so own
frames without digis always fit (config.FIXED_PORT_PARAMS, MESHCORE_FIXED_PORT_PARAMS).
"""
MAGIC = 0xF5
VERSION = 1
HEADER_LEN = 2

TYPE_AX25 = 1
TYPE_DATAGRAM = 2       # reserved (phase 3)
TYPE_ACK = 3            # reserved (phase 3)
TYPE_FRAGMENT = 4       # reserved (phase 3)
KNOWN_TYPES = (TYPE_AX25,)

MESHTASTIC_MAX_PAYLOAD = 233    # Data.payload of a Meshtastic packet (DATA_PAYLOAD_LEN)

AX25_ADDR_LEN = 7
AX25_MIN_FRAME = 2 * AX25_ADDR_LEN + 1      # destination, source, control
AX25_MAX_DIGIS = 8

# result kinds of classify()
KIND_POPT = 'popt'          # our envelope, known version/type
KIND_POPT_UNKNOWN = 'popt_unknown'      # our magic, newer version or unknown type: ignore quietly
KIND_TEXT = 'text'          # valid UTF-8 without our magic (phone chat)
KIND_FOREIGN = 'foreign'    # anything else (binary data of other applications, garbage)


class MeshCodecError(ValueError):
    pass


def encode_ax25(frame: bytes, max_payload: int = MESHTASTIC_MAX_PAYLOAD) -> bytes:
    """ Raw AX.25 frame -> mesh payload. MeshCodecError if it is too short or does not fit. """
    frame = bytes(frame)
    if len(frame) < AX25_MIN_FRAME:
        raise MeshCodecError(f'AX.25 frame too short ({len(frame)} bytes)')
    if HEADER_LEN + len(frame) > max_payload:
        raise MeshCodecError(f'AX.25 frame too long for one mesh packet ({len(frame)} > '
                             f'{max_payload - HEADER_LEN} bytes)')
    return bytes((MAGIC, (VERSION << 4) | TYPE_AX25)) + frame


def classify(payload: bytes) -> tuple:
    """ (kind, type, body). body is the AX.25 frame for KIND_POPT/TYPE_AX25, the payload otherwise. """
    payload = bytes(payload or b'')
    if len(payload) >= HEADER_LEN and payload[0] == MAGIC:
        version, ptype = payload[1] >> 4, payload[1] & 0x0F
        if version != VERSION or ptype not in KNOWN_TYPES:
            return KIND_POPT_UNKNOWN, ptype, payload
        body = payload[HEADER_LEN:]
        if ptype == TYPE_AX25 and len(body) < AX25_MIN_FRAME:
            return KIND_FOREIGN, 0, payload
        return KIND_POPT, ptype, body
    if payload:
        try:
            payload.decode('utf-8')
        except UnicodeDecodeError:
            return KIND_FOREIGN, 0, payload
        return KIND_TEXT, 0, payload
    return KIND_FOREIGN, 0, payload


def ax25_digi_count(frame: bytes) -> int:
    """ Number of digipeater addresses of a raw frame (address extension bit), -1 if malformed. """
    frame = bytes(frame)
    for index in range(AX25_MAX_DIGIS + 2):
        pos = (index + 1) * AX25_ADDR_LEN - 1
        if pos >= len(frame):
            return -1
        if frame[pos] & 0x01:
            return index - 1 if index >= 1 else -1
    return -1


def max_info_len(digi_count: int, max_payload: int = MESHTASTIC_MAX_PAYLOAD) -> int:
    """ Largest info field of a UI/I frame with digi_count digis that fits into one mesh packet. """
    digi_count = max(0, min(AX25_MAX_DIGIS, int(digi_count)))
    return max(0, max_payload - HEADER_LEN - (2 + digi_count) * AX25_ADDR_LEN - 2)     # control + PID


def split_utf8(text: str, max_bytes: int) -> list:
    """ Text -> UTF-8 chunks of at most max_bytes, never splitting a character; prefers a line end, then a
    space as cut (in the second half of the chunk). """
    data = str(text or '').encode('utf-8')
    if max_bytes < 4:
        raise ValueError('max_bytes must be >= 4')
    chunks = []
    while data:
        if len(data) <= max_bytes:
            chunks.append(data)
            break
        cut = max_bytes
        while cut > 0 and (data[cut] & 0xC0) == 0x80:      # continuation byte: step back
            cut -= 1
        space = data.rfind(b'\n', 0, cut + 1)
        if space < max_bytes // 2:
            space = data.rfind(b' ', 0, cut + 1)
        if space >= max_bytes // 2:
            chunks.append(data[:space])
            data = data[space + 1:]
        else:
            chunks.append(data[:cut])
            data = data[cut:]
    return [chunk for chunk in chunks if chunk]
