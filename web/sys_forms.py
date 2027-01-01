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
- the rule of a field (write_rule, W2-4): 'free' as the schema allows, 'fixed' never; a field without a rule is
  'fixed'. "Only narrower" ('off' / 'down') ended with W2-4 (KOORDINATION 30.12.): the facade decides as for the
  remote GUI (net_admin). The old rules 'off' and 'down' are still understood (_allowed).
- W2-4: one form per config area of the schema (_build_forms), not only 'web'.
Tk-free, standard library only (Python >= 3.8).
"""
import copy

READ = 'cfg.get'            # the facade query of an area, redacted for the net (CORE-158, WEB>CORE-20); one place
REDACTED = '***'            # core/ui_port/leaks.REDACTED, cfg_port: '***' sent back = unchanged
CHANGES_MAX = 64            # changed fields of one save



# W2-4 (PLAN_P100_W2W3_R83, KOORDINATION 30.12. question 2): "only narrower" ends - a remote admin may write what
# the facade lets the remote GUI write (N172). WRITE_RULE 'facade': every field of the schema is 'free' here and
# net_admin decides at the core (cfg.patch: CORE_ONLY_AREAS, area rules, OPEN_LOCAL_ONLY, REMOTE_SYSTEM for files and
# programs, step-up); 'schema': only the fields with remote=True of the schema (cfg_schema.remote_writable).
# Fixed in every case (KOORDINATION 30.12. on W2-4): secrets, a value the facade sent redacted, FIXED_PATHS (local
# switches), FIXED_AREAS, every field net_admin takes at the core's computer only (CORE_ONLY: OPEN_LOCAL_ONLY, the
# automation area). 'system': a program, file or device of the core's computer (net_admin REMOTE_SYSTEM) - free
# only while gui.remote_system is on, as for the remote GUI. tests/test_web_sys_forms_all_w24 TestParity puts what
# the forms may write against what net_admin lets the remote GUI write: red as soon as System-Web is wider.
WRITE_RULE = 'facade'
FIXED_PATHS = frozenset({
    'web.sys.sys_actions',      # the switch of System-Web's own actions: at the GUI only (SECURITY>WEB-79)
    'web.sys.net',              # W3-2: the net stage of System-Web, local only (KOORDINATION 30.12. question 1)
    'web.gui.secrets_plain',    # N201 (web.gui is in no form; named here so it stays fixed if one comes)
    'gui.secrets_plain',
})
FIXED_PREFIXES = ('web.gui.',)  # the remote GUI's own listener (remote_system, step_up, secrets_plain): GUI only
FIXED_AREAS = frozenset({'security', 'automation_rules_cfg'})    # CORE_ONLY_AREAS; AUTOMATION_AREA: F13 releases
GUI_AREAS = frozenset({'gui_main_parm', 'gui_channel_vars', 'gui_pacman', 'netplan', 'gui'})    # cfg_mirror
# net_admin REMOTE_SYSTEM fields (cfg_hits: FILE_AREAS, FILE_FIELDS, the planner's history file and commands)
SYSTEM_PATHS = frozenset({
    'printer_cfg.target', 'printer_cfg.device', 'printer_cfg.lpr_queue', 'printer_cfg.file',
    'printer_cfg.serial_port', 'printer_cfg.custom_init', 'printer_cfg.custom_exit', 'ft_cfg.rx_dir',
    'mqtt_cfg.tls_ca', 'planner_cfg.history_file', 'planner_cfg.history_file_max_kb', 'planner_cfg.cmd_enabled',
    'web.bbs.tls_cert', 'web.bbs.tls_key', 'web.sys.tls_cert', 'web.sys.tls_key', 'db_maint_cfg.backup_dir',
})


def _core_only_paths() -> frozenset:
    """ net_admin OPEN_LOCAL_ONLY: switches the net never turns on (also with gui.remote_system) """
    from core.ui_port.net_admin import OPEN_LOCAL_ONLY
    return frozenset(f'{area}.{key}' for area, keys in OPEN_LOCAL_ONLY.items() for key in keys)


def write_rule(path: str, item: dict) -> str:
    """ 'free', 'system' (free with gui.remote_system on) or 'fixed' for a field (the facade checks every save) """
    if item.get('secret') or path in FIXED_PATHS or path.split('.', 1)[0] in FIXED_AREAS \
            or path.startswith(FIXED_PREFIXES) or path in _core_only_paths():
        return 'fixed'
    if WRITE_RULE == 'schema':
        return 'free' if item.get('remote') else 'fixed'
    if path in SYSTEM_PATHS or item.get('type') == 'path':
        return 'system'
    return 'free'


def remote_system_on() -> bool:
    """ gui.remote_system as net_admin reads it; any error: off (fail closed) """
    try:
        from core.ui_port.net_admin import remote_system_on as on
        return on() is True
    except Exception:       # noqa: BLE001 - fail closed: an unreadable switch is off
        return False


def rule_now(rule: str) -> str:
    """ the rule of a field for this request: 'system' is 'free' only while gui.remote_system is on """
    if rule == 'system':
        return 'free' if remote_system_on() else 'fixed'
    return rule


def _build_forms() -> dict:
    """ name -> (config area, schema group, title, {path: rule}): one form per config area of the schema (its
    paths without '*'), the schema group of its first entry; the GUI's own areas have none (cfg.get refuses) """
    from cfg import cfg_schema
    from cfg.schema.lookup import text
    forms = {}
    for entry in cfg_schema.SCHEMA:
        path = entry['path']
        parts = path.split('.')
        if '*' in parts or len(parts) < 2 or parts[0] in GUI_AREAS:
            continue
        area, top = parts[0], entry['group'].split('.', 1)[0]
        if area not in forms:
            label = text(cfg_schema.GROUPS.get(top), 0) or top
            forms[area] = (area, top, label, {})
        item = {'secret': cfg_schema.is_secret(path), 'remote': cfg_schema.remote_writable(path),
                'type': entry['type']}
        forms[area][3][path] = write_rule(path, item)
    tops = {}
    for area, (_a, top, _t, _r) in forms.items():
        tops.setdefault(top, []).append(area)
    for top, areas in tops.items():
        if len(areas) > 1:              # one group over several areas: the area names them apart
            for area in areas:
                a, g, t, r = forms[area]
                forms[area] = (a, g, f'{t} · {area}', r)
    return dict(sorted(forms.items(), key=lambda kv: kv[1][2].lower()))


FORMS = _build_forms()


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
        stored_rule = rules.get(item['path'], 'fixed')
        rule = 'fixed' if item['secret'] else rule_now(stored_rule)
        redacted = value == REDACTED
        out.append({
            'path': item['path'], 'group': item['group'], 'group_label': item['group_label'],
            'label': item['label'], 'help': item['help'], 'type': item['type'], 'range': item['range'],
            'unit': item['unit'], 'choices': item['choices'], 'restart': item['restart'],
            'value': _plain(value) if found else None, 'rule': 'fixed' if redacted else rule, 'redacted': redacted,
            'system': stored_rule == 'system',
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
        if not _allowed(rule_now(rules.get(path, 'fixed')), old, norm):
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
