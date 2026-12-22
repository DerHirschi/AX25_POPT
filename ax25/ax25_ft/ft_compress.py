"""
DIDADIT compression types (spec 33.6, WinSTOP; planung/WINSTOP_ANALYSE.md point 4). Tk-free, stdlib and
fnc.lzhuf only, no new dependency.

INFO of the sender:  COMPRESS=Type1,Length1[,Type2,Length2]...   (every type we pack smaller than the file)
START of the receiver: COMPRESS=Type                              (the smallest offered type it knows)

    name    state      what
    gzip    confirmed  spec 33.6, PoPT <-> PoPT and OpenBCM; gzip level 9, mtime 0 (the same file packs to the
                       same bytes: resume)
    LZH     OPEN       spec 33.6 names 'LZH as implemented in FBB forwarding': LZHUF with the FBB ring buffer of
                       2048 bytes and the 4-byte length in front (as bbs.bbs_fnc.FBB_LZHUF). Whether WinSTOP
                       writes the length head and spells the name 'LZH' is not checked against a recording yet.
    LZMA    OPEN       WinSTOP 1.05 offers 7-Zip LZMA/PPMd; the type name and the container are unknown. Here
                       a placeholder: name 'LZMA', .xz container (stdlib lzma). PoPT <-> PoPT only until a
                       recording shows WinSTOP's name and bytes.
    PPMd    OPEN       no stdlib codec: not offered, not taken (an offer of the peer is ignored, spec 33.6).

Types marked OPEN are off by default (ft_cfg didadit_compress_types = ['gzip']): an unknown or unchecked name
must never let a file be stored wrong - the MD5 check at the end would refuse it, but the transfer would be lost.
"""
import gzip
import zlib

from fnc.lzhuf import LZHUF_Comp

try:
    import lzma
except ImportError:             # Python built without liblzma: the type is simply not there
    lzma = None

CHUNK = 64 * 1024
LZMA_MEMLIMIT = 64 << 20   # decoder memory for one LZMA stream from the peer (DEV-Security R40 SOLL-1)
LZH_MAX = 512 * 1024            # LZHUF is pure Python (about 1 s per 100 KiB): larger files are not packed/taken


class CompressError(Exception):
    """ damaged or foreign stream """


class _Lzh2048(LZHUF_Comp):
    """ LZHUF with the FBB ring buffer of 2048 bytes (same as bbs.bbs_fnc.FBB_LZHUF, not imported: no BBS in FT) """
    N = 2048
    NODE_NIL = N
    TB_SIZE = N + LZHUF_Comp.F - 1


# -- unpackers: pieces(data) -> the pieces one by one (each at most CHUNK), feed(data) -> the same as a list,
# end() -> last piece; CompressError on damage. A stream unpacker never hands out more than size + 1 bytes over all
# feeds (FT-C1, TESTWACHE: one rx block of a zip bomb must not become many MiB): it stops there, the caller sees the
# excess, a further feed or end() raises. pieces() unpacks the next piece only when the caller asks for it, so one
# packed chunk is never held unpacked as a whole (DEV-Cleanup r42 SOLL-1: gzip up to about 1:1000).

class _Bounded:
    def __init__(self, size: int):
        self._size = max(0, int(size))
        self._total = 0

    def _room(self) -> int:
        """ max_length for the next piece: up to one byte over size (so that the caller sees the excess), >= 1 """
        return max(1, min(CHUNK, self._size - self._total + 1))

    def _over(self) -> bool:
        return self._total > self._size

    def _check_open(self):
        if self._over():
            raise CompressError('unpacked data larger than SIZE')

    def _take(self, piece: bytes) -> bytes:
        self._total += len(piece)
        return piece

    def pieces(self, data: bytes):
        raise NotImplementedError

    def feed(self, data: bytes) -> list:
        return list(self.pieces(data))


class _ZlibUnpacker(_Bounded):
    def __init__(self, size: int):
        super().__init__(size)
        self._d = zlib.decompressobj(16 + zlib.MAX_WBITS)

    def pieces(self, data: bytes):
        self._check_open()
        while data and not self._over():
            if self._d.eof:
                raise CompressError('data after the end of the gzip stream')
            try:
                piece = self._take(self._d.decompress(data, self._room()))
            except zlib.error as e:
                raise CompressError(f'gzip data damaged: {e}') from e
            data = self._d.unconsumed_tail
            if piece:
                yield piece

    def end(self) -> bytes:
        self._check_open()
        try:
            tail = self._d.flush(self._room())
        except zlib.error as e:
            raise CompressError(f'gzip data damaged: {e}') from e
        if not self._d.eof or self._d.unused_data:
            raise CompressError('gzip stream incomplete')
        self._total += len(tail)
        self._check_open()
        return tail


class _LzmaUnpacker(_Bounded):
    def __init__(self, size: int):
        super().__init__(size)
        self._d = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=LZMA_MEMLIMIT)

    def pieces(self, data: bytes):
        self._check_open()
        while not self._over():
            if self._d.eof:
                if data or self._d.unused_data:
                    raise CompressError('data after the end of the LZMA stream')
                break
            try:
                piece = self._take(self._d.decompress(data, self._room()))
            except lzma.LZMAError as e:
                raise CompressError(f'LZMA data damaged: {e}') from e
            data = b''
            if piece:
                yield piece
            if self._d.needs_input:
                break

    def end(self) -> bytes:
        self._check_open()
        if not self._d.eof or self._d.unused_data:
            raise CompressError('LZMA stream incomplete')
        return b''


class _LzhUnpacker:
    """ LZHUF has no stream decoder: the packed bytes are kept (at most LZH_MAX + a little) and decoded at the end """

    def __init__(self, size: int):
        self._size = size
        self._buf = bytearray()

    def feed(self, data: bytes) -> list:
        self._buf += data
        if len(self._buf) > LZH_MAX + LZH_MAX // 8 + 16:
            raise CompressError('LZH stream too long')
        return []

    def pieces(self, data: bytes):
        return iter(self.feed(data))

    def end(self) -> bytes:
        buf = bytes(self._buf)
        if len(buf) < 4 or int.from_bytes(buf[:4], 'little') != self._size:
            raise CompressError('LZH length head differs from SIZE')
        try:
            return bytes(_Lzh2048().decode(buf))
        except (IndexError, ValueError) as e:
            raise CompressError(f'LZH data damaged: {e!r}') from e


# -- packers: raw -> packed bytes, or None when the type does not take this file

def _pack_gzip(raw: bytes):
    return gzip.compress(raw, 9, mtime=0)


def _pack_lzh(raw: bytes):
    if len(raw) > LZH_MAX:
        return None
    return bytes(_Lzh2048().encode(raw))


def _pack_lzma(raw: bytes):
    return lzma.compress(raw, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32)


# name -> (packer, unpacker factory(size), confirmed by spec and peer)
TYPES = {
    'gzip': (_pack_gzip, lambda size: _ZlibUnpacker(size), True),
    'LZH': (_pack_lzh, lambda size: _LzhUnpacker(size) if size <= LZH_MAX else None, False),
}
if lzma is not None:
    TYPES['LZMA'] = (_pack_lzma, lambda size: _LzmaUnpacker(size), False)
DEFAULT_TYPES = ('gzip',)
KNOWN_NAMES = ('gzip', 'LZH', 'LZMA')       # the settings may name these (LZMA only where lzma is built in)


def canonical(name) -> str:
    """ our spelling of a type name of the peer (case does not matter), '' if we do not know it """
    if not isinstance(name, str):
        return ''
    low = name.strip().lower()
    for known in TYPES:
        if known.lower() == low:
            return known
    return ''


def enabled_types(names) -> tuple:
    """ the usable types of a settings list, in our order; unknown names dropped """
    want = {canonical(n) for n in (names if isinstance(names, (list, tuple)) else ())}
    return tuple(n for n in TYPES if n in want)


def pack_all(raw: bytes, names) -> dict:
    """ {name: packed} of every enabled type that packs raw smaller (worker thread: LZH is slow) """
    out = {}
    if len(raw) < 128:
        return out
    for name in enabled_types(names):
        packed = TYPES[name][0](raw)
        if packed is not None and len(packed) < len(raw):
            out[name] = packed
    return out


def unpacker(name: str, size: int):
    """ an unpacker for the stream of type name that must give size bytes; None if the type can not take it """
    ent = TYPES.get(canonical(name))
    return ent[1](size) if ent else None


def parse_offers(value: str, max_pairs: int = 8) -> dict:
    """ COMPRESS line of an INFO block -> {our name: length} of the types we know (unknown names ignored) """
    offers = {}
    parts = [x.strip() for x in str(value or '').split(',')][:2 * max_pairs]
    for i in range(0, len(parts) - 1, 2):
        name = canonical(parts[i])
        length = parts[i + 1]
        if name and length.isascii() and length.isdigit() and len(length) <= 10:     # FT-C2: '²', '١٢٣'
            offers[name] = int(length)
    return offers


def choose(offers: dict, names, size: int) -> str:
    """ receiver: the smallest offered type (parse_offers) we take - enabled, smaller than the file; '' = none """
    usable = enabled_types(names)
    cands = sorted((length, name) for name, length in offers.items()
                   if name in usable and length < size and TYPES[name][1](size) is not None)
    return cands[0][1] if cands else ''
