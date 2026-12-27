"""
Mail footer (PRIO 90, doc/protokolle/bbs_mail_fusszeile.md; interface bbs_mail_fusszeile_testschnittstelle.md).
A pure module: no Tk, no network, no DB, no config object; it reads nothing by itself. Text (str) with CR line ends.

    add_footer(body, *, cfg, ver, cs, feats, auto=False, kind, typ)  the body with exactly one block at the end
    strip_footer(body)                                               the body without its last block
    parse_footer(body)                                               {v, sw, cs, f, a} (valid fields) or None
    check_extra(text)                                                the sysop line, or '' if it is invalid
    has_7plus_code(text)                                             a line starts with go_7+. / stop_7+. (3.2)

Block (spec 2.1):  [CR] CR sep CR human CR [machine CR] [extra CR]
    sep      40 dashes
    human    '** This message is generated with PoPT <sw>'
    machine  'PoPT: v=1 sw=<sw> cs=<digit>[ f=<7N>][ a=1]'
"""
import logging
import re

from cfg.log_helpers import Throttle, log_throttled

CR = '\r'
SEP = '-' * 40
HUMAN = '** This message is generated with PoPT '
MACHINE = 'PoPT:'
FORMAT_V = 1
LINE_MAX = 79
SW_MAX = 20
FEATURES = '7N'             # spec 2.3, closed table: 7PLUS joining, FWDNEG protocol 1 (never PRP, never DIDADIT)
KEYS = ('v', 'sw', 'cs', 'f', 'a')
KIND_USER, KIND_AUTO = 'user', 'auto'
DEFAULTS = {'on': True, 'full_version': True, 'machine': True, 'bl': True, 'auto': True, 'extra': ''}

_SW = re.compile(r'^[0-9]+(\.[0-9]+){0,3}\Z')
_VALUE = re.compile(r'^[0-9A-Za-z.]+\Z')
_EXTRA_START = ('[', '{', 'r:', '***', '**', '/', '.', '#', '--', 'popt:')
_EXTRA_NOWHERE = ('$]', '{', '}', 'go_7+.', 'stop_7+.', '/ex', '***')

_log = logging.getLogger('PoPT')
THROTTLE = Throttle()


def _sw_ok(sw) -> bool:
    return isinstance(sw, str) and len(sw) <= SW_MAX and bool(_SW.match(sw))


def _printable(line: str) -> bool:
    return all(0x20 <= ord(ch) <= 0x7E for ch in line)


def check_extra(text) -> str:
    """ spec 6.4: the text if it is one harmless line, else ''. Pure, logs nothing """
    if not isinstance(text, str) or not text or len(text) > LINE_MAX or not _printable(text):
        return ''
    if text != text.strip():
        return ''
    low = text.lower()
    if low.startswith(_EXTRA_START) or any(bad in low for bad in _EXTRA_NOWHERE):
        return ''
    if set(text.replace(' ', '')) == {'-'}:
        return ''
    return text


_7PLUS_STARTS = ('go_7+.', 'stop_7+.')


def has_7plus_code(text) -> bool:
    """ spec 3.2 / E11: a line that, after leading spaces, starts with go_7+. or stop_7+. (any case); a marker in
        the middle of a line does not count. Line ends CR, LF or CRLF """
    for line in str(text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        if line.lstrip(' ').lower().startswith(_7PLUS_STARTS):
            return True
    return False


def _parse_machine(line: str):
    """ the valid fields of a machine line (2.2), or None """
    if len(line) > LINE_MAX or not _printable(line) or not line.startswith(MACHINE + ' '):
        return None
    seen, out = set(), {}
    for token in line[len(MACHINE) + 1:].split(' '):
        key, eq, value = token.partition('=')
        if not eq or not key or key in seen:
            return None                 # a broken token or a key twice: the whole line
        seen.add(key)
        if not _VALUE.match(value):
            continue                    # only this field is invalid
        if key == 'v' and value.isdigit():
            out['v'] = int(value)
        elif key == 'sw' and _sw_ok(value):
            out['sw'] = value
        elif key == 'cs' and len(value) == 1 and value.isdigit():
            out['cs'] = int(value)
        elif key == 'f':
            feats = ''.join(sorted(set(ch for ch in value if ch in FEATURES)))
            if feats:
                out['f'] = feats
        elif key == 'a' and value == '1':
            out['a'] = 1
    if not all(k in out for k in ('v', 'sw', 'cs')):
        return None
    return out


def _last_block(body):
    """ (index of the separator line, lines, fields or None) of the block at the very end, or None.
        fields None: a valid block without machine line (machine switched off) """
    if not isinstance(body, str) or not body:
        return None
    lines = body.split(CR)
    end = len(lines)
    while end and lines[end - 1] == '':
        end -= 1
    try:
        start = end - 1 - lines[:end][::-1].index(SEP)
    except ValueError:
        return None
    after = lines[start + 1:end]
    if not after or len(after) > 3 or not after[0].startswith(HUMAN) or len(after[0]) > LINE_MAX:
        return None
    sw = after[0][len(HUMAN):]
    if not _sw_ok(sw):
        return None
    fields = None
    rest = after[1:]
    if rest and rest[0].startswith(MACHINE):
        fields = _parse_machine(rest[0])
        if fields is None or fields['sw'] != sw:
            return None
        rest = rest[1:]
    if len(rest) > 1 or (rest and not check_extra(rest[0])):
        return None
    return start, lines, fields


def parse_footer(body):
    """ spec 3.4: {v, sw, cs[, f][, a]} of the last block of the body, only valid fields; None if there is none """
    found = _last_block(body)
    if found is None or found[2] is None:
        return None
    return dict(found[2])


def strip_footer(body):
    """ spec 3.3: the body without its last block (and its extra); unchanged if it does not end with one """
    found = _last_block(body)
    if found is None:
        return body
    start, lines, _fields = found
    return CR.join(lines[:start])


def _bool(cfg: dict, key: str) -> bool:
    value = cfg.get(key, DEFAULTS[key])
    return value if isinstance(value, bool) else DEFAULTS[key]


def build_block(*, cfg, ver, cs, feats, auto=False) -> str:
    """ the block lines (CR after each), '' when ver or cs cannot be written (with one throttled ERROR) """
    cfg = cfg if isinstance(cfg, dict) else {}
    if not _sw_ok(ver):
        log_throttled(_log, logging.ERROR, ('mail_footer_ver', str(ver)[:40]),
                      "Mail footer: VER %r is not of the form 1.2.3 - mails go out without footer", str(ver)[:40],
                      throttle=THROTTLE)
        return ''
    if isinstance(cs, bool) or not isinstance(cs, int) or not 0 <= cs <= 9:
        log_throttled(_log, logging.ERROR, ('mail_footer_cs', repr(cs)[:20]),
                      "Mail footer: charset digit %r invalid - mail without footer", repr(cs)[:20], throttle=THROTTLE)
        return ''
    sw = ver if _bool(cfg, 'full_version') else '.'.join(ver.split('.')[:2])
    lines = [SEP, HUMAN + sw]
    if _bool(cfg, 'machine'):
        f = ''.join(sorted(set(ch for ch in (feats or '') if ch in FEATURES)))
        lines.append(f'{MACHINE} v={FORMAT_V} sw={sw} cs={cs}' + (f' f={f}' if f else '') + (' a=1' if auto else ''))
    extra = check_extra(cfg.get('extra', ''))
    if extra:
        lines.append(extra)
    return CR.join(lines) + CR


def wanted(cfg, kind: str, typ: str) -> bool:
    """ spec 3.2 / 6.1: does a mail of this kind and type get a block at all """
    cfg = cfg if isinstance(cfg, dict) else {}
    if not _bool(cfg, 'on'):
        return False
    if str(typ).upper() == 'B' and not _bool(cfg, 'bl'):
        return False
    if kind == KIND_AUTO and not _bool(cfg, 'auto'):
        return False
    return True


def add_footer(body, *, cfg, ver, cs, feats, auto=False, kind, typ):
    """ spec 3.1 / 3.3: the body with exactly one block at the end (a block already there is replaced); the body
        unchanged when switched off for this kind/type, when the text (without its block) carries 7PLUS code
        (3.2 / E11, no log line) or when VER is of a wrong form (one ERROR line) """
    body = '' if body is None else str(body)
    if not wanted(cfg, kind, typ):
        return body
    block = build_block(cfg=cfg, ver=ver, cs=cs, feats=feats, auto=bool(auto) or kind == KIND_AUTO)
    if not block:
        return body
    base = strip_footer(body)
    if has_7plus_code(base):
        return body                 # E11: 7PLUS stays as it is, no block, no log line
    if not base:
        return block
    if base.endswith(CR + CR):
        return base + block
    if base.endswith(CR):
        return base + CR + block
    return base + CR + CR + block
