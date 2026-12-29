"""
K1 keys in a settings form (bbs_forward.md 3.23, KOORDINATION>BBS-262): the pure helpers of the dialogs that show
new keys of bbs/bbs_cfg_compat.NEW_KEYS (partner: WP / NETX dialog, box: 'Exchange / reroute ...').

A record that lacks a key shows its old value; apply() writes a key only when the sysop changed its value, so an
untouched older config keeps "missing" = "as before". A value counts only in the exact form of the key: 1 is no
True, '30' no 30 (parse() turns the text of an entry field into the number first).
"""
from bbs.bbs_cfg_compat import HOURS, NEW_KEYS, new_key

_NOT = object()


def valid(key: str, value) -> bool:
    """ value is an allowed value of key, in its exact form """
    return new_key({key: value}, key, old=_NOT) is not _NOT


def is_number(key: str) -> bool:
    values = NEW_KEYS[key]['values']
    return values == HOURS or (isinstance(values, (tuple, range)) and bool(values)
                               and all(isinstance(v, int) and not isinstance(v, bool) for v in values))


def bounds(key: str) -> tuple:
    """ (low, high) of a number key """
    values = NEW_KEYS[key]['values']
    return (1, 168) if values == HOURS else (min(values), max(values))


def parse(key: str, text):
    """ the value of an entry field: a number key gets an int (or None for a text that is none), others pass """
    if not is_number(key) or (isinstance(text, int) and not isinstance(text, bool)):
        return text
    text = str(text if text is not None else '').strip()
    return int(text) if text.isdigit() and len(text) <= 4 else None


def form_of(record, keys) -> dict:
    return {key: new_key(record if isinstance(record, dict) else {}, key) for key in keys}


def errors(form, keys) -> list:
    """ [(key, 'bbs_err_k1_range', value as text)] for a value that is not allowed (shown at the field) """
    out = []
    for key in keys:
        if key in (form or {}) and not valid(key, form[key]):
            out.append((key, 'bbs_err_k1_range' if is_number(key) else 'bbs_err_k1_value', str(form[key])[:20]))
    return out


def apply(record: dict, form, keys) -> list:
    """ writes the changed, allowed values of form into record -> the keys written (an error: nothing of it) """
    now = form_of(record, keys)
    written = []
    for key in keys:
        if key not in (form or {}):
            continue
        value = form[key]
        if valid(key, value) and (value != now[key] or type(value) is not type(now[key])):
            record[key] = value
            written.append(key)
    return written
