"""
Tk-free model of the number fields on the settings page "Network inventory" (gap audit R43, KOORDINATION>DB-29;
page gui/settings/guiNetInventorySettings.py, owner DEV-UserDB). Before, intervals, limits and retention of the
inventory could only be changed by export, edit and import.

    TABS                              inner tab -> keys (all int)
    form_from_cfg(cfg)                start values for the entries (str)
    collect(form, old_cfg, lang)      -> (new cfg, errors); with errors the old cfg (nothing to save)
    has_changes(form, cfg)
    label(key, lang) / help_text(key, lang) / unit(key) / limits(key) / keep_hint(lang)

Labels, help texts and units come from the schema cfg/schema/net_inventory.py (DE/EN), limits from
cfg/net_inventory_cfg.LIMITS (one source). Errors: (key, string key, args) for SettingsTab.show_errors().
The switches (enabled, src_*) stay with the page; keys not shown here are kept as they are.
"""
from cfg.net_inventory_cfg import CFG_KEY, LIMITS, normalize_net_inventory_cfg
from cfg.schema.net_inventory import _KEEP_HELP as KEEP_HELP     # the common sentence of every keep_* help
from cfg.schema.net_inventory import ENTRIES

_ENTRY = {entry['path'][len(CFG_KEY) + 1:]: entry for entry in ENTRIES}

TABS = {
    'ni_tab_poll': ('pull_s', 'ais_day_max', 'rank_expire_d'),
    'ni_tab_pos': ('pos_min_move_m', 'pos_track_s', 'pos_jump_km', 'pos_confirm_n'),
    'ni_tab_load': ('buffer_max', 'batch_max_items', 'tx_max_items', 'tx_pause_ms'),
    'ni_tab_keep': ('keep_station_d', 'keep_link_d', 'keep_seen_day_d', 'keep_link_day_d', 'keep_pos_hist_d',
                    'keep_pos_mobile_d', 'keep_seen_ais_d', 'keep_event_d', 'udb_wx_age_d'),
}
# B18: label and help in all 11 languages (string table), not the DE/EN of the schema: the user DB field
STR_KEYS = {'udb_wx_age_d': ('ni_udb_wx_label', 'ni_udb_wx_help')}
KEYS = tuple(key for keys in TABS.values() for key in keys)


def _text(pair, lang: int) -> str:
    """ (DE, EN) of the schema: DE for language index 0, else EN """
    return pair[0] if lang == 0 else pair[1]


def _str(name: str, lang: int) -> str:
    from fnc.str_fnc import get_strTab
    return get_strTab(name, lang)


def label(key: str, lang: int) -> str:
    if key in STR_KEYS:
        return _str(STR_KEYS[key][0], lang)
    return _text(_ENTRY[key]['label'], lang)


def help_text(key: str, lang: int) -> str:
    """ help of the schema; for keep_* without the common sentence (shown once on the tab: keep_hint) """
    if key in STR_KEYS:
        return _str(STR_KEYS[key][1], lang)
    entry = _ENTRY[key]
    text = _text(entry['help'], lang) if entry['help'] else ''
    common = _text(KEEP_HELP, lang)
    return text[:-len(common)] if key.startswith('keep_') and text.endswith(common) else text


def keep_hint(lang: int) -> str:
    return _text(KEEP_HELP, lang).strip()


def unit(key: str) -> str:
    return _ENTRY[key]['unit'] or ''


def limits(key: str) -> tuple:
    return LIMITS[key]


def form_from_cfg(cfg: dict) -> dict:
    values = normalize_net_inventory_cfg(cfg)
    return {key: str(values[key]) for key in KEYS}


def _int(text):
    try:
        return int(str(text).strip())
    except ValueError:
        return None


def collect(form: dict, old_cfg: dict, lang: int = 1):
    """ form -> (new cfg, errors); a number outside LIMITS is an error (normalize would clamp it silently) """
    new = normalize_net_inventory_cfg(old_cfg)
    errors = []
    for key in KEYS:
        low, high = LIMITS[key]
        number = _int(form.get(key, ''))
        if number is None or not low <= number <= high:
            errors.append((key, 'ni_err_range', (label(key, lang), low, high)))
        else:
            new[key] = number
    if errors:
        return normalize_net_inventory_cfg(old_cfg), errors
    return normalize_net_inventory_cfg(new), errors


def has_changes(form: dict, cfg: dict) -> bool:
    return {key: str(form.get(key, '')).strip() for key in KEYS} != form_from_cfg(cfg)
