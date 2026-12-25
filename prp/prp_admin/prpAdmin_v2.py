# prp/prp_admin/prpAdmin_v2.py
"""
PRP-Admin v2: schlanke Antworten (Phase 3, ROADMAP W3–W6, R3).

Aushandlung ohne Handshake-Änderung:
    Der Client setzt im ADMIN-FLAG des Requests Bit 5 (V2) = "ich verstehe v2-Antworten".
    Ältere Server ignorieren das Bit (Sub-OP = Flag & 0x1F) und antworten wie bisher mit JSON.
    Ein v2-Server antwortet dann mit gesetztem Bit 5 im ADMIN-FLAG der Antwort, so erkennt der
    Client das Format an jeder einzelnen Antwort. Requests bleiben kompaktes JSON (klein).

v2-Antwort (nach ADMIN-FLAG und SEQ):
    CTL (1 Byte)
        Bit 0-2  Status: 0 ok, 1 error, 2 unchanged (Inhalt = Hash des Clients)
        Bit 3    MULTI: Antwort in Teilen, es folgen IDX (u16 LE) und TOTAL (u16 LE)
        Bit 4    Z: der zusammengesetzte Body ist LZHUF-komprimiert
        Bit 5-7  reserviert (0)
    [IDX TOTAL]  nur bei MULTI
    DATA         Body bzw. Teil des Bodys

Body (nach Zusammensetzen/Entpacken):
    ok:        HLEN (uvarint) + Kopf (kompaktes JSON-Objekt, ohne "status") + RAW (Binär/Text, optional)
    error:     Grund als UTF-8 (kurz)
    unchanged: leer

Hash: CRC32 über den unkomprimierten ok-Body. Schickt der Client in den Request-Argumenten
"h": <crc32> seiner zwischengespeicherten Antwort und ist der neue Body gleich, antwortet der
Server nur mit Status unchanged (3 Byte statt des ganzen Inhalts).
"""
import json
import zlib

from fnc.lzhuf import LZHUF_Comp, MAX_OUT_ADMIN, MAX_S_ADMIN

ADMIN_FLAG_V2   = 0x20

ST_OK           = 0
ST_ERROR        = 1
ST_UNCHANGED    = 2
CTL_STATUS_MASK = 0x07
CTL_MULTI       = 0x08
CTL_Z           = 0x10

PART_MIN        = 128       # kleinere Teile lohnen den Overhead nicht
PART_HDR        = 5         # CTL + IDX + TOTAL
MAX_PARTS       = 0xFFFF

ST_NAME = {ST_OK: 'ok', ST_ERROR: 'error', ST_UNCHANGED: 'unchanged'}

from .admin_const import RAW_KEY  # noqa: E402  (R62: Client: Binär-/Textanteil der Antwort im Ergebnis-dict)


# ======================================================================
# Hilfen
# ======================================================================
def uvarint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def read_uvarint(data: bytes, pos=0):
    """ -> (wert, neue_pos); ValueError bei abgeschnittenen Daten """
    shift = n = 0
    while True:
        if pos >= len(data) or shift > 28:
            raise ValueError('uvarint truncated')
        b = data[pos]
        pos += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n, pos
        shift += 7


def compact_json(obj) -> bytes:
    return json.dumps(obj, separators=(',', ':'), ensure_ascii=False, default=str).encode('utf-8')


def body_hash(body: bytes) -> int:
    return zlib.crc32(body) & 0xFFFFFFFF


# ======================================================================
# Server
# ======================================================================
def result_to_body(result: dict, raw: bytes = b''):
    """
    v1-Ergebnis-dict (mit "status"/"reason") -> (status, body)
    """
    result = dict(result or {})
    status = result.pop('status', 'ok')
    if status != 'ok':
        reason = str(result.get('reason', '') or status)
        return ST_ERROR, reason.encode('utf-8')[:400]
    result.pop('reason', None)
    hdr = compact_json(result) if result else b''
    return ST_OK, uvarint(len(hdr)) + hdr + bytes(raw or b'')


def encode_response(status: int, body: bytes, part_size: int, client_hash=None):
    """
    -> Liste der DATA-Teile (je ab CTL), mindestens einer.
       Passt der (ggf. komprimierte) Body in einen Teil, gibt es genau einen Teil ohne MULTI;
       das PRP-Frame wird dann wie bisher als Ganzes komprimiert.
    """
    if status == ST_OK and client_hash is not None and body_hash(body) == client_hash:
        return [bytes([ST_UNCHANGED])]
    part_size = max(PART_MIN, int(part_size or 0))
    if len(body) + 1 <= part_size:
        return [bytes([status]) + body]
    data, ctl = body, status
    try:
        comp = LZHUF_Comp().encode(bytes(body))
    except (ValueError, IndexError, TypeError):
        comp = b''
    if comp and len(comp) < len(body):
        data, ctl = comp, status | CTL_Z
    if len(data) + 1 <= part_size:
        return [bytes([ctl]) + data]
    step = part_size - PART_HDR
    total = (len(data) + step - 1) // step
    if total > MAX_PARTS:
        step = (len(data) + MAX_PARTS - 1) // MAX_PARTS
        total = (len(data) + step - 1) // step
    ctl |= CTL_MULTI
    return [bytes([ctl]) + i.to_bytes(2, 'little') + total.to_bytes(2, 'little') + data[i * step:(i + 1) * step]
            for i in range(total)]


# ======================================================================
# Client
# ======================================================================
def parse_part(data: bytes):
    """
    -> {'status', 'multi', 'z', 'idx', 'total', 'data'}; ValueError bei kaputtem Teil
    """
    if not data:
        raise ValueError('v2: CTL fehlt')
    ctl = data[0]
    status = ctl & CTL_STATUS_MASK
    if status not in ST_NAME:
        raise ValueError(f'v2: Status {status} unbekannt')
    part = {'status': status, 'multi': bool(ctl & CTL_MULTI), 'z': bool(ctl & CTL_Z),
            'idx': 0, 'total': 1, 'data': bytes(data[1:])}
    if part['multi']:
        if len(data) < PART_HDR:
            raise ValueError('v2: Teilkopf abgeschnitten')
        part['idx'] = int.from_bytes(data[1:3], 'little')
        part['total'] = int.from_bytes(data[3:5], 'little')
        part['data'] = bytes(data[5:])
        if not part['total'] or part['idx'] >= part['total']:
            raise ValueError('v2: Teilnummer ungültig')
    return part


def decode_body(status: int, z: bool, data: bytes):
    """
    Zusammengesetzter Body -> (ergebnis-dict wie v1, body_hash oder None)
       ok        -> Kopf-Felder + 'status': 'ok', Binäranteil unter RAW_KEY (falls vorhanden)
       error     -> {'status': 'error', 'reason': ...}
       unchanged -> {'status': 'unchanged'}
    """
    if z:
        data = LZHUF_Comp().decode(bytes(data), max_out=MAX_OUT_ADMIN, max_s=MAX_S_ADMIN)   # LzhufError = ValueError
    if status == ST_UNCHANGED:
        return {'status': 'unchanged'}, None
    if status == ST_ERROR:
        return {'status': 'error', 'reason': bytes(data).decode('utf-8', errors='replace')}, None
    hlen, pos = read_uvarint(data, 0)
    if pos + hlen > len(data):
        raise ValueError('v2: Kopf abgeschnitten')
    result = json.loads(bytes(data[pos:pos + hlen]).decode('utf-8')) if hlen else {}
    if not isinstance(result, dict):
        raise ValueError('v2: Kopf ist kein Objekt')
    raw = bytes(data[pos + hlen:])
    if raw:
        result[RAW_KEY] = raw
    result['status'] = 'ok'
    return result, body_hash(bytes(data))
