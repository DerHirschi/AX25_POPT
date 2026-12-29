"""
PRIO 122 S4: UDS1 by mail - the NETX kind `udb` (doc/protokolle/bbs_netx.md 3.7; BBS>USERDB-13, SECURITY>USERDB-61).
DEV-BBS builds and reads the NETX envelope; here the bytes of the UDS1 parts.

    build_parts(hub, partner, since) -> (parts, rev_to)   raw UDS1 DATA messages, each one on its own (no p=),
                                                           uncompressed, at most RAW_MAX bytes, at most PARTS_MAX;
                                                           signed with the partner's key when there is one
    build_part(hub, partner, since)  -> bytes              the first part
    to_text(part) / from_text(text)                        7-bit Base64 in lines of 64 for the NETX block
    take_part(hub, partner, data, signed=None) -> review id (int) or an error key (str)

Receiving: the partner must be a registered, enabled sync partner and the sender of the part. Rank: a part with a
valid signature of the partner's key gets the partner's cap (W by default), an unsigned one C (as the file of
case b); DEV-BBS's `signed` (the NETX frame) must agree - signed=False is always C, the inner signature never
raises a rank. DEV-BBS checks the NETX run number before (netx_seq.json, kind udb); A signed part seen before (same base time and range) or older
than the last one of that partner is refused (MUSS 1, replay). Nothing is written without the sysop, except
"apply mail data without preview" for that partner - and only for a validly signed part (MUSS 2).
Tk-free.
"""
import base64
import binascii

from UserDB.sync import merge, uds1


def _base(call) -> str:
    return str(call or '').strip().upper().split('-', 1)[0]

RAW_MAX = 4096                  # raw part: Base64 + line ends stay under DEV-BBS's 5632 bytes (NETX PART_MAX 6 KiB)
PARTS_MAX = 8                   # per run (DEV-BBS PARTS_MAX)
LINE = 64
FUTURE_MAX_S = 86400
E_NOT_PARTNER = 'uds_not_partner'
E_FORMAT = 'uds_mail_format'
E_SIGNATURE = 'uds_signature'
E_REPLAY = 'uds_mail_replay'
E_OWN_UNKNOWN = 'uds_own_unknown'


def _fits(kind, sender, now, params, records, key) -> bool:
    return len(uds1.encode(kind, sender, now, params, records, key, compress=False)) <= RAW_MAX


def build_parts(hub, partner: str, since: int = 0):
    """ ([raw part, ...], rev_to): our delta since `since` for this partner (no echo of its own values, field A
        only in the own record, G as by the PRP sync) """
    partner = hub._norm(partner)
    own = hub._own_or_none()
    sender = own[0] if own else ''
    if not partner or not sender:
        return [], since
    records, _more, rev_to = merge.export_delta(hub.db, since, skip_origin=partner, own_calls=own)
    g_taken = hub._add_g(partner, records)
    key = hub.partners.key_bytes(partner)
    now = int(hub._clock())
    parts, start, sent_g = [], 0, set()
    while start < len(records) and len(parts) < PARTS_MAX:
        low, high = 1, len(records) - start
        while low < high:                       # largest group that fits
            mid = (low + high + 1) // 2
            if _fits('DATA', sender, now, {'r': str(rev_to)}, records[start:start + mid], key):
                low = mid
            else:
                high = mid - 1
        group = records[start:start + low]
        parts.append(uds1.encode('DATA', sender, now, {'r': str(rev_to), 'q': str(len(parts) + 1)}, group, key,
                                 compress=False))
        sent_g |= {r.call for r in group}
        start += low
    if start < len(records):                    # the rest next run: the cursor of the last whole part
        rev_to = since
    if not parts:
        parts = [uds1.encode('DATA', sender, now, {'r': str(rev_to)}, [], key, compress=False)]
    hub._g_done(partner, [t for t in g_taken if t[0] in sent_g])
    return parts, rev_to


def build_part(hub, partner: str, since: int = 0) -> bytes:
    parts, _rev = build_parts(hub, partner, since)
    return parts[0] if parts else b''


def to_text(part: bytes) -> str:
    text = base64.b64encode(bytes(part)).decode('ascii')
    return '\n'.join(text[i:i + LINE] for i in range(0, len(text), LINE))


def from_text(text) -> bytes:
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode('ascii', 'replace')
    return base64.b64decode(''.join(str(text).split()), validate=True)


def take_part(hub, partner: str, data, signed=None, seq=None, meta=None):
    """ the review id, or an error key; see the module text. From DEV-BBS (BBS>USERDB-14): signed = the NETX
        frame's signature - the rank follows it only, the inner UDS1 signature can only lower it; seq and meta
        (gen, part, marks) after its replay check (netx_seq, kind udb); 'suspicious' in marks is audited """
    partner = hub._norm(partner)
    if not partner or not hub.partners.accepts(partner):
        return E_NOT_PARTNER
    if isinstance(data, str):
        try:
            data = from_text(data)
        except (binascii.Error, ValueError):
            return E_FORMAT
    key = hub.partners.key_bytes(partner)
    try:
        msg = uds1.decode(bytes(data or b''), key=key, need_signature=key is not None)
    except uds1.UDSError as ex:
        return E_SIGNATURE if ex.reason == 'signature' else E_FORMAT
    if msg.kind != 'DATA' or _base(msg.sender) != _base(partner):
        return E_FORMAT
    if int(msg.base_ts) > int(hub._clock()) + FUTURE_MAX_S:
        return E_FORMAT             # KANN 1: a wrong clock would lock the partner out (mail_fresh) until then
    valid = bool(msg.signed and key is not None and signed is not False)
    marks = set((meta or {}).get('marks') or ()) if isinstance(meta, dict) else set()
    if 'suspicious' in marks:
        hub._audit('mail_suspicious', partner, seq=seq if isinstance(seq, int) else -1)
    if valid and not hub.state.mail_fresh(partner, int(msg.base_ts), msg.params.get('r', ''),
                                          msg.params.get('q', '')):
        hub._audit('mail_replay', partner, ts=int(msg.base_ts))
        return E_REPLAY
    cap = merge.effective_cap(hub.partners.cap(partner)) if valid else merge.FILE_CAP
    direct = valid and bool(hub.partners.get(partner).get('apply_mail_direct'))
    return hub.mail_review(partner, msg, cap, direct)
