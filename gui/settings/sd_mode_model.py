"""
Tk-free model of the SD card settings (PRIO 164 S7, DEV-GUI-2): config 'sd_mode_cfg' of cfg/sd_mode.py (DEV-Core S2)
and the state of this start, query sd.status (admin, local only).

    FIELDS                              (key, widget type) in the order shown
    form_from_cfg(cfg)                  start values for the widgets (str)
    collect(form, old, get)             -> (new sd_mode_cfg, errors); unknown keys of the config are not kept (the
                                        normalizer of cfg/sd_mode drops them)
    has_changes(form, cfg)
    choice_texts(get)                   {shown text: mode}
    status_text(state, get)             the line 'now: active (detected: mmcblk0)' of sd.status, None: not known

Texts: string keys sd_* (cfg/string_tab_db.py, 11 languages); values and limits from cfg/sd_mode (one source).
The mode and the intervals are read once at the start (restart). Errors: (field, string key, args) for
SettingsTab.show_errors().
"""
from cfg.sd_mode_const import LIMITS, MODES, normalize_sd_mode_cfg  # noqa: F401  (normalize: the page uses it)

CFG_KEY = 'sd_mode_cfg'
STATUS_QUERY = 'sd.status'
FIELDS = (('mode', 'choice'), ('checkpoint_idle_s', 'int'), ('stat_flush_s', 'int'), ('autosave_min', 'int'),
          ('notify_beat_s', 'int'), ('fwd_paths_days', 'int'))
UNITS = {'checkpoint_idle_s': 's', 'stat_flush_s': 's', 'autosave_min': 'min', 'notify_beat_s': 's',
         'fwd_paths_days': 'd'}
# detected reasons of cfg/sd_mode.detect() that get a translated text; others (a device name) are shown as they are
_REASON_KEYS = {'Raspberry Pi': 'sd_reason_pi', 'unknown': 'sd_reason_unknown', 'not started': 'sd_reason_unknown'}


def label_key(key: str) -> str:
    return f'sd_{key}'


def tip_key(key: str) -> str:
    return f'sd_{key}_tip'


def limits(key: str) -> tuple:
    return LIMITS[key]


def choice_texts(get) -> dict:
    return {get(f'sd_mode_{mode}'): mode for mode in MODES}


def form_from_cfg(cfg) -> dict:
    value = normalize_sd_mode_cfg(cfg)
    return {key: str(value[key]) for key, _typ in FIELDS}


def _int(text):
    try:
        return int(str(text).strip())
    except ValueError:
        return None


def collect(form: dict, old, get):
    """ form -> (new sd_mode_cfg, errors); with errors the old one (normalized: nothing to save) """
    new = normalize_sd_mode_cfg(old)
    errors = []
    for key, typ in FIELDS:
        value = form.get(key)
        if typ == 'choice':
            if value in MODES:
                new[key] = value
            else:
                errors.append((key, 'db_err_field', (get(label_key(key)),)))
            continue
        low, high = LIMITS[key]
        number = _int(value)
        if number is None or not low <= number <= high:
            errors.append((key, 'db_err_range', (get(label_key(key)), low, high)))
        else:
            new[key] = number
    if errors:
        return normalize_sd_mode_cfg(old), errors
    return normalize_sd_mode_cfg(new), errors


def has_changes(form: dict, cfg) -> bool:
    return form != form_from_cfg(cfg)


def _reason_text(reason: str, get) -> str:
    detected = reason[len('auto:'):].strip() if reason.startswith('auto:') else ''
    key = _REASON_KEYS.get(detected)
    if key is not None:
        return get(key)
    if detected.startswith('removable '):
        return get('sd_reason_removable').format(dev=detected[len('removable '):])
    return detected


def status_text(state, get):
    """ sd.status -> 'Now: active (detected: mmcblk0)'; None if the state is not known (no answer, no core) """
    if not isinstance(state, dict) or state.get('mode') not in MODES:
        return None
    active = bool(state.get('active'))
    reason = str(state.get('reason') or '')
    now = get('sd_state_active' if active else 'sd_state_off')
    if state['mode'] == 'auto':
        detail = get('sd_state_detected').format(what=_reason_text(reason, get) or '?')
    else:
        detail = get('sd_state_set')
    return get('sd_state_line').format(state=now, detail=detail)
