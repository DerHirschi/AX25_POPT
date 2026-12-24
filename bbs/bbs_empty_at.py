"""
KOORDINATION>BBS-106 repair: bulletins received before the fix with an empty @BBS ('WP@', 'Z@').

The proposal that carried their distribution area (EU, WW, ...) is not stored, so the sysop names it. Nothing runs
by itself: preview() only reads, apply() changes only the mails the sysop picked and only while they still have no
@BBS. A mail the forward check had taken as local is checked again and goes into the forward queue; a held mail
keeps waiting for its release. Own local bulletins (sent from this BBS) are never offered.
"""
import re

from bbs.bbs_charset import prop_addr_ok
from cfg.logger_config import BBS_LOG

PREVIEW_KEYS = ('mid', 'bid', 'from_call', 'from_bbs', 'to_call', 'subject', 'rx_time', 'flag')
_AT_RE = re.compile(r'[A-Z0-9][A-Z0-9.#-]*')


def clean_at(to_bbs) -> str:
    """ the @BBS the sysop typed, upper case; '' if it is no valid distribution area / BBS address """
    value = str(to_bbs or '').strip().upper().lstrip('@')
    if not prop_addr_ok(value) or not _AT_RE.fullmatch(value) or '..' in value or value.endswith('.'):
        return ''
    return value


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('latin-1', 'replace')
    return '' if value is None else str(value)


def preview(db, own_call: str) -> list:
    """ [{mid, bid, from_call, from_bbs, to_call, subject, rx_time, flag}], read only """
    rows = db.bbs_in_empty_at(own_call) or []
    return [{key: (int(row[0]) if key == 'mid' else _text(val)) for key, val in zip(PREVIEW_KEYS, row)}
            for row in rows]


def apply(db, mids, to_bbs, by: str = '') -> list:
    """ set the @BBS of the picked mails -> [mid changed]. ValueError for a bad @BBS or an empty pick. """
    at = clean_at(to_bbs)
    if not at:
        raise ValueError(f'no valid @BBS: {to_bbs!r}')
    mids = sorted({int(m) for m in (mids or ())})
    if not mids:
        raise ValueError('no mail picked')
    if len(mids) > db.EMPTY_AT_MAX:
        raise ValueError(f'at most {db.EMPTY_AT_MAX} mails at once')
    changed = db.bbs_in_set_empty_at(mids, at) or []
    BBS_LOG.info(f"BBS-Repair> empty @BBS set to {at} by {by or '?'}: {len(changed)} of {len(mids)} mails "
                 f"(MSGID {', '.join(str(m) for m in changed) or '-'})")
    return changed
