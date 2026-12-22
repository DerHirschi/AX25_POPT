"""
Codec of the online compression: SP //COMP (per frame) and TOP #HUF# (a stream), one static Huffman table.

Format after berichte/COMP_REINRAUM.md (clean-room description, 2026-12-22); the spec is doc/protokolle/comp.md.
Both formats use the same prefix-free, complete table of 258 code words (3..15 bits): 0..255 are the bytes,
256 = END and 257 = RAW (TOP only; for SP they are invalid). Bits are written from bit 7 of an output byte down,
the first bit of a code word first; the last byte is filled up with 0 bits.

SP, one AX.25 info frame with n plain bytes (1..255):
    packed  [n-1] [bits]          only when 1 + len(bits) < n
    raw     [0xFF] [n bytes]
  Receiving is strict (length, no byte left over, pad bits 0, no END/RAW); a frame that fails is plain text.
TOP, a unit of n plain bytes (0..255):
    packed  [bits of the bytes + END, padded]      when it is not longer than n
    raw     9F E4 [n] [n bytes]                     (9F E4 = RAW padded)
  Receiving is a decoder with state across frames (bits / length byte / raw bytes); every bit sequence decodes.

Data from the peer: nothing here raises on any input, work is linear in the input, the bit buffer stays below
24 bits. Own choices where the description leaves it open (DEV-Koordination 2026-12-22): a raw TOP unit has at
most PACLEN-3 plain bytes, a length byte 0 means 'no raw bytes', a frame that gives 0 characters gives b''.
fill_frame (COMP-FILL): one whole unit per frame with as many plain bytes (up to 255) as fit packed in PACLEN, the
form LinKT sends itself (COMP_REINRAUM.md 2.3, 3.3, 3.5); a unit never runs over a frame boundary.
"""

END = 256
RAW = 257
SP_RAW = 0xFF
TOP_RAW = b'\x9f\xe4'
SP_MAX = 255                # plain bytes per SP frame
TOP_MAX = 255               # plain bytes per TOP unit (length byte)

# code word of each value, first sent bit left (COMP_REINRAUM.md 2.6)
CODES = (
    '101010110010110', '101010101000010', '100111111100010', '101010110011110', '101010110001110', '101010101111110',
    '101010101110110', '101010101101010', '101010101011010', '1111001101', '101010101010010', '011111010110010',
    '101010101101110', '1111010', '101010101001010', '100111111111010', '100111111101010', '011111010111010',
    '101010110100010', '101010110011010', '101010110010010', '101010110001010', '101010110000010', '101010101111010',
    '101010101110010', '10101011011000', '101010110000110', '101010101100110', '101010101011110', '101010101010110',
    '101010101001110', '101010101000110', '110', '001110101', '1010101111', '00000000011',
    '011111010100', '10101011010111', '000000000000', '10101011010110', '011111000', '001111001',
    '01111101000', '000000000001', '0001001', '0111101', '101110', '0011001',
    '0010001', '11110110', '00111101', '100111100', '101111011', '011111001',
    '000000001', '101010100', '101111010', '100111110', '00000011', '1010101101111',
    '1010101101101', '001111000', '001100000', '00000000001', '011111010101', '0011100',
    '0111100', '1001110', '1111111', '001001', '10111100', '00000010',
    '00000001', '11110001', '00000000010', '00110001', '11110010', '0011010',
    '0001110', '0001111', '1011111', '10101011101', '0011111', '000101',
    '0011011', '111100111', '111100001', '00100000', '11111100', '1001111110',
    '100111101', '101010111001', '001110111', '101010111000', '10101011010101', '0011101001010',
    '10101011010100', '10100', '000110', '100110', '01110', '010',
    '000001', '101011', '111110', '0110', '0011101000', '11111101',
    '00101', '101100', '1000', '101101', '0001000', '011111010010',
    '11100', '10010', '11101', '00001', '11110111', '1010100',
    '011111011', '1111001100', '0111111', '10101011010010', '0011101001001', '10101011010011',
    '001110100110', '100111111111110', '100111111110110', '00100001', '100111111101110', '100111111100110',
    '111100000', '011111010111110', '011111010110110', '00111010010000', '101010110100000', '101010110011100',
    '101010110011000', '101010110010100', '101010110010000', '101010110001100', '1010101101110', '101010110001000',
    '101010110000100', '101010110000000', '101010101111100', '101010101111000', '001110110', '101010101110100',
    '101010101110000', '101010101101100', '101010101101000', '10101011011001', '011111010011', '101010101100100',
    '101010101100000', '101010101011100', '101010101011000', '101010101010100', '101010101010000', '101010101001100',
    '101010101001000', '101010101000100', '101010101000000', '100111111111100', '100111111111000', '100111111110100',
    '100111111110000', '100111111101100', '100111111101000', '100111111100100', '100111111100000', '011111010111100',
    '011111010111000', '0011101001011', '011111010110100', '011111010110000', '101010110100011', '101010110100001',
    '101010110011111', '101010110011101', '101010110011011', '101010110011001', '101010110010111', '101010110010101',
    '101010110010011', '101010110010001', '101010110001111', '101010110001101', '101010110001011', '101010110001001',
    '101010110000111', '101010110000101', '101010110000011', '101010110000001', '101010101111111', '101010101111101',
    '101010101111011', '101010101111001', '101010101110111', '101010101110101', '101010101110011', '101010101110001',
    '101010101101111', '101010101101101', '101010101101011', '101010101101001', '101010101100111', '101010101100101',
    '101010101100011', '101010101100001', '101010101011111', '101010101011101', '101010101011011', '101010101011001',
    '101010101010111', '101010101010101', '101010101010011', '101010101010001', '101010101001111', '001110100111',
    '101010101001101', '101010101001011', '101010101001001', '001100001', '101010101000111', '101010101000101',
    '101010101000011', '101010101000001', '100111111111111', '100111111111101', '100111111111011', '100111111111001',
    '100111111110111', '100111111110101', '100111111110011', '100111111110001', '100111111101111', '100111111101101',
    '100111111101011', '100111111101001', '100111111100111', '100111111100101', '100111111100011', '100111111100001',
    '011111010111111', '011111010111101', '011111010111011', '011111010111001', '011111010110111', '011111010110101',
    '011111010110011', '011111010110001', '001110100100011', '001110100100010', '101010101100010', '100111111110010',)

_BITS = tuple((int(c, 2), len(c)) for c in CODES)
_DECODE = {(len(c), int(c, 2)): v for v, c in enumerate(CODES)}
_MAX_LEN = max(len(c) for c in CODES)
_MIN_LEN = min(len(c) for c in CODES)


def _pack_bits(data: bytes, end: bool) -> bytes:
    acc = nbits = 0
    out = bytearray()
    for v in data:
        code, n = _BITS[v]
        acc = (acc << n) | code
        nbits += n
        while nbits >= 8:
            nbits -= 8
            out.append((acc >> nbits) & 0xFF)
        acc &= (1 << nbits) - 1
    if end:
        code, n = _BITS[END]
        acc = (acc << n) | code
        nbits += n
        while nbits >= 8:
            nbits -= 8
            out.append((acc >> nbits) & 0xFF)
        acc &= (1 << nbits) - 1
    if nbits:
        out.append((acc << (8 - nbits)) & 0xFF)
    return bytes(out)


def _symbol(acc: int, nbits: int):
    """ (value, length) of the code word at the start of the nbits bits in acc, None if none is complete yet """
    for n in range(_MIN_LEN, min(nbits, _MAX_LEN) + 1):
        v = _DECODE.get((n, acc >> (nbits - n)))
        if v is not None:
            return v, n
    return None


# -- SP //COMP

def sp_pack(data: bytes) -> bytes:
    """ one frame of 1..255 plain bytes -> the frame to send (b'' for no data) """
    data = bytes(data)
    if not data:
        return b''
    if len(data) > SP_MAX:
        raise ValueError(f'SP: at most {SP_MAX} bytes per frame')
    bits = _pack_bits(data, end=False)
    if 1 + len(bits) < len(data):
        return bytes((len(data) - 1,)) + bits
    return bytes((SP_RAW,)) + data


def sp_unpack(frame: bytes):
    """ plain text of a received frame, None if it is no valid //COMP frame (then it is taken as it is) """
    frame = bytes(frame)
    if not 2 <= len(frame) <= SP_MAX + 1:
        return None
    if frame[0] == SP_RAW:
        return frame[1:]
    want = frame[0] + 1
    out = bytearray()
    acc = nbits = 0
    pos = 1
    while len(out) < want:
        sym = _symbol(acc, nbits)
        if sym is None:
            if pos >= len(frame):
                return None                         # the bytes are not enough
            acc = (acc << 8) | frame[pos]
            nbits += 8
            pos += 1
            continue
        v, n = sym
        if v >= END:
            return None                             # END/RAW are no SP code words
        out.append(v)
        nbits -= n
        acc &= (1 << nbits) - 1
    if pos < len(frame) or nbits >= 8 or acc:
        return None                                 # a byte left over, or pad bits not 0
    return bytes(out)


SP_PACLEN_MIN = 2           # head byte + 1 plain byte
TOP_PACLEN_MIN = 4          # 9F E4 + length + 1 plain byte


def sp_frames(data: bytes, paclen: int) -> list:
    """ the frames for data: plain pieces of min(PACLEN-1, 255) bytes, each packed on its own; PACLEN >= 2 """
    if int(paclen) < SP_PACLEN_MIN:
        raise ValueError(f'PACLEN {paclen} too small for //COMP (at least {SP_PACLEN_MIN})')
    step = min(int(paclen) - 1, SP_MAX)
    data = bytes(data)
    return [sp_pack(data[i:i + step]) for i in range(0, len(data), step)]


def _fit(data: bytes, room_bits: int, limit: int) -> int:
    """ the largest n <= limit whose code words take at most room_bits bits (the Huffman length only: it grows
        with n, so the first n that does not fit ends the scan; PLAN-PROTOKOLL>FILETRANSFER-5 SOLL 3) """
    used = n = 0
    for v in bytes(data[:limit]):
        used += _BITS[v][1]
        if used > room_bits:
            break
        n += 1
    return n


def fill_frame(family: str, data: bytes, paclen: int):
    """ (info field, n): one whole unit (TOP) / frame (SP) from the first n bytes of data, as many as fit packed in
        PACLEN, whole info field counted (SP with its head byte, TOP with END, RAW and its length byte). The packed or
        raw decision is made after the length is chosen, as in sp_pack / top_pack; a raw unit takes at most PACLEN-1
        (SP) or PACLEN-3 (TOP) bytes. data must not be empty; PACLEN at least SP_PACLEN_MIN / TOP_PACLEN_MIN. """
    data = bytes(data)
    paclen = int(paclen)
    if family == 'sp':
        n = _fit(data, (paclen - 1) * 8, SP_MAX)
        frame = sp_pack(data[:n]) if n else b''
        if frame and len(frame) <= n:   # packed (raw is n+1 long): fits by the choice of n
            return frame, n
        n = min(len(data), paclen - 1, SP_MAX)  # raw (8 bit data, or not even one code word fits): as today
        return sp_pack(data[:n]), n
    n = _fit(data, paclen * 8 - _BITS[END][1], TOP_MAX)
    frame = top_pack(data[:n]) if n else b''
    if frame and len(frame) <= n:   # packed (raw is n+3 long): fits by the choice of n
        return frame, n
    n = min(len(data), paclen - 3, TOP_MAX)
    return top_pack(data[:n]), n


# -- TOP #HUF#

def top_pack(data: bytes) -> bytes:
    """ one unit of 0..255 plain bytes -> its bytes (packed with END, or RAW + length + data) """
    data = bytes(data)
    if len(data) > TOP_MAX:
        raise ValueError(f'TOP: at most {TOP_MAX} bytes per unit')
    bits = _pack_bits(data, end=True)
    if len(bits) <= len(data):
        return bits
    return TOP_RAW + bytes((len(data),)) + data


def top_frames(data: bytes, paclen: int) -> list:
    """ one unit per frame, at most PACLEN-3 plain bytes, so that the raw form fits too; PACLEN >= 4 """
    if int(paclen) < TOP_PACLEN_MIN:
        raise ValueError(f'PACLEN {paclen} too small for #HUF# (at least {TOP_PACLEN_MIN})')
    step = min(int(paclen) - 3, TOP_MAX)
    data = bytes(data)
    return [top_pack(data[i:i + step]) for i in range(0, len(data), step)]


class TopDecoder:
    """ the receiving side of TOP; keeps its state across frames """
    _BITS, _LEN, _RAWDATA = range(3)

    def __init__(self):
        self.reset()

    def reset(self):
        self._mode = self._BITS
        self._acc = 0
        self._nbits = 0
        self._left = 0

    def feed(self, frame: bytes) -> bytes:
        out = bytearray()
        for b in bytes(frame):
            if self._mode == self._LEN:
                self._left = b
                self._mode = self._RAWDATA if b else self._BITS     # length 0: no raw bytes
                continue
            if self._mode == self._RAWDATA:
                out.append(b)
                self._left -= 1
                if not self._left:
                    self._mode = self._BITS
                continue
            self._acc = (self._acc << 8) | b
            self._nbits += 8
            while True:
                sym = _symbol(self._acc, self._nbits)
                if sym is None:
                    break
                v, n = sym
                self._nbits -= n
                self._acc &= (1 << self._nbits) - 1
                if v < END:
                    out.append(v)
                    continue
                self._acc = self._nbits = 0                         # END / RAW: the rest is padding
                if v == RAW:
                    self._mode = self._LEN
                break
        return bytes(out)
