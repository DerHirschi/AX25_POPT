"""
Tk-free model of the settings page "Database" (DEV-DB, gap audit R42 U2, gui/settings/guiDBSettings.py).
Before, db_cfg and db_maint_cfg could only be changed by export, edit and import.

    TABS                                inner tab -> fields (key, widget type)
    MYSQL_FIELDS                        shown only with the backend 'mysql'
    form_from_cfg(db_cfg, maint_cfg)    start values for the widgets (str / bool)
    collect(form, old_db, old_maint, lang) -> (new db_cfg, new db_maint_cfg, errors)
    has_changes(form, db_cfg, maint_cfg)
    choice_texts(key, lang)             {shown text: value} of a choice field

Labels, help texts and choices come from the schema cfg/schema/db.py (DE/EN), values and limits from
cfg/db_cfg.py. Errors: (field, string key, args) for SettingsTab.show_errors(); never with the password.
Both sections are local only (no PRP remote form). Unknown keys of the config are kept.
"""
import os

from cfg.db_cfg import MAINT_LIMITS, _TIME_RE, normalize_db_cfg, normalize_db_maint_cfg
from cfg.schema.db import ENTRIES
from fnc.str_fnc import get_strTab

DB_SECTION = 'db_cfg'
MAINT_SECTION = 'db_maint_cfg'
_ENTRY = {entry['path']: entry for entry in ENTRIES}

TABS = {
    'db_tab_backend': (('backend', 'choice'), ('host', 'host'), ('port', 'int'), ('name', 'str'),
                       ('user', 'str'), ('password', 'secret')),
    'db_tab_maint': (('backup_on', 'bool'), ('time', 'time'), ('backup_dir', 'path'), ('keep_daily', 'int'),
                     ('keep_weekly', 'int'), ('check_on', 'bool'), ('check_weekday', 'choice')),
    'db_tab_keep': (('conn_hist_keep_days', 'int'), ('bbs_hold_log_keep_days', 'int'),
                    ('net_inventory_purge_on', 'bool'),
                    ('peer_params', 'bool'),        # R43: off switch, read by DEV-AX25 at link start and write
                    ('peer_paclen_auto', 'bool'),   # C4 (CORE>GUI-55): the learnt PacLen; only with peer_params
                    ('peer_params_max', 'int')),    # R43: read at every write of UserDB/peer_params
}
MYSQL_FIELDS = ('host', 'port', 'name', 'user', 'password')
NEEDED_FOR_MYSQL = ('host', 'name', 'user')
LIMITS = dict(MAINT_LIMITS, port=(1, 65535))
TEXT_MAX = {'host': 253, 'name': 64, 'user': 64, 'password': 256, 'backup_dir': 4096}
_HOST_CHARS = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_:[]%')


def section(key: str) -> str:
    return DB_SECTION if any(key == k for k, _t in TABS['db_tab_backend']) else MAINT_SECTION


def _entry(key: str) -> dict:
    return _ENTRY[f'{section(key)}.{key}']


def _text(pair, lang: int) -> str:
    """ (DE, EN) of the schema: DE for language index 0, else EN """
    return pair[0] if lang == 0 else pair[1]


def label(key: str, lang: int) -> str:
    return _text(_entry(key)['label'], lang)


def help_text(key: str, lang: int) -> str:
    entry = _entry(key)
    return _text(entry['help'], lang) if entry['help'] else ''


def choice_texts(key: str, lang: int) -> dict:
    return {_text(names, lang): value for value, names in _entry(key)['choices']}


def limits(key: str) -> tuple:
    return LIMITS[key]


def visible_fields(backend: str) -> set:
    """ fields of the storage tab shown for this backend """
    fields = {key for key, _typ in TABS['db_tab_backend']}
    return fields if backend == 'mysql' else fields - set(MYSQL_FIELDS)


def form_from_cfg(db_cfg: dict, maint_cfg: dict) -> dict:
    values = dict(normalize_db_maint_cfg(maint_cfg), **normalize_db_cfg(db_cfg))
    form = {}
    for fields in TABS.values():
        for key, typ in fields:
            value = values[key]
            form[key] = bool(value) if typ == 'bool' else (value if isinstance(value, str) else str(value))
    return form


def _choice_value(key: str, text):
    for value, _names in _entry(key)['choices']:
        if str(value) == str(text):
            return value
    return None


def _int(text):
    try:
        return int(str(text).strip())
    except ValueError:
        return None


def _bad_chars(text: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in text)


def _dir_inside(key, path, old_maint) -> bool:
    """ R83: a NEW backup folder inside the PoPT folder or data/ (cfg/dir_rule; the stored one stays allowed) """
    from cfg.dir_rule import area_refusal
    return key == 'backup_dir' and bool(area_refusal(MAINT_SECTION, {'backup_dir': path}, old_maint or {}))


def dir_warning(old_maint: dict, new_maint: dict, lang: int = 1) -> str:
    """ R83: the text for a new backup folder outside the PoPT folder ('' for none) - after the save """
    from cfg.dir_rule import area_warning
    if not area_warning(MAINT_SECTION, old_maint or {}, new_maint or {}):
        return ''
    return get_strTab('dir_warn_outside', lang).format(label('backup_dir', lang), new_maint['backup_dir'])


def collect(form: dict, old_db: dict, old_maint: dict, lang: int = 1, here: bool = True):
    """ form -> (new db_cfg, new db_maint_cfg, errors); with errors both are the old ones (nothing to save).
        here: the GUI runs on the core's computer - the folder rule (cfg/dir_rule) is checked here as well """
    new = {DB_SECTION: normalize_db_cfg(old_db), MAINT_SECTION: normalize_db_maint_cfg(old_maint)}
    errors = []
    backend = _choice_value('backend', form.get('backend'))
    for fields in TABS.values():
        for key, typ in fields:
            if key in MYSQL_FIELDS and backend != 'mysql':
                continue                    # hidden with SQLite: the stored login data stays as it is
            target = new[section(key)]
            value = form.get(key)
            if typ == 'bool':
                target[key] = bool(value)
            elif typ == 'choice':
                choice = _choice_value(key, value)
                if choice is None:
                    errors.append((key, 'db_err_field', (label(key, lang),)))
                else:
                    target[key] = choice
            elif typ == 'int':
                low, high = LIMITS[key]
                number = _int(value)
                if number is None or not low <= number <= high:
                    errors.append((key, 'db_err_range', (label(key, lang), low, high)))
                else:
                    target[key] = number
            elif typ == 'time':
                text = str(value or '').strip()
                if not _TIME_RE.match(text):
                    errors.append((key, 'db_err_time', (label(key, lang),)))
                else:
                    target[key] = text
            elif typ == 'secret':
                text = str(value or '')                 # a password keeps its spaces
                if len(text) > TEXT_MAX[key] or _bad_chars(text):
                    errors.append((key, 'db_err_field', (label(key, lang),)))
                else:
                    target[key] = text
            else:
                text = str(value or '').strip()
                bad = len(text) > TEXT_MAX[key] or _bad_chars(text)
                if typ == 'host':
                    bad = bad or not set(text) <= _HOST_CHARS
                if bad:
                    errors.append((key, 'db_err_field', (label(key, lang),)))
                elif typ == 'path' and text and not os.path.isabs(text):
                    errors.append((key, 'db_err_path', (label(key, lang),)))
                elif typ == 'path' and here and _dir_inside(key, text, old_maint):
                    errors.append((key, 'dir_err_inside', (label(key, lang),)))
                else:
                    target[key] = text
    db = new[DB_SECTION]
    if db['backend'] == 'mysql':
        failed = {f for f, _k, _a in errors}
        for key in NEEDED_FOR_MYSQL:
            if key not in failed and not db[key]:
                errors.append((key, 'db_err_needed', (label(key, lang),)))
    if errors:
        return normalize_db_cfg(old_db), normalize_db_maint_cfg(old_maint), errors
    return normalize_db_cfg(db), normalize_db_maint_cfg(new[MAINT_SECTION]), errors


def has_changes(form: dict, db_cfg: dict, maint_cfg: dict) -> bool:
    return form != form_from_cfg(db_cfg, maint_cfg)
