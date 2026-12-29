"""
Large results in parts (doc/protokolle/fern_gui.md §5.3): the client's side - one result put together from its
parts. No network here: fetch(n) asks the core for part n (NetClient: POST /gui/v1/part on the control connection,
other requests in between).

    value = assemble(meta, part0, fetch, part_bytes, limit, secret)     # Broken with the reason on anything amiss

Checks (SECURITY>CORE-122 SOLL 1), all before anything is kept:
  (a) bytes <= the own limit and parts == ceil(bytes / part_bytes) of the login answer - before any buffer;
  (b) each part answer: the same transfer, exactly the n asked, the length part_bytes (the last: the rest);
  (c) base64 strictly (validate=True); more bytes than announced: broken;
  (d) secret is fixed per transfer: a part with another secret mark is broken (never a mixed result in a cache);
  at the end length and sha256, then wire.loads(text, limit).
The caller cancels the transfer on Broken (and when the result is whole: the core frees it at once).

Tk-free, standard library only (Python >= 3.8).
"""
import base64
import binascii
import hashlib

from core.ui_port import wire

CLIENT_LIMIT_MAX = 64 * 1024 * 1024     # the client never takes more, whatever the core announces
CLIENT_LIMIT = 16 * 1024 * 1024         # the default own limit
PART_BYTES_RANGE = (4 * 1024, 160 * 1024)   # base64 of a part fits one wire message with room
BROKEN = 'transfer broken'
CAP = 'parts'


class Broken(ValueError):
    """ the parts do not make the announced result """


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def check_meta(meta, part_bytes, limit) -> tuple:
    """ (id, parts, size, sha256) of a transfer announcement, or Broken (check a) """
    if not isinstance(meta, dict):
        raise Broken(f'{BROKEN}: no announcement')
    tid, parts, size, digest = meta.get('id'), meta.get('parts'), meta.get('bytes'), meta.get('sha256')
    if not isinstance(tid, str) or not 16 <= len(tid) <= 64 or not _int(parts) or not _int(size) or \
            not isinstance(digest, str) or len(digest) != 64:
        raise Broken(f'{BROKEN}: announcement malformed')
    if not _int(part_bytes) or not PART_BYTES_RANGE[0] <= part_bytes <= PART_BYTES_RANGE[1]:
        raise Broken(f'{BROKEN}: part size {part_bytes!r} of the login not usable')
    if size > min(limit, CLIENT_LIMIT_MAX):
        raise Broken(f'{BROKEN}: {size} bytes, this client takes at most {min(limit, CLIENT_LIMIT_MAX)}')
    if size < 1 or parts != -(-size // part_bytes):
        raise Broken(f'{BROKEN}: {parts} parts do not match {size} bytes')
    return tid, parts, size, digest.lower()


def _decode(data, want: int) -> bytes:
    if not isinstance(data, str):
        raise Broken(f'{BROKEN}: part without data')
    try:
        raw = base64.b64decode(data.encode('ascii'), validate=True)
    except (binascii.Error, ValueError, UnicodeEncodeError):
        raise Broken(f'{BROKEN}: part not base64') from None
    if len(raw) != want:
        raise Broken(f'{BROKEN}: part of {len(raw)} bytes, {want} announced')
    return raw


def assemble(meta, part0, fetch, part_bytes, limit=CLIENT_LIMIT, secret: bool = False, progress=None):
    """ the value of a transfer. part0: {n: 0, data} of the first answer, or None (job_done: fetched too).
    fetch(n) -> answer dict of POST part (status 200) or raises (Broken, Lost, ... - passed on);
    progress(n, of) after each part (optional) """
    tid, parts, size, digest = check_meta(meta, part_bytes, limit)
    secret = meta.get('secret') is True or bool(secret)
    buf = bytearray()
    for n in range(parts):
        want = min(part_bytes, size - n * part_bytes)
        if n == 0 and part0 is not None:
            if not isinstance(part0, dict) or part0.get('n') != 0:
                raise Broken(f'{BROKEN}: first part malformed')
            data = part0.get('data')
        else:
            got = fetch(n)
            if not isinstance(got, dict) or got.get('transfer') != tid or got.get('n') != n or \
                    got.get('of') != parts:
                raise Broken(f'{BROKEN}: answer for another part')
            if (got.get('secret') is True) != secret:
                raise Broken(f'{BROKEN}: secret mark changed')
            data = got.get('data')
        buf += _decode(data, want)
        if progress is not None:
            progress(n + 1, parts)          # PRIO 168: the load display (parts fetched, parts)
    if len(buf) != size or hashlib.sha256(bytes(buf)).hexdigest() != digest:
        raise Broken(f'{BROKEN}: checksum')
    try:
        return wire.loads(bytes(buf).decode('utf-8'), limit=size)
    except (ValueError, UnicodeDecodeError):
        raise Broken(f'{BROKEN}: no wire data') from None
