""" PRIO 174 (KOORDINATION>BBS-218, user): the subject of a reply counts up like other boxes do -
'X' -> 'Re: X' -> 'Re^2: X' -> 'Re^3: X' ...

One function for every way of answering: the message center (gui/msgcenter/compose_model), the window
'New mail' (gui/bbs_gui/guiBBS_newMSG) and the box CLI (SR, cli/cli_frontends/cliBOX via bbs.bbs_fnc).
Pure (IMPORT_PURE): stdlib only, no state.

Rules (doc/protokolle/bbs_forward.md 3.25):
- the reply prefixes at the start are counted, any case: 'Re:' / 'AW:' count 1, 'Re^n:' / 'Re[n]:' / 'Re(n):'
  count n; stacked ones add up ('AW: Re: X' = 2). The new subject has one prefix with the sum + 1:
  'Re: ' for 1, 'Re^n: ' above. Spaces around the parts are allowed ('RE :', 'Re^ 2:').
- a leading copy mark 'CP <call>: ' stays in front, the count comes after it ('CP MD2ABC: Re^2: X').
- other prefixes (Fwd:, WG:, [RUBRIC]) belong to the text and stay.
- at most SUBJECT_MAX characters: the end of the text is cut, never the prefixes.
- bytes (a stored subject) are read as latin-1, as the BBS stores them.
"""
import re

SUBJECT_MAX = 79            # = bbs.bbs_submit.SUBJECT_MAX (the stored subject, FBB title 80 bytes with the CR)
COUNT_MAX = 9999            # a broken count never makes a subject of digits only
_CP = re.compile(r'^\s*(CP\s+[A-Z0-9][A-Z0-9/-]{0,15}\s*:\s*)', re.IGNORECASE)
_RE = re.compile(r'^\s*(?:re|aw)\s*(?:\^\s*(\d{1,6})|\[\s*(\d{1,6})\s*\]|\(\s*(\d{1,6})\s*\))?\s*:\s*',
                 re.IGNORECASE)


_CTRL = {i for i in range(32)} | {0x7F}    # = bbs.bbs_submit._CTRL (what a new subject may not hold)


def clean_subject(subject) -> str:
    """ a received subject as the base of a new one (reply, forward): a control character becomes a blank -
        a new subject with one is refused (KOORDINATION>BBS-282/289), the answer must still go """
    if isinstance(subject, (bytes, bytearray)):
        subject = bytes(subject).decode('latin-1')
    return ''.join(' ' if ord(c) in _CTRL else c for c in str(subject or ''))


def _text(subject) -> str:
    return clean_subject(subject)


def split_reply(subject) -> tuple:
    """ (copy mark 'CP <call>: ' or '', reply count, rest of the subject) """
    text = _text(subject).strip()
    cp = ''
    m = _CP.match(text)
    if m:
        cp = 'CP ' + m.group(1)[2:].strip().rstrip(':').strip().upper() + ': '
        text = text[m.end():]
    count = 0
    while True:
        m = _RE.match(text)
        if not m:
            break
        num = next((g for g in m.groups() if g is not None), None)
        count += max(1, int(num)) if num is not None else 1
        text = text[m.end():]
    return cp, min(count, COUNT_MAX), text.strip()


def reply_prefix(count: int) -> str:
    return 'Re: ' if count <= 1 else f'Re^{count}: '


def reply_subject(subject, limit: int = SUBJECT_MAX) -> str:
    """ the subject of the answer to a mail with this subject """
    cp, count, rest = split_reply(subject)
    count = min(count + 1, COUNT_MAX)
    head = cp + reply_prefix(count)
    return (head + rest[:max(0, limit - len(head))]).rstrip()
