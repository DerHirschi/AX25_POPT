"""
PRIO 17 P1a: what the remote config editor shows for a config path, Tk-free.

The texts, units, ranges and choices come from the central config schema (cfg/schema, cfg/cfg_schema.py,
DEV-Config): the same labels as the local settings, no own table. Paths the schema does not know keep their
variable name ("further settings, expert view").

lock_reason(path) predicts what the remote station refuses (the same rules as the server in
prpAdminMod_config: local only sections and fields, RUN_COMMAND, runtime data, allowlist areas). The server
stays the authority: this only keeps the GUI from offering a field it will refuse.
"""
from cfg import cfg_schema
from cfg.string_tab_config import STR_TABLE_CONFIG
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import (
    _LOCAL_ONLY_FIELDS, _is_field, allowlist_areas, below_schema_leaf, protected_cfg_reason, stat_text_target)

EXPERT_GROUP = ''           # group of the fields without a schema entry

FLAG_LIVE    = 'live'
FLAG_RESTART = 'restart'
FLAG_LOCKED  = 'locked'

LOCK_LOCAL   = 'local'      # sections/fields set locally only (files, devices, network, rights ...)
LOCK_RUNTIME = 'runtime'    # runtime data, not a setting
LOCK_ALLOW   = 'allowlist'  # area with an allowlist (REMOTE_ALLOWLIST_AREAS), field not released
LOCK_LIST    = 'list'       # allowlist area: only the whole list can be set, not one item


def _parts(path) -> list:
    return [p for p in str(path).split('.') if p != '']


def entry(path):
    """ the schema entry of a concrete path or None """
    try:
        return cfg_schema.find(path)
    except (TypeError, ValueError):
        return None


def lock_reason(path) -> str:
    """ '' if the remote station takes a SET of this path, else LOCK_* (prediction, see module doc) """
    parts = _parts(path)
    if not parts:
        return LOCK_LOCAL
    if stat_text_target('.'.join(parts)) is not None:
        return ''                   # B3: the five station texts of stat_cfgs (the server checks the station)
    if protected_cfg_reason('.'.join(parts)):
        return LOCK_LOCAL
    fields = _LOCAL_ONLY_FIELDS.get(parts[0])
    if fields and any(_is_field(p, fields) for p in parts[1:]):
        return LOCK_LOCAL
    if cfg_schema.is_runtime_path('.'.join(parts)):
        return LOCK_RUNTIME
    if parts[0] in allowlist_areas():
        if below_schema_leaf('.'.join(parts)):
            return LOCK_LIST
        if not cfg_schema.remote_writable('.'.join(parts)):
            return LOCK_ALLOW
    return ''


def info(path, lang: int = 1) -> dict:
    """ {path, name, label, help, unit, type, range, choices [(value, text)], restart, secret, known, group,
    group_label, lock} - label = variable name if the schema does not know the path """
    e = entry(path)
    name = _parts(path)[-1] if _parts(path) else str(path)
    result = {'path': str(path), 'name': name, 'known': e is not None, 'lock': lock_reason(path),
              'secret': cfg_schema.is_secret(path)}
    if e is None:
        result.update(label=name, help='', unit='', type='', range=None, choices=[], restart=False,
                      group=EXPERT_GROUP, group_label='')
        return result
    result.update(label=cfg_schema.text(e['label'], lang), help=cfg_schema.text(e['help'], lang),
                  unit=e['unit'] or '', type=e['type'], range=tuple(e['range']) if e['range'] else None,
                  choices=[(c, cfg_schema.text(lbl, lang)) for c, lbl in e['choices']],
                  restart=bool(e['restart']), group=e['group'],
                  group_label=cfg_schema.text(cfg_schema.GROUPS.get(e['group']), lang))
    return result


def tip_text(fi: dict, lock_text: str = '') -> str:
    """ tooltip: help, range with unit, variable name; the lock reason first """
    lines = [lock_text] if lock_text else []
    if fi.get('help'):
        lines.append(fi['help'])
    rng = fi.get('range')
    if rng:
        unit = f" {fi['unit']}" if fi.get('unit') else ''
        lines.append(f'{rng[0]} … {rng[1]}{unit}')
    lines.append(fi['path'])
    return '\n'.join(lines)


def error_text(error, lang: int = 1) -> str:
    """ (text key, params) of cfg_schema.validate -> text in the language (DE 0, else EN and others) """
    try:
        key, params = error
        texts = STR_TABLE_CONFIG.get(key)
        if texts:
            idx = lang if 0 <= lang < len(texts) and texts[lang] else 1
            return texts[idx].format(*params)
        return f'{key}: {", ".join(map(str, params))}'
    except (TypeError, ValueError, IndexError, KeyError):
        return str(error)


def check(path, value, original, lang: int = 1):
    """ -> (ok, value to send, error text). A path the schema knows is checked against its type and range;
    the value keeps the type of the original (tuple stays tuple). Unknown paths: taken as they are. """
    e = entry(path)
    if e is None:
        return True, value, ''
    ok, normalized, error = cfg_schema.validate(path, value, lang)
    if not ok:
        return False, None, error_text(error, lang)
    if isinstance(original, tuple) and isinstance(normalized, list):
        normalized = tuple(normalized)
    if isinstance(original, bool) or isinstance(normalized, bool):
        return True, normalized, ''
    if isinstance(original, int) and isinstance(normalized, float) and normalized.is_integer():
        normalized = int(normalized)
    return True, normalized, ''


def section_label(top_key, lang: int = 1) -> str:
    """ label of a top level config key: the root group of its schema entries, '' if none """
    groups = []
    for e in cfg_schema.SCHEMA:
        if e['path'].split('.')[0] == top_key:
            groups.append(e['group'].split('.')[0])
    if not groups:
        return ''
    root = max(set(groups), key=groups.count)
    return cfg_schema.text(cfg_schema.GROUPS.get(root), lang)


def order_keys(base, keys, lang: int = 1):
    """ -> [(group_label, [key, ...]), ...] for the plain values of one dict: schema groups in schema order
    first, the keys without an entry last under EXPERT_GROUP (label ''), each by name """
    order = {e['path']: i for i, e in enumerate(cfg_schema.SCHEMA)}
    known, unknown = {}, []
    for key in keys:
        path = f'{base}.{key}' if base else str(key)
        fi = info(path, lang)
        if fi['known']:
            e = entry(path)
            known.setdefault(fi['group_label'], []).append((order.get(e['path'], 10 ** 6), str(key), key))
        else:
            unknown.append(key)
    result = [(label, [k for _i, _n, k in sorted(items)])
              for label, items in sorted(known.items(), key=lambda kv: min(i for i, _n, _k in kv[1]))]
    if unknown:
        result.append((EXPERT_GROUP, sorted(unknown, key=str)))
    return result


def _show(value, unit='') -> str:
    if isinstance(value, bool):
        return '✓' if value else '–'
    if isinstance(value, (list, tuple)):
        text = ', '.join(map(str, value))
    elif value is None:
        text = ''
    else:
        text = str(value)
    if len(text) > 80:
        text = text[:77] + '…'
    return f'{text} {unit}'.strip() if unit and text else text


def diff_rows(changes: dict, original_of, lang: int = 1) -> list:
    """ before sending: [{path, label, before, after, flag}] - flag FLAG_LIVE / FLAG_RESTART / FLAG_LOCKED.
    original_of(path) -> value of the remote station. Secrets are never shown. """
    rows = []
    for path in sorted(changes):
        fi = info(path, lang)
        if fi['secret']:
            before, after = '********', '********'
        else:
            before, after = _show(original_of(path), fi['unit']), _show(changes[path], fi['unit'])
        flag = FLAG_LOCKED if fi['lock'] else (FLAG_RESTART if fi['restart'] else FLAG_LIVE)
        label = fi['label'] if fi['label'] == fi['name'] else f"{fi['label']} ({fi['name']})"
        rows.append({'path': path, 'label': label, 'before': before, 'after': after, 'flag': flag})
    return rows


__all__ = ('EXPERT_GROUP', 'FLAG_LIVE', 'FLAG_RESTART', 'FLAG_LOCKED', 'LOCK_LOCAL', 'LOCK_RUNTIME',
           'LOCK_ALLOW', 'LOCK_LIST', 'check', 'diff_rows', 'entry', 'error_text', 'info', 'lock_reason',
           'order_keys', 'section_label', 'tip_text')


def mask_paths(top_key, item, changes: dict, original_of, lang: int = 1, deny=()) -> tuple:
    """ PRIO 17 P1b: changes of a settings mask (e.g. port_cfgs, port 3) -> editor changes.
    changes {key: new value}; original_of(path) -> the other station's value.
    -> ({path: checked value}, [(path, reason)] refused). Refused: locked fields (LOCK_*), secrets (never sent
    from a mask: they are shown masked), keys in deny (fields the form does not show remotely, e.g. local
    device matters) and values the schema check rejects. Nothing refused is sent. """
    deny_paths = {f'{top_key}.{item}.{key}' for key in deny}
    return mask_check({f'{top_key}.{item}.{key}': value for key, value in changes.items()}, original_of, lang,
                      deny_paths)


def mask_check(changes: dict, original_of, lang: int = 1, deny=()) -> tuple:
    """ P1b: {config path: new value} of a settings form -> ({path: checked value}, [(path, reason)] refused).
    The same rules as mask_paths; deny holds full paths. """
    paths, refused = {}, []
    for path in sorted(changes):
        reason = LOCK_LOCAL if path in deny else lock_reason(path)
        if reason:
            refused.append((path, reason))
            continue
        if cfg_schema.is_secret(path):
            refused.append((path, 'secret'))
            continue
        ok, checked, error = check(path, changes[path], original_of(path), lang)
        if not ok:
            refused.append((path, error or 'invalid'))
            continue
        paths[path] = checked
    return paths, refused
