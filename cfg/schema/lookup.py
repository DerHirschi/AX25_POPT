"""
The lookup rule of the config schema (R60, KOORDINATION>CONFIG-99 plan 2), without loading every schema module:
cfg/cfg_schema.find uses it over the whole schema, a settings model over the ENTRIES of one area module
(cfg/schema/<area>.py, pure since R60: tests/test_import_allowed_pure.test_schema_prefix_pure).

    find_in(entries, 'port_cfgs.0.parm_T1')   the entry whose path is that path, else the first whose path
                                              matches with '*' for any non-empty part, else None

    validate_entry(entry, value, lang)        (ok, normalized, error) of a value for one entry: the check rules of
                                              cfg_schema.validate, which finds the entry and calls this

Pure: standard library, cfg.constant and fnc.loc_fnc only, no state.
"""
import ipaddress
import math
import re

from cfg.constant import MAX_PORTS
from fnc.loc_fnc import clean_locator, is_valid_locator

_CALL = re.compile(r'^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?\Z')
_TIME = re.compile(r'^([01][0-9]|2[0-3]):[0-5][0-9]\Z')
_HOST = re.compile(r'^[A-Za-z0-9._:\-\[\]%]*\Z')
_CTRL = re.compile(r'[\x00-\x08\x0b-\x1f\x7f]')
_TRUE = frozenset(('1', 'true', 'yes', 'on', 'ja'))
_FALSE = frozenset(('0', 'false', 'no', 'off', 'nein'))
STR_MAX = 1024          # str/path/host without max_len
TEXT_MAX = 65536        # text without max_len


def text(pair, lang: int = 1) -> str:
    """ DE (lang 0) or EN (every other language) of a (DE, EN) pair """
    if not pair:
        return ''
    return pair[0] if lang == 0 else pair[1]



def path_parts(path) -> list:
    return [part.strip() for part in str(path).strip().split('.')]


def wild_match(pattern: str, parts: list) -> bool:
    """ pattern 'port_cfgs.*.parm_T1' against the parts of a concrete path; '*' stands for one non-empty part """
    pat = pattern.split('.')
    return len(pat) == len(parts) and all(p == '*' and v != '' or p == v for p, v in zip(pat, parts))


def find_in(entries, path):
    """ schema entry of a concrete path among entries, None if none fits (same rule as cfg_schema.find) """
    parts = path_parts(path)
    key = '.'.join(parts)
    for entry in entries:
        if entry['path'] == key:
            return entry
    for entry in entries:
        if '*' in entry['path'].split('.') and wild_match(entry['path'], parts):
            return entry
    return None


# ----------------------------------------------------------------------------------------------
# validate
def _err(key, *params):
    return False, None, (key, tuple(params))


CALL_PATTERN_MAX = 10       # = core/call_pattern.MAX_LEN (DEV-UserDB, security limit)
_PATTERN_CHARS = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-*?')
_PATTERN_FIXED = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789')


def valid_call_pattern(pattern: str) -> bool:
    """ Call pattern with '*'/'?' (upper case already): A-Z 0-9 - * ?, at most CALL_PATTERN_MAX characters, at most
    one '-' with characters on both sides, at least one fixed character. Never more than
    core/call_pattern.normalize_pattern allows; that one stays the final check (cfg must not import core). """
    if not pattern or len(pattern) > CALL_PATTERN_MAX or not set(pattern) <= _PATTERN_CHARS:
        return False
    if pattern.count('-') > 1 or (('-' in pattern) and not all(pattern.split('-'))):
        return False
    return any(c in _PATTERN_FIXED for c in pattern)


def _int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and re.fullmatch(r'\s*[-+]?[0-9]+\s*', value):
        return int(value)
    return None


def _float(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
    elif isinstance(value, str):
        try:
            result = float(value.strip().replace(',', '.'))
        except ValueError:
            return None
    else:
        return None
    return result if math.isfinite(result) else None


def _check(entry: dict, typ: str, value, name: str):
    """ (ok, normalized, error) of one value of type typ (also used for list items) """
    rng = entry.get('range')
    max_len = entry.get('max_len') or 0
    if typ == 'bool':
        if isinstance(value, bool):
            return True, value, None
        if isinstance(value, int) and value in (0, 1):
            return True, bool(value), None
        word = str(value).strip().lower() if isinstance(value, str) else None
        if word in _TRUE or word in _FALSE:
            return True, word in _TRUE, None
        return _err('cfg_sch_err_bool', name)
    if typ in ('int', 'port_id'):
        if typ == 'port_id' and not rng:
            rng = (0, MAX_PORTS - 1)
        number = _int(value)
        if number is None or (rng and not rng[0] <= number <= rng[1]):
            return _err('cfg_err_number', name, *(rng or ('-', '-')))
        return True, number, None
    if typ == 'float':
        number = _float(value)
        if number is None or (rng and not rng[0] <= number <= rng[1]):
            return _err('cfg_sch_err_float', name, *(rng or ('-', '-')))
        return True, number, None
    if typ == 'choice':
        for choice, _label in entry.get('choices', ()):
            if value == choice and type(value) is type(choice):
                return True, choice, None
            if isinstance(choice, str) and isinstance(value, str) and value.strip().lower() == choice.lower():
                return True, choice, None
            if isinstance(choice, int) and not isinstance(choice, bool) and _int(value) == choice:
                return True, choice, None
        return _err('cfg_sch_err_choice', name, ', '.join(str(c) for c, _l in entry.get('choices', ())))
    if not isinstance(value, str):
        return _err('cfg_sch_err_text', name)
    if typ == 'text':
        limit = max_len or TEXT_MAX
        if '\x00' in value:
            return _err('cfg_sch_err_text', name)
        if len(value) > limit:
            return _err('cfg_sch_err_len', name, limit)
        return True, value, None
    value = value.strip()
    if _CTRL.search(value):
        return _err('cfg_sch_err_text', name)
    if typ == 'call':
        value = value.upper()
        if value and not _CALL.match(value):
            return _err('cfg_sch_err_call', name)
        return True, value, None
    if typ == 'call_pattern':
        value = value.upper()
        if not valid_call_pattern(value):
            return _err('cfg_sch_err_call_pattern', name)
        return True, value, None
    if typ == 'locator':
        if not value:
            return True, '', None
        if not is_valid_locator(value):
            return _err('cfg_err_locator')
        return True, clean_locator(value), None
    if typ == 'time':
        if not _TIME.match(value):
            return _err('cfg_sch_err_time', name)
        return True, value, None
    if typ == 'ip':
        if not value:
            return True, '', None
        try:
            return True, str(ipaddress.IPv4Address(value)), None
        except ValueError:
            return _err('cfg_sch_err_ip', name)
    if typ == 'host':
        if not _HOST.match(value) or len(value) > (max_len or 253):
            return _err('cfg_sch_err_host', name)
        return True, value, None
    limit = max_len or STR_MAX         # str, path
    if len(value) > limit:
        return _err('cfg_sch_err_len', name, limit)
    return True, value, None


def validate_entry(entry: dict, value, lang: int = 1):
    """ (ok, normalized, error) of value for one schema entry; error = (text key, params), params already in the
        language lang (the label of the field first) """
    name = text(entry['label'], lang)
    if entry['type'] != 'list':
        return _check(entry, entry['type'], value, name)
    if not isinstance(value, (list, tuple)):
        return _err('cfg_sch_err_list', name)
    max_items = entry.get('max_len') or 0
    if max_items and len(value) > max_items:
        return _err('cfg_sch_err_list_len', name, max_items)
    item_entry = dict(entry, max_len=0)
    result = []
    for item in value:
        ok, normalized, error = _check(item_entry, entry.get('item_type') or 'str', item, name)
        if not ok:
            return False, None, error
        result.append(normalized)
    return True, result, None
