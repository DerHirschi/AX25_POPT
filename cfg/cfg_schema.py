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
    check_remote_set(...)       a remote SET of a config key (or a path in it) against the schema, for
                                the areas in REMOTE_ALLOWLIST_AREAS (remote_allowlisted)
    is_secret(path)             never shown or sent in clear text
    describe(group, lang, config)  JSON-ready list for a settings form (remote admin GUI, CFG SHOW)
    coverage(config)            settings paths with and without an entry (report)

Defaults are not part of the schema; they stay in the getNew_* factories.
SC2: the other areas add their file and their name to AREAS.
"""
import copy
import importlib
import importlib.util
import pkgutil
import re

from cfg.schema.lookup import (  # noqa: F401  (the check rules moved there, R60; the names stay here)
    CALL_PATTERN_MAX, STR_MAX, TEXT_MAX, _CALL, _CTRL, _FALSE, _HOST, _TIME, _TRUE, _check, _err, _float, _int,
    path_parts, text, valid_call_pattern, validate_entry, wild_match)
from cfg.schema import (LOCAL_FIELDS, LOCAL_ONLY_SECTIONS, REMOTE_ALLOWLIST_AREAS, RUNTIME_SECTIONS,
                        RUNTIME_SUBKEYS, is_local_field, remote_write_refused, section_of)

# Order of the areas (cfg/schema/<area>.py) in the settings tree. An area file not named here is
# found anyway and comes after these (alphabetical): an area owner never has to edit this line.
ORDER = ('general', 'gui', 'mh', 'mcast', 'db', 'web', 'ft', 'routing')

# Same rule as the config export (cfg/cfg_transfer.SECRET_KEY): a key with such a name is a secret
SECRET_KEY = re.compile(r'(^|_)(pass|passwd|password|secret|token|api_?key)($|_)', re.I)

MASK = '***'


HELPER_MODULES = frozenset(('lookup', 'aprs_bln',     # modules of cfg/schema that describe no area (R60; N128 rules)
                            'new_conn'))              # R83: the form of the connect dialog's list entries


def _area_names() -> tuple:
    """ ORDER (as far as the files exist), then every other module of cfg/schema but the helpers """
    package = importlib.import_module('cfg.schema')
    found = {name for _finder, name, is_pkg in pkgutil.iter_modules(package.__path__)
             if not is_pkg and not name.startswith('_') and name not in HELPER_MODULES}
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
    return path_parts(path)


def find(path):
    """ Schema entry of a concrete path, None if the schema does not know it. """
    key = '.'.join(_parts(path))
    entry = _BY_PATH.get(key)
    if entry is not None:
        return entry
    parts = key.split('.')
    for entry in _WILD:
        if wild_match(entry['path'], parts):     # one rule with cfg/schema/lookup.find_in (R60)
            return entry
    return None


def label(path, lang: int = 1) -> str:
    entry = find(path)
    return text(entry['label'], lang) if entry else str(path)


def validate(path, value, lang: int = 1):
    """ (ok, normalized, error). error = (text key, params) for cfg/string_tab, params already in
    the language lang (the label of the field first). Unknown path: ('cfg_sch_err_unknown', (path,)). """
    entry = find(path)
    if entry is None:
        return _err('cfg_sch_err_unknown', str(path))
    return validate_entry(entry, value, lang)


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
# remote SET with the allowlist (draft DEV-PRP/berichte/SKIZZE_FREIGABELISTE_REMOTE.md, §9; test matrix
# DEV-PRP/berichte/TESTMATRIX_FREIGABELISTE_MH.md)
_MISSING = object()


def remote_allowlisted(top_key) -> bool:
    """ True if a remote SET of this config key goes through check_remote_set """
    return section_of(top_key) in REMOTE_ALLOWLIST_AREAS


def is_runtime_path(path) -> bool:
    """ True for a runtime section, a runtime sub key (RUNTIME_SUBKEYS) or a path below one """
    parts = _parts(path)
    return parts[0] in RUNTIME_SECTIONS or (len(parts) > 1 and parts[1] in RUNTIME_SUBKEYS.get(parts[0], ()))


def _same(new, cur) -> bool:
    return cur is not _MISSING and _json_value(new) == _json_value(cur)


def _child_key(cur, key):
    """ the key of cur that a key from the remote side means (digits: also the int key of port ids) """
    if isinstance(cur, dict):
        if key in cur:
            return key
        text_key = str(key)
        if text_key.lstrip('-').isdigit() and int(text_key) in cur:
            return int(text_key)
        for k in cur:
            if str(k) == text_key:
                return k
    return key


def _remote_walk(path, new, cur, local, refused, errors):
    """ value to store at path; refused/errors get the paths of changed leaves that are not allowed.
    local: (path is below a local field, extra local field names) """
    entry = find(path)
    if entry is not None:                               # a schema leaf (a list is one leaf)
        ok, normalized, error = validate(path, new)
        if _same(new, cur):
            return cur
        if ok and cur is not _MISSING:
            ok_cur, cur_norm, _error = validate(path, cur)
            if ok_cur and _json_value(normalized) == _json_value(cur_norm):
                return cur                              # unchanged after normalization (§9.4)
        if local[0] or not remote_writable(path):
            refused.append(path)
        elif not ok:
            errors.append((path, error))
        return normalized
    if isinstance(new, dict) and (cur is _MISSING or isinstance(cur, dict)):
        result = copy.deepcopy(cur) if isinstance(cur, dict) else {}
        top = section_of(path)
        fields = LOCAL_FIELDS.get(top, frozenset()) | local[1]
        for key, value in new.items():
            sub = f'{path}.{key}'
            if '.' not in path and str(key) in RUNTIME_SUBKEYS.get(top, ()):
                continue                                # runtime data: the local value stays (A15/A16)
            k = _child_key(cur, key)
            before = cur.get(k, _MISSING) if isinstance(cur, dict) else _MISSING
            result[k] = _remote_walk(sub, value, before, (local[0] or is_local_field(str(key), fields), local[1]),
                                     refused, errors)
        return result                                   # keys the SET leaves out: kept, never deleted (§9.2)
    if not _same(new, cur):
        refused.append(path)                            # no schema entry: never stored (§9.1, A14)
    return cur


def check_remote_set(top_key, new_value, current_value, extra_local=None):
    """ A remote SET (PRP, later web) of a config key or a dotted path in it, for the areas in
    REMOTE_ALLOWLIST_AREAS. -> (allowed_value, refused_paths, errors):

    - Only changed leaves are checked; a leaf ends at the schema entry (a list is one leaf, a path into
      it is refused). Unchanged = equal after normalization by the schema type; in doubt: changed.
    - A changed leaf needs an entry with remote=True outside LOCAL_FIELDS (and extra_local, the remote
      admin's own additions); otherwise its path is refused. A key missing locally counts as changed.
    - A leaf missing in new_value keeps its local value (never deleted); runtime sub keys always keep it.
    - errors: [(path, (text key, params))] of validate for allowed leaves with a bad value.
    - refused_paths and errors never hold a value (it may be a secret). allowed_value (normalized, the
      local value for everything not changed) is None unless both lists are empty: then store it. """
    path = '.'.join(_parts(top_key))
    parts = path.split('.')
    extra = frozenset(extra_local or ())
    if remote_write_refused(path) or parts[0] in RUNTIME_SECTIONS:
        return None, [path], []
    if is_runtime_path(path):
        return copy.deepcopy(current_value), [], []     # runtime data: silently local (A15/A16)
    if any(find('.'.join(parts[:i])) is not None for i in range(2, len(parts))):
        return None, [path], []                         # below a schema leaf, e.g. a list index (A11)
    fields = LOCAL_FIELDS.get(parts[0], frozenset()) | extra
    local = any(is_local_field(part, fields) for part in parts[1:])
    refused, errors = [], []
    cur = _MISSING if current_value is None and len(parts) > 1 else current_value
    allowed = _remote_walk(path, new_value, cur, (local, extra), refused, errors)
    if refused or errors:
        return None, sorted(set(refused)), sorted(errors, key=lambda item: item[0])
    return allowed, [], []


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
           'REMOTE_ALLOWLIST_AREAS', 'check_remote_set', 'is_runtime_path', 'remote_allowlisted',
           'describe', 'find', 'get_path', 'is_secret', 'label', 'leaf_paths', 'remote_writable',
           'restart_needed', 'section_of', 'text', 'validate')
