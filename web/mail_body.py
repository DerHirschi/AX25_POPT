"""
Text of a stored mail for the reading pane (U5 (a), BBS>WEB-11), display only - the DB stays as it is.

Mails stored before F1 (3b290bd8) without a blank line after the R: lines have their whole text in the
'header' column and an empty 'msg'. Copy of bbs.bbs_fnc.display_body (DEV-BBS, d4fdf0cd, feature/bbs-rework),
which is not in this base yet; same rule, same split (bbs.bbs_fnc.split_fwd_message). Once the base has it,
this module only re-exports it.
"""
from bbs.bbs_constant import CR, LF, STAMP
from bbs.bbs_fnc import split_fwd_message


def _as_bytes(value) -> bytes:
    if value is None:
        return b''
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    return str(value).encode('latin-1', 'replace')


def display_body(header, msg, subject=None) -> bytes:
    """ msg if it has text; else the header without title, R: lines, From:/To: block and leading blank lines,
    lines ended by CR. Line 0 counts as the title only if it is not an R: line and, when the subject is given,
    equals it. """
    msg = _as_bytes(msg)
    if msg.strip():
        return msg
    header = _as_bytes(header).replace(CR + LF, CR).replace(LF, CR)
    if not header.strip():
        return msg
    lines = header.split(CR)
    title = _as_bytes(subject).strip() if subject is not None else None
    if lines[0].startswith(STAMP) or (title is not None and lines[0].strip() != title):
        header = CR + header                # no title line: an empty one keeps the text
    return split_fwd_message(header, CR)['body'].rstrip(CR)
