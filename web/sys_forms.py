"""
System-Web W2 (PRIO 100, berichte/SKIZZE_SYSWEB_P100.md §4 "Einstellungen: Formulare aus dem Schema", §5 W2;
KOORDINATION §12 3: Web first, then Security, BBS, the rest): settings forms built from the config schema
(cfg/cfg_schema.describe) - the fields, their labels, help, types and ranges come from there; the values come
through the facade (READ = cfg.get, redacted for the network: '***' for secrets and addresses), a change goes back
as cfg.patch of only the changed paths with the version read (base_version: a change by someone else meanwhile
refuses, nothing is written; WEB>CORE-20/21, CORE-158). A mark '***' is never sent back (SECURITY>WEB-80/87).

    form_fields(name, area_value)    -> [field] for the page (secrets never: '***' if set)
    check(name, area_value, changes) -> ({path: normalized value}, None) | (None, (status, key, path))
    patch_changes(name, checked)     -> {path below the area: value} for cfg.patch (never a mark '***')
The command itself (cfg.patch, sys_bridge.FORM_COMMAND) is sent in web/sys_bridge, not here.

Rules of a form (fail closed, checked here before the facade, which checks again with net_admin):
- only paths of the form's schema group; at most CHANGES_MAX per save;
- each value through cfg_schema.validate (type, range, choices; normalized);
- a secret is never changed here (no reveal in System-Web; '***' stays '***' = unchanged, CORE-135);
- a value the facade sent redacted ('***': an address without TLS) is not changed either - its old value is not
  known here;
- FIELD_RULES of the form: 'off' a switch only True -> False, 'down' a number only smaller, 'fixed' never;
  'free' as the schema allows. A field without a rule is 'fixed'. The web area: every field of the System-Web
  and BBS-Web listener only narrower (SECURITY>WEB question of W2b: until Security says otherwise).
Tk-free, standard library only (Python >= 3.8).
"""
import copy

READ = 'cfg.get'            # the facade query of an area, redacted for the net (CORE-158, WEB>CORE-20); one place
REDACTED = '***'            # core/ui_port/leaks.REDACTED, cfg_port: '***' sent back = unchanged
CHANGES_MAX = 64            # changed fields of one save

_LIMITS = ('max_conn', 'max_conn_ip', 'head_timeout', 'body_timeout', 'keepalive', 'max_head', 'max_body',
           'idle_minutes', 'abs_hours')
_SWITCHES = {'sys': ('enabled', 'allow_plain', 'behind_proxy'),     # sys_actions: never here (SECURITY>WEB-79)
             'bbs': ('enabled', 'allow_plain', 'behind_proxy', 'reg_radio', 'reg_approve', 'aprs_map', 'converse',
                     'send', 'send_bulletins')}


def _web_rules() -> dict:
    rules = {}
    for sub in ('sys', 'bbs'):
        for key in _LIMITS:
            rules[f'web.{sub}.{key}'] = 'down'
        for key in _SWITCHES[sub]:
            rules[f'web.{sub}.{key}'] = 'off'
    rules['web.bbs.map_max_age_min'] = 'down'
    return rules        # host, port, allowed_hosts, tls_cert, tls_key, map_tiles: fixed


# name -> (config area, schema group, title, {path: rule})
FORMS = {
    'web': ('web', 'web', 'Web', _web_rules()),
}


def get_path(value, path_parts):
    for part in path_parts:
        if not isinstance(value, dict) or part not in value:
            return False, None
        value = value[part]
    return True, value


def _parts(name, path):
    """ the keys below the area of a schema path 'web.sys.port' -> ('sys', 'port'); None if not of this form """
    area = FORMS[name][0]
    parts = str(path).split('.')
    if len(parts) < 2 or parts[0] != area or '*' in parts:
        return None
    return tuple(parts[1:])


def _schema(name, lang):
    """ the schema fields of the form in language lang: DE, EN from the schema, the other 9 from
    cfg/string_tab_web_schema_tr (R78 B7; the English text is the key there) """
    from cfg import cfg_schema
    from cfg.string_tab_web_schema_tr import from_en
    items = cfg_schema.describe(FORMS[name][1], 0 if lang == 0 else 1)
    if isinstance(lang, int) and lang >= 2:
        for item in items:
            for key in ('label', 'help', 'group_label'):
                item[key] = from_en(item[key], lang)
            item['choices'] = [[value, from_en(label, lang)] for value, label in item['choices']]
    return items


def form_fields(name: str, area_value, lang: int = 0) -> list:
    """ the fields of form name with the values of area_value (the facade's redacted area). A secret: '***' if
    set, '' if empty - never its value. rule: what the page may do with it """
    rules = FORMS[name][3]
    out = []
    for item in _schema(name, lang):
        parts = _parts(name, item['path'])
        if parts is None:
            continue
        found, value = get_path(area_value, parts)
        if item['secret']:
            value = REDACTED if found and value not in ('', None) else ''
        rule = 'fixed' if item['secret'] else rules.get(item['path'], 'fixed')
        redacted = value == REDACTED
        out.append({
            'path': item['path'], 'group': item['group'], 'group_label': item['group_label'],
            'label': item['label'], 'help': item['help'], 'type': item['type'], 'range': item['range'],
            'unit': item['unit'], 'choices': item['choices'], 'restart': item['restart'],
            'value': _plain(value) if found else None, 'rule': 'fixed' if redacted else rule, 'redacted': redacted,
        })
    return out


def _plain(value):
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    return str(value)


def _allowed(rule: str, old, new) -> bool:
    if rule == 'free':
        return True
    if rule == 'off':
        return new is False
    if rule == 'down':
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)     # noqa: E731
        return num(old) and num(new) and new <= old
    return False


def check(name: str, area_value, changes, lang: int = 0):
    """ ({path: normalized value} of the real changes, None) or (None, (status, key, path)) - nothing half: one
    refused change refuses all """
    if name not in FORMS or not isinstance(area_value, dict):
        return None, (404, 'form', '')
    if not isinstance(changes, dict) or not changes or len(changes) > CHANGES_MAX:
        return None, (400, 'changes', '')
    from cfg import cfg_schema
    rules = FORMS[name][3]
    known = {item['path']: item for item in _schema(name, lang)}
    out = {}
    for path, value in changes.items():
        item = known.get(path) if isinstance(path, str) else None
        parts = _parts(name, path) if item is not None else None
        if parts is None:
            return None, (400, 'path', str(path)[:64])
        found, old = get_path(area_value, parts)
        if item['secret'] or not found or old == REDACTED:
            return None, (403, 'rule', path)
        try:
            ok, norm, _err = cfg_schema.validate(path, value, lang)
        except Exception:       # noqa: BLE001 - a value the schema cannot check is refused
            ok, norm = False, None
        if not ok:
            return None, (400, 'value', path)
        if norm == old:
            continue
        if not _allowed(rules.get(path, 'fixed'), old, norm):
            return None, (403, 'rule', path)
        out[path] = norm
    return out, None


def _has_mark(value) -> bool:
    if isinstance(value, str):
        return value == REDACTED
    if isinstance(value, dict):
        return any(_has_mark(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_mark(v) for v in value)
    return False


def patch_changes(name: str, checked) -> dict:
    """ the changes of check() as cfg.patch takes them: {'sys.max_conn': 8} (the path below the area). Fail
    closed: a mark '***' in a value or a path not of the form raises ValueError - nothing is sent """
    out = {}
    for path, value in checked.items():
        parts = _parts(name, path)
        if parts is None or _has_mark(value):
            raise ValueError('not a change of this form')
        out['.'.join(parts)] = copy.deepcopy(value)
    return out
