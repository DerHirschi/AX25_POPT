"""
Tk-free model of the settings tab "General" (K7, gui/settings/guiGeneralSettings.py).

    form = form_from_cfg(gui_cfg, unit_cfg, log_cfg)     # start values (strings/bools for the widgets)
    result, errors = collect(form, gui_cfg, unit_cfg, log_cfg)
    result = {'gui': {...}, 'unit': {...}, 'log': {...}}  # only the keys this tab owns
    changed_parts(result, gui_cfg, unit_cfg, log_cfg)     # {'gui', 'unit', 'log'} that differ

errors is a list of (field, string key, format args) like gui/settings/port_settings; an arg
that is a string key (prefix cfg_) is the label of the field and gets translated by the tab.
The tab writes nothing when errors is not empty.
"""
import re

from cfg.constant import LANG_IND, LANGUAGE, STYLES_AWTHEMES, STYLES_BULD_IN_LINUX, STYLES_BULD_IN_WIN
from cfg.logger_config import LOG_LIMITS, normalize_logging_cfg
from cfg.units import UNIT_SYSTEMS, WIND_UNITS, METRIC, normalize_unit_cfg

# order of the text windows in the main window (gui_cfg_txtWin_pos): label for each value
TEXT_WIN_POS = (
    ((0, 1, 2), 'TX → QSO → Monitor'),
    ((1, 0, 2), 'QSO → TX → Monitor'),
    ((1, 2, 0), 'Monitor → TX → QSO'),
    ((2, 1, 0), 'Monitor → QSO → TX'),
)
AUTOSAVE_LIMITS = (0, 1440)         # minutes, 0 = off
COLOR_KEYS = ('gui_cfg_vor_tx_col', 'gui_cfg_vor_col', 'gui_cfg_vor_bg_col')    # TX text, pre-write text, background
GUI_KEYS = ('gui_lang', 'gui_cfg_qth', 'gui_cfg_locator', 'gui_parm_style_name', 'gui_cfg_txtWin_pos',
            'param_autosave') + COLOR_KEYS
LOG_FIELDS = tuple(LOG_LIMITS)      # retention_days, max_mb, files
_LOCATOR = re.compile(r'^[A-R]{2}[0-9]{2}([A-X]{2}([0-9]{2})?)?$')
_COLOR = re.compile(r'^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{12})$|^[A-Za-z][A-Za-z0-9 ]*$')
# string keys of the field labels (error sentences name the field)
FIELD_LABELS = dict(autosave='cfg_gen_autosave_min', gui_cfg_vor_tx_col='cfg_gen_color_sent',
                    gui_cfg_vor_col='cfg_gen_color_typed', gui_cfg_vor_bg_col='cfg_gen_color_bg',
                    **{'log_' + key: 'cfg_gen_log_' + key for key in LOG_LIMITS})
_DEFAULT_COLORS = {'gui_cfg_vor_tx_col': 'white', 'gui_cfg_vor_col': '#25db04', 'gui_cfg_vor_bg_col': 'black'}


def language_names() -> list:
    return list(LANG_IND)


def style_names(linux: bool, awthemes: bool) -> list:
    """ Theme names to offer (a new list: never extend the constants). """
    names = list(STYLES_BULD_IN_LINUX if linux else STYLES_BULD_IN_WIN)
    if awthemes:
        names += [name for name in STYLES_AWTHEMES if name not in names]
    return names


def text_win_labels() -> list:
    return [label for _pos, label in TEXT_WIN_POS]


def _text_win_label(pos) -> str:
    try:
        pos = tuple(pos)
    except TypeError:
        pos = None
    for value, label in TEXT_WIN_POS:
        if value == pos:
            return label
    return TEXT_WIN_POS[0][1]


def _language_name(index) -> str:
    for name, value in LANG_IND.items():
        if value == index:
            return name
    return _language_name(LANGUAGE) if index != LANGUAGE else list(LANG_IND)[0]


def form_from_cfg(gui_cfg: dict, unit_cfg: dict, log_cfg: dict) -> dict:
    """ Start values of the form; all entry fields as str. """
    gui_cfg = gui_cfg or {}
    unit_cfg = normalize_unit_cfg(unit_cfg)
    log_cfg = normalize_logging_cfg(log_cfg)
    form = dict(
        language=_language_name(gui_cfg.get('gui_lang', LANGUAGE)),
        qth=str(gui_cfg.get('gui_cfg_qth', '') or ''),
        locator=str(gui_cfg.get('gui_cfg_locator', '') or ''),
        style=str(gui_cfg.get('gui_parm_style_name', 'default') or 'default'),
        text_win=_text_win_label(gui_cfg.get('gui_cfg_txtWin_pos', (0, 1, 2))),
        autosave=str(gui_cfg.get('param_autosave', 60)),
        unit_system=unit_cfg['unit_system'],
        wind_unit=unit_cfg['wind_unit'],
    )
    for key in COLOR_KEYS:
        form[key] = str(gui_cfg.get(key, _DEFAULT_COLORS[key]) or _DEFAULT_COLORS[key])
    for key in LOG_FIELDS:
        form['log_' + key] = str(log_cfg[key])
    return form


def _int_field(form: dict, field: str, low: int, high: int, errors: list):
    text = str(form.get(field, '')).strip()
    try:
        value = int(text)
    except ValueError:
        errors.append((field, 'cfg_err_number', (FIELD_LABELS[field], low, high)))
        return None
    if not low <= value <= high:
        errors.append((field, 'cfg_err_number', (FIELD_LABELS[field], low, high)))
        return None
    return value


def collect(form: dict, gui_cfg: dict = None, unit_cfg: dict = None, log_cfg: dict = None):
    """ Form -> (result, errors). result holds complete new sub-dicts for gui/unit/log. """
    errors = []
    gui = {}
    lang = form.get('language')
    gui['gui_lang'] = LANG_IND[lang] if lang in LANG_IND else (gui_cfg or {}).get('gui_lang', LANGUAGE)
    gui['gui_cfg_qth'] = str(form.get('qth', '')).strip()

    locator = re.sub(r'\s', '', str(form.get('locator', ''))).upper()
    if locator and not _LOCATOR.match(locator):
        errors.append(('locator', 'cfg_err_locator', ()))
    gui['gui_cfg_locator'] = locator

    gui['gui_parm_style_name'] = str(form.get('style', '')).strip() or 'default'
    gui['gui_cfg_txtWin_pos'] = dict((label, pos) for pos, label in TEXT_WIN_POS).get(
        form.get('text_win'), TEXT_WIN_POS[0][0])
    gui['param_autosave'] = _int_field(form, 'autosave', AUTOSAVE_LIMITS[0], AUTOSAVE_LIMITS[1], errors)
    for key in COLOR_KEYS:
        color = str(form.get(key, '')).strip()
        if not _COLOR.match(color):
            errors.append((key, 'cfg_err_color', (FIELD_LABELS[key],)))
        gui[key] = color

    unit = dict(unit_cfg or {})
    system = form.get('unit_system', METRIC)
    unit['unit_system'] = system if system in UNIT_SYSTEMS else METRIC
    wind = form.get('wind_unit', '')
    unit['wind_unit'] = wind if wind in WIND_UNITS else ''

    log = dict(log_cfg or {})
    for key in LOG_FIELDS:
        _default, low, high = LOG_LIMITS[key]
        log[key] = _int_field(form, 'log_' + key, low, high, errors)

    return dict(gui=gui, unit=unit, log=log), errors


def changed_parts(result: dict, gui_cfg: dict, unit_cfg: dict, log_cfg: dict) -> set:
    """ Names of the parts ('gui', 'unit', 'log') whose values differ from the current config. """
    parts = set()
    gui_cfg = gui_cfg or {}
    if any(result['gui'].get(key) != _normalized_gui(gui_cfg, key) for key in GUI_KEYS):
        parts.add('gui')
    if normalize_unit_cfg(result['unit']) != normalize_unit_cfg(unit_cfg):
        parts.add('unit')
    if normalize_logging_cfg(result['log']) != normalize_logging_cfg(log_cfg):
        parts.add('log')
    return parts


def _normalized_gui(gui_cfg: dict, key: str):
    value = gui_cfg.get(key)
    if key == 'gui_cfg_txtWin_pos':
        try:
            return tuple(value)
        except TypeError:
            return value
    return value

