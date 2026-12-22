"""
Test oracle for the online compression SP //COMP and TOP #HUF#, written only from the clean-room description
DEV-Koordination/berichte/COMP_REINRAUM.md (sections 2.3-2.7, 3.3-3.6). Not product code: the tests compare the
codec of DEV-FileTransfer with this. Table: 258 entries (0-255 bytes, 256 END, 257 RAW), each 16-bit left
aligned value + length, from section 2.6 (prefix free, Kraft sum 1, checked by test_proto_comp).
"""
_TAB = 'ab2cfaa84f9fc4fab3cfab1cfaafcfaaecfaad4faab4ff340aaaa4f7d64faadcff4007aa94f9ff4f9fd4f7d74fab44fab34fab24fab14fab04faaf4faae4fab60eab0cfaaccfaabcfaaacfaa9cfaa8cfc00033a809abc0a0060b7d40cab5ce0000cab58e7c0093c8097d00b0010c120077a007b80063200722007f60083d0089e009bd8097c80900809aa009bd0099f00903008ab78dab68d3c009300090020b7d50c38007780079c007fe00724006bc0080200801008f10080040b31008f2008340071c0071e007be007aba0b3e0071400636007f3809f080920008fc0089f80a9e809ab90c3b809ab80cab54e3a50dab50ea00051800698006700054000304006ac006f8006600043a00afd00828005b000680004b4006100077d20ce000590005e800508005f7008a80077d809f300a7e007ab48e3a48dab4ce3a60c9ffcf9fecf210089fdcf9fccff00097d7cf7d6cf3a40eab40fab38fab30fab28fab20fab18fab70dab10fab08fab00faaf8faaf0f3b009aae8faae0faad8faad0fab64e7d30caac8faac0faab8faab0faaa8faaa0faa98faa90faa88faa80f9ff8f9ff0f9fe8f9fe0f9fd8f9fd0f9fc8f9fc0f7d78f7d70f3a58d7d68f7d60fab46fab42fab3efab3afab36fab32fab2efab2afab26fab22fab1efab1afab16fab12fab0efab0afab06fab02faafefaafafaaf6faaf2faaeefaaeafaae6faae2faadefaadafaad6faad2faacefaacafaac6faac2faabefaabafaab6faab2faaaefaaaafaaa6faaa2faa9ef3a70caa9afaa96faa92f30809aa8efaa8afaa86faa82f9ffef9ffaf9ff6f9ff2f9feef9feaf9fe6f9fe2f9fdef9fdaf9fd6f9fd2f9fcef9fcaf9fc6f9fc2f7d7ef7d7af7d76f7d72f7d6ef7d6af7d66f7d62f3a46f3a44faac4f9fe4f'
CODES = [(int(_TAB[i:i + 4], 16) >> (16 - int(_TAB[i + 4], 16)), int(_TAB[i + 4], 16)) for i in range(0, len(_TAB), 5)]
END, RAW = 256, 257
_DECODE = {(n, v): sym for sym, (v, n) in enumerate(CODES)}
MAX_LEN = 15


def _bits(symbols):
    acc = nbits = 0
    for s in symbols:
        v, n = CODES[s]
        acc = (acc << n) | v
        nbits += n
    pad = (-nbits) % 8
    return (acc << pad).to_bytes((nbits + pad) // 8, 'big') if nbits else b''


# ------------------------------------------------------------------ SP (2.3, 2.7): one frame, no state
def sp_pack(text: bytes) -> bytes:
    text = bytes(text)
    n = len(text)
    if n == 0:
        return b''
    if n > 255:
        raise ValueError('SP: at most 255 bytes per frame')
    body = _bits(text)
    if 1 + len(body) < n:
        return bytes([n - 1]) + body
    return b'\xff' + text


def sp_unpack(frame: bytes):
    """ the text of a frame, None if it is no valid SP frame (the caller then takes it unchanged) """
    frame = bytes(frame)
    if len(frame) < 2 or len(frame) > 256:
        return None
    if frame[0] == 0xFF:
        return frame[1:]
    want = frame[0] + 1
    out = bytearray()
    acc = n = 0
    pos = 1
    total_bits = (len(frame) - 1) * 8
    used = 0
    while len(out) < want:
        if used >= total_bits:
            return None
        byte = frame[1 + used // 8]
        bit = (byte >> (7 - used % 8)) & 1
        used += 1
        acc, n = (acc << 1) | bit, n + 1
        sym = _DECODE.get((n, acc))
        if sym is not None:
            if sym >= 256:
                return None
            out.append(sym)
            acc = n = 0
        elif n > MAX_LEN:
            return None
    rest = total_bits - used
    if rest >= 8:
        return None
    if rest:
        last = frame[-1]
        if last & ((1 << rest) - 1):
            return None
    return bytes(out)


# ------------------------------------------------------------------ TOP (3.3, 3.6)
def top_pack(text: bytes) -> bytes:
    text = bytes(text)
    if len(text) > 255:
        raise ValueError('TOP: at most 255 bytes per unit')
    comp = _bits(list(text) + [END])
    if len(comp) <= len(text):
        return comp
    return _bits([RAW]) + bytes([len(text)]) + text


class TopDecoder:
    """ stream decoder with state over frames (3.6); a length byte 0 means 'no raw bytes' (recommendation) """

    def __init__(self):
        self.mode = 'bits'
        self.acc = self.n = 0
        self.left = 0

    def feed(self, data: bytes) -> bytes:
        out = bytearray()
        for byte in bytes(data):
            if self.mode == 'len':
                self.left = byte
                self.mode = 'raw' if byte else 'bits'
                continue
            if self.mode == 'raw':
                out.append(byte)
                self.left -= 1
                if not self.left:
                    self.mode = 'bits'
                continue
            for i in range(8):
                self.acc, self.n = (self.acc << 1) | ((byte >> (7 - i)) & 1), self.n + 1
                sym = _DECODE.get((self.n, self.acc))
                if sym is None:
                    continue
                self.acc = self.n = 0
                if sym < 256:
                    out.append(sym)
                    continue
                if sym == RAW:
                    self.mode = 'len'
                break                       # END or RAW: the rest of this byte is padding
        return bytes(out)
