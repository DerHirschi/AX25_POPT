"""
Charset rules for BBS subjects (B0.11 / decision B3 (a), O18). No imports, usable by core, CLI and GUI.

Storage: a received subject is kept as latin-1 decoded str, i.e. every byte maps 1:1 to one char.
         Nothing is dropped any more (was: ASCII 'ignore'), and encoding it again gives the bytes the
         sender wrote. Own subjects are plain str.
Forward: subject_to_bytes() gives the original bytes back; own chars outside latin-1 become '?'.
Display: display_text() guesses the charset of the bytes:
         valid UTF-8 -> UTF-8, bytes 0x80-0x9F (no printable latin-1) -> CP437, else latin-1.
         (corpus 2026-12: texts are mixed ASCII/UTF-8/CP437/latin-1 depending on the origin box)
"""

SUBJECT_MAX_BIN = 80    # title length in the binary (FA) header, FBB spec


def subject_from_bytes(raw) -> str:
    """ Received subject bytes -> stored str (lossless). """
    if isinstance(raw, str):
        return raw
    return bytes(raw or b'').decode('latin-1')


def subject_to_bytes(subject) -> bytes:
    """ Stored subject -> bytes for the forward (lossless for received subjects). """
    if isinstance(subject, (bytes, bytearray)):
        return bytes(subject)
    return str(subject or '').encode('latin-1', 'replace')


PROP_ADDR_MAX = 40          # as bbs_submit.ADDRESS_MAX (what a local user may type)


def prop_addr_ok(value, empty=False) -> bool:
    """ Address field of a partner's proposal (sender, receiver, BBS): printable ASCII without space, at most
        PROP_ADDR_MAX (TESTWACHE>BBS-3: control bytes would reach the L/LL list of every user and our own
        proposals). Looser than the local rules on purpose: foreign boxes may use other call forms. """
    value = str(value or '')
    if not value:
        return empty
    return len(value) <= PROP_ADDR_MAX and all('!' <= ch <= '~' for ch in value)


BID_MAX = 12                # FBB, W0RLI, pms_fwd_q.BID VARCHAR(12)


def prop_bid_ok(value, empty=False) -> bool:
    """ BID/MID of a partner's proposal (FBB field 5, W0RLI $BID), SECURITY>BBS-17: at most BID_MAX, no space,
        no control byte (C0, DEL, C1). Printable latin-1 stays allowed: such BIDs travel in the net (B0,
        test_bbs_b0_fixes high byte BID) and FBB takes them; refusing them would refuse those mails for good.
        Shown with display_addr ('?'). """
    value = str(value or '')
    if not value:
        return empty
    return len(value) <= BID_MAX and all('!' <= ch <= '~' or '\xa0' <= ch <= '\xff' for ch in value)


def display_addr(value) -> str:
    """ Stored address field (call, BBS) for a list: everything but printable ASCII becomes '?' (old rows from
        before prop_addr_ok, TESTWACHE>BBS-3) """
    return ''.join(ch if ' ' <= ch <= '~' else '?' for ch in str(value if value is not None else ''))


def display_text(value) -> str:
    """ Stored subject (or raw bytes) -> text for the user. """
    if isinstance(value, str):
        if any(ord(c) > 0xFF for c in value):
            # own text, real unicode
            return value
        raw = value.encode('latin-1')
    elif isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    else:
        return str(value)
    if not any(b > 0x7F for b in raw):
        return raw.decode('ascii')
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        pass
    if any(0x80 <= b <= 0x9F for b in raw):
        return raw.decode('cp437')
    return raw.decode('latin-1')
