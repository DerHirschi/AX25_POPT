"""
Writing mails in the message center (PRIO 86, N150; KOORDINATION>CONFIG-66, sketch DEV-GUI SKIZZE_NACHRICHTEN_CENTER
M5/F3/F4). Tk-free. Two config keys, exported with the section 'bbs':

pms_signatures
    sigs     [{'name': str, 'text': str}, ...]   at most SIG_MAX, names unique (case kept, compared without case)
    default  {CALL: {'PN': name, 'BL': name}}    the signature put in by itself; CALL '*' = every own call
                                                 without its own entry; '' = none. A name that is not in sigs
                                                 counts as ''.
pms_quote
    on         put the quote ('> ') into a reply           default on
    max_lines  quoted lines at most (bandwidth on air)     default 20, QUOTE_LINES_MIN..QUOTE_LINES_MAX
    cut_old    leave out lines that are quotes already     default on

Older configs without the keys get the factory values (merge_defaults). Readers (DEV-GUI) take
POPT_CFG.get_CFG_by_key(KEY) and may normalize again; the helpers default_signature() and quote_lines() hold the
rules so that GUI and tests share them.
"""
import re

SIG_KEY = 'pms_signatures'
QUOTE_KEY = 'pms_quote'
SIG_MAX = 20
SIG_NAME_MAX = 30
SIG_TEXT_MAX = 1000         # characters; a signature goes on air with every mail
SIG_TYPES = ('PN', 'BL')
ALL_CALLS = '*'
QUOTE_LINES_MIN, QUOTE_LINES_MAX = 1, 200
QUOTE_PREFIX = '> '
_CALL = re.compile(r'^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$')


def getNew_pms_signatures_cfg() -> dict:
    return {'sigs': [], 'default': {ALL_CALLS: {'PN': '', 'BL': ''}}}


def getNew_pms_quote_cfg() -> dict:
    return {'on': True, 'max_lines': 20, 'cut_old': True}


def _text(value, limit: int) -> str:
    if not isinstance(value, str):
        return ''
    return value.replace('\r\n', '\n').replace('\r', '\n')[:limit]


def normalize_pms_signatures_cfg(raw) -> dict:
    """ A valid copy: signatures with a name (stripped, unique without case, first one wins) and text
    (newlines '\\n', cut to SIG_TEXT_MAX), at most SIG_MAX; defaults per own call ('*' or a call, upper case,
    SSID allowed) and type, each the name of a signature or ''. Anything broken -> left out / ''. """
    ret = getNew_pms_signatures_cfg()
    if not isinstance(raw, dict):
        return ret
    names = {}
    for sig in raw.get('sigs') if isinstance(raw.get('sigs'), (list, tuple)) else ():
        if not isinstance(sig, dict) or len(ret['sigs']) >= SIG_MAX:
            continue
        name = _text(sig.get('name'), SIG_NAME_MAX * 4).strip()[:SIG_NAME_MAX]
        if not name or name.lower() in names:
            continue
        names[name.lower()] = name
        ret['sigs'].append({'name': name, 'text': _text(sig.get('text'), SIG_TEXT_MAX)})
    defaults = raw.get('default') if isinstance(raw.get('default'), dict) else {}
    for call, per_type in defaults.items():
        call = call.strip().upper() if isinstance(call, str) else ''
        if call != ALL_CALLS and not _CALL.match(call):
            continue
        per_type = per_type if isinstance(per_type, dict) else {}
        entry = {}
        for typ in SIG_TYPES:
            name = per_type.get(typ)
            entry[typ] = names.get(name.strip().lower(), '') if isinstance(name, str) else ''
        ret['default'][call] = entry
    return ret


def normalize_pms_quote_cfg(raw) -> dict:
    """ A valid copy: on/cut_old only a real bool, max_lines an int clamped to the limits; else the factory value """
    ret = getNew_pms_quote_cfg()
    if not isinstance(raw, dict):
        return ret
    for key in ('on', 'cut_old'):
        if isinstance(raw.get(key), bool):
            ret[key] = raw[key]
    lines = raw.get('max_lines')
    if isinstance(lines, int) and not isinstance(lines, bool):
        ret['max_lines'] = min(max(lines, QUOTE_LINES_MIN), QUOTE_LINES_MAX)
    return ret


def default_signature(cfg, own_call: str, typ: str) -> str:
    """ The text of the signature put in by itself for a mail of own_call and type ('PN'/'BL'), '' = none.
    Own entry of the call first (with SSID, then without), else '*'. An entry with '' for the type means none,
    it does not fall back to '*'. """
    cfg = normalize_pms_signatures_cfg(cfg)
    typ = typ.upper() if isinstance(typ, str) else ''
    if typ not in SIG_TYPES:
        return ''
    call = own_call.strip().upper() if isinstance(own_call, str) else ''
    for key in (call, call.split('-')[0], ALL_CALLS):
        if key and key in cfg['default']:
            name = cfg['default'][key][typ]
            for sig in cfg['sigs']:
                if sig['name'] == name:
                    return sig['text']
            return ''
    return ''


def quote_lines(text: str, cfg) -> list:
    """ The quote of text for a reply as lines ('> ' + line), [] with the quote off. cut_old leaves out lines that
    are quotes already ('>'); empty lines at the start and end are dropped; at most max_lines. """
    cfg = normalize_pms_quote_cfg(cfg)
    if not cfg['on'] or not isinstance(text, str):
        return []
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    if cfg['cut_old']:
        lines = [line for line in lines if not line.lstrip().startswith('>')]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return [QUOTE_PREFIX + line for line in lines[:cfg['max_lines']]]
