"""
Central config schema, collecting module (PRIO 17 P1, step SC1; draft
DEV-Config/berichte/ENTWURF_KONFIG_SCHEMA.md). Tk-free, Python >= 3.8.

Every area describes its parameters in cfg/schema/<area>.py (ENTRIES, GROUPS, built with
cfg.schema.P); this module collects them and answers for one concrete path:

    find(path)                  the entry ('*' in an entry matches one port id or station call)
    validate(path, value, lang) (ok, normalized value, error) - error: (text key, params) for
                                cfg/string_tab (prefix cfg_err_ / cfg_sch_err_), None if ok
    remote_writable(path)       may the remote admin (PRP, later web) write it? Only entries with
                                remote=True, outside LOCAL_ONLY_SECTIONS, never a secret
    is_secret(path)             never shown or sent in clear text
    describe(group, lang, config)  JSON-ready list for a settings form (remote admin GUI, CFG SHOW)
    coverage(config)            settings paths with and without an entry (report)

Defaults are not part of the schema; they stay in the getNew_* factories.
SC2: the other areas add their file and their name to AREAS.
"""
import importlib
import importlib.util
import ipaddress
import math
import pkgutil
import re

from cfg.constant import MAX_PORTS
from cfg.schema import LOCAL_ONLY_SECTIONS, remote_write_refused, section_of
from fnc.loc_fnc import clean_locator, is_valid_locator

# Order of the areas (cfg/schema/<area>.py) in the settings tree. An area file not named here is
# found anyway and comes after these (alphabetical): an area owner never has to edit this line.
ORDER = ('general', 'gui', 'mh', 'mcast', 'db', 'web', 'ft', 'routing')

# Same rule as the config export (cfg/cfg_transfer.SECRET_KEY): a key with such a name is a secret
SECRET_KEY = re.compile(r'(^|_)(pass|passwd|password|secret|token|api_?key)($|_)', re.I)

MASK = '***'
_CALL = re.compile(r'^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$')
_TIME = re.compile(r'^([01][0-9]|2[0-3]):[0-5][0-9]$')
_HOST = re.compile(r'^[A-Za-z0-9._:\-\[\]%]*$')
_CTRL = re.compile(r'[\x00-\x08\x0b-\x1f\x7f]')
_TRUE = frozenset(('1', 'true', 'yes', 'on', 'ja'))
_FALSE = frozenset(('0', 'false', 'no', 'off', 'nein'))
STR_MAX = 1024          # str/path/host without max_len
TEXT_MAX = 65536        # text without max_len


def _area_names() -> tuple:
    """ ORDER (as far as the files exist), then every other module of cfg/schema """
    package = importlib.import_module('cfg.schema')
    found = {name for _finder, name, is_pkg in pkgutil.iter_modules(package.__path__)
             if not is_pkg and not name.startswith('_')}
    found.update(name for name in ORDER if importlib.util.find_spec('cfg.schema.' + name) is not None)
    return tuple(name for name in ORDER if name in found) + tuple(sorted(found - set(ORDER)))


AREAS = _area_names()


def _collect():
    groups, entries, seen = {}, [], {}
    for area in AREAS:
        module = importlib.import_module('cfg.schema.' + area)
        for name, label in getattr(module, 'GROUPS', {}).items():
            if name in groups and tuple(groups[name]) != tuple(label):
                raise ValueError(f'schema group {name}: two different labels ({area})')
            groups[name] = tuple(label)
        for entry in module.ENTRIES:
            path = entry['path']
            if path in seen:
                raise ValueError(f'schema path {path} twice ({seen[path]}, {area})')
            seen[path] = area
            entries.append(dict(entry, area=area))
    return groups, tuple(entries)


GROUPS, SCHEMA = _collect()
_BY_PATH = {entry['path']: entry for entry in SCHEMA}
_WILD = tuple(entry for entry in SCHEMA if '*' in entry['path'].split('.'))


def _parts(path) -> list:
    return [part.strip() for part in str(path).strip().split('.')]


def find(path):
    """ Schema entry of a concrete path, None if the schema does not know it. """
    key = '.'.join(_parts(path))
    entry = _BY_PATH.get(key)
    if entry is not None:
        return entry
    parts = key.split('.')
    for entry in _WILD:
        pattern = entry['path'].split('.')
        if len(pattern) == len(parts) and all(p == '*' and v != '' or p == v for p, v in zip(pattern, parts)):
            return entry
    return None


def text(pair, lang: int = 1) -> str:
    """ DE (lang 0) or EN (every other language) of a (DE, EN) pair """
    if not pair:
        return ''
    return pair[0] if lang == 0 else pair[1]


def label(path, lang: int = 1) -> str:
    entry = find(path)
    return text(entry['label'], lang) if entry else str(path)


# ----------------------------------------------------------------------------------------------
# validate
def _err(key, *params):
    return False, None, (key, tuple(params))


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


def validate(path, value, lang: int = 1):
    """ (ok, normalized, error). error = (text key, params) for cfg/string_tab, params already in
    the language lang (the label of the field first). Unknown path: ('cfg_sch_err_unknown', (path,)). """
    entry = find(path)
    if entry is None:
        return _err('cfg_sch_err_unknown', str(path))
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


# ----------------------------------------------------------------------------------------------
# flags
def is_secret(path) -> bool:
    entry = find(path)
    if entry is not None and entry['secret']:
        return True
    return bool(SECRET_KEY.search(_parts(path)[-1]))


def remote_writable(path) -> bool:
    """ True only for a schema entry with remote=True outside the local only sections. Paths the
    schema does not know are read only for a remote admin (draft, question 1). """
    entry = find(path)
    return bool(entry and entry['remote'] and not entry['secret'] and not is_secret(path)
                and not remote_write_refused(path))


def restart_needed(path) -> bool:
    entry = find(path)
    return bool(entry and entry['restart'])


# ----------------------------------------------------------------------------------------------
# describe / coverage
def get_path(config: dict, path):
    """ (found, value) of a dotted path in a config dict (dict keys; digits also as int keys) """
    value = config
    for part in _parts(path):
        if not isinstance(value, dict):
            return False, None
        if part in value:
            value = value[part]
        elif part.lstrip('-').isdigit() and int(part) in value:
            value = value[int(part)]
        else:
            return False, None
    return True, value


def _json_value(value):
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def describe(group: str = '', lang: int = 1, config: dict = None, sub_groups: bool = True) -> list:
    """ JSON-ready field list for a form: every entry of group ('' = all; sub_groups: also
    'group.x'), with the current value from config (secrets masked, MASK if set, '' if empty).
    Entries with '*' have no value here (the caller describes one port/station). """
    result = []
    for entry in SCHEMA:
        g = entry['group']
        if group and g != group and not (sub_groups and g.startswith(group + '.')):
            continue
        item = {
            'path': entry['path'], 'group': g, 'group_label': text(GROUPS.get(g), lang),
            'label': text(entry['label'], lang), 'help': text(entry['help'], lang),
            'type': entry['type'], 'range': list(entry['range']) if entry['range'] else None,
            'unit': entry['unit'], 'max_len': entry['max_len'],
            'choices': [[_json_value(c), text(lbl, lang)] for c, lbl in entry['choices']],
            'item_type': entry['item_type'], 'secret': is_secret(entry['path']),
            'remote': remote_writable(entry['path']), 'restart': entry['restart'],
            'protect': entry['protect'],
        }
        if config is not None and '*' not in entry['path'].split('.'):
            found, value = get_path(config, entry['path'])
            if item['secret']:
                value = MASK if found and value else ''
            item['value'] = _json_value(value) if found else None
        result.append(item)
    return result


def leaf_paths(config: dict, skip=()) -> list:
    """ Setting paths of a config: 'section' for plain values, 'section.key' inside a section dict.
    Deeper dicts count as one setting; port/station tables are not walked (SC2). """
    paths = []
    for section, value in config.items():
        if section in skip:
            continue
        if isinstance(value, dict) and value and all(isinstance(k, str) for k in value):
            paths.extend(f'{section}.{key}' for key in value)
        else:
            paths.append(str(section))
    return sorted(paths)


def coverage(config: dict, skip=()) -> tuple:
    """ (covered, missing): setting paths of config with / without a schema entry (or an entry
    below them, e.g. 'web.bbs.port' covers 'web.bbs'). """
    covered, missing = [], []
    prefixes = {'.'.join(entry['path'].split('.')[:n]) for entry in SCHEMA
                for n in range(1, len(entry['path'].split('.')) + 1)}
    for path in leaf_paths(config, skip):
        (covered if path in prefixes or find(path) else missing).append(path)
    return covered, missing


__all__ = ('AREAS', 'GROUPS', 'SCHEMA', 'LOCAL_ONLY_SECTIONS', 'MASK', 'SECRET_KEY', 'coverage',
           'describe', 'find', 'get_path', 'is_secret', 'label', 'leaf_paths', 'remote_writable',
           'restart_needed', 'section_of', 'text', 'validate')
