"""
Tk-free model of the settings tab "General" (K7, gui/settings/guiGeneralSettings.py).

    form = form_from_cfg(gui_cfg, unit_cfg, log_cfg, shutdown_cfg)  # start values (strings/bools for the widgets)
    result, errors = collect(form, gui_cfg, unit_cfg, log_cfg, shutdown_cfg)
    result = {'gui': {...}, 'unit': {...}, 'log': {...}, 'shutdown': {...}}  # only the keys this tab owns
    changed_parts(result, gui_cfg, unit_cfg, log_cfg, shutdown_cfg)  # {'gui', 'unit', 'log', 'shutdown'} that differ

shutdown_cfg (POPT_CFG 'shutdown_cfg', DEV-Core PRIO 34): disconnect_timeout, seconds the core waits at
shutdown for a clean disconnect of all links before it cuts them; 0 = hard at once. Read anew at every
shutdown, so a change needs no restart.

errors is a list of (field, string key, format args) like gui/settings/port_settings; an arg
that is a string key (prefix cfg_) is the label of the field and gets translated by the tab.
The tab writes nothing when errors is not empty.
"""
import re

from cfg.constant import LANG_IND, LANGUAGE, STYLES_AWTHEMES, STYLES_BULD_IN_LINUX, STYLES_BULD_IN_WIN
from cfg.default_config import getNew_shutdown_cfg
from cfg.guestbook_cfg import LIMITS as GUESTBOOK_LIMITS, normalize_guestbook_cfg
from cfg.logger_config import DUMP_LIMITS, LOG_LIMITS, normalize_logging_cfg
from cfg.schema.general import DISCONNECT_TIMEOUT_MAX
from cfg.units import DATE_FMTS, UNIT_SYSTEMS, WIND_UNITS, METRIC, normalize_unit_cfg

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
# status bars (user 22.12.): form field -> (config key, limits, default); limits from DEV-Config's schema
try:
    from cfg.schema.gui import STAT_BAR_SIZE_RANGE, STAT_BAR_PAD_RANGE
except ImportError:             # config before DEV-Config ad0e0982
    STAT_BAR_SIZE_RANGE, STAT_BAR_PAD_RANGE = (7, 14), (0, 6)
STAT_BAR_FIELDS = {
    f'sb_{bar}_{what}': (f'gui_parm_stat_bar_{bar}_{what}', limits, default)
    for bar in ('top', 'bottom')
    for what, limits, default in (('size', STAT_BAR_SIZE_RANGE, 9), ('pad', STAT_BAR_PAD_RANGE, 0))
}
STAT_BAR_KEYS = tuple(key for key, _limits, _default in STAT_BAR_FIELDS.values())
# font of the text windows (sketch accepted by the user 22.12.): '' = automatic (gui/guiMain/frames/text_font.py)
TEXT_FONT_KEY = 'gui_parm_text_font'
QSO_WRAP_KEY = 'gui_parm_qso_wrap'              # PRIO 184 (rest a): = gui/guiMain/frames/text_wrap.QSO_KEY
MON_WRAP_KEY = 'gui_parm_mon_wrap'              # PRIO 184 (rest a): = text_wrap.MON_KEY
WRAP_KEYS = {'qso_wrap': QSO_WRAP_KEY, 'mon_wrap': MON_WRAP_KEY}     # form field -> key (both default on)
AX25_DETAILS_KEY = 'gui_parm_ax25_details'     # user 22.12.: extended upper status bar (default on)
ASK_QUIT_KEY = 'gui_cfg_ask_quit'              # R68 (user): ask before quitting PoPT (default on, gui/guiMain/quit_ask)
# gap audit U7-7: size of the map tile cache (core/map/tile_disk_cache.LIMIT_KEY, cfg/schema/gui.py), 0 = off
MAP_CACHE_KEY = 'gui_parm_map_tile_cache_mb'
MAP_CACHE_LIMITS = (0, 100000)      # MB
MAP_CACHE_DEFAULT = 500
LOG_FIELDS = tuple(LOG_LIMITS)      # retention_days, max_mb, files
# periodic station dump (PRIO 65 D2c, audit R42 B10): switch + interval; since C7 (user 29.12.) also in the PRP admin
# form and the remote GUI, with a warning (an import still never switches it on, cfg_transfer) - a form without the
# fields keeps the stored values
DUMP_MIN_LIMITS = tuple(DUMP_LIMITS['dump_min'][1:])
SHUTDOWN_LIMITS = (0, DISCONNECT_TIMEOUT_MAX)   # s, 0 = hard at once (cfg/schema/general.py)
SHUTDOWN_CFG_KEY = 'shutdown_cfg'               # = core/shutdown_disconnect.SHUTDOWN_CFG_KEY (cfg does not load core)
# guestbook of the node CLI (DEV-CLI, config DEV-Config cfg/guestbook_cfg.py): form field -> config key
GUESTBOOK_FIELDS = (('gb_interval', 'flood_interval_min'), ('gb_per_day', 'flood_per_day'), ('gb_keep', 'keep'))
_LOCATOR = re.compile(r'^[A-R]{2}[0-9]{2}([A-X]{2}([0-9]{2})?)?\Z')
_COLOR = re.compile(r'^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{12})\Z|^[A-Za-z][A-Za-z0-9 ]*\Z')
# string keys of the field labels (error sentences name the field)
FIELD_LABELS = dict(autosave='cfg_gen_autosave_min', gui_cfg_vor_tx_col='cfg_gen_color_sent',
                    gui_cfg_vor_col='cfg_gen_color_typed', gui_cfg_vor_bg_col='cfg_gen_color_bg',
                    shutdown_timeout='cfg_gen_shutdown_timeout', gb_interval='cfg_gen_gb_interval',
                    gb_per_day='cfg_gen_gb_per_day', gb_keep='cfg_gen_gb_keep',
                    sb_top_size='sbsz_top', sb_top_pad='sbsz_top', sb_bottom_size='sbsz_bottom',
                    sb_bottom_pad='sbsz_bottom',
                    dump_min='cfg_gen_dump_min', map_cache='cfg_gen_map_cache_mb',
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


def shutdown_timeout(shutdown_cfg) -> int:
    """ Stored disconnect time limit, the default when missing or not a number. """
    default = getNew_shutdown_cfg()['disconnect_timeout']
    try:
        value = int((shutdown_cfg or {}).get('disconnect_timeout', default))
    except (TypeError, ValueError, AttributeError):
        return default
    return max(SHUTDOWN_LIMITS[0], min(SHUTDOWN_LIMITS[1], value))


def form_from_cfg(gui_cfg: dict, unit_cfg: dict, log_cfg: dict, shutdown_cfg: dict = None,
                  guestbook_cfg: dict = None) -> dict:
    """ Start values of the form; all entry fields as str (the guestbook switch as bool). """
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
        date_fmt=unit_cfg['date_fmt'],
        shutdown_timeout=str(shutdown_timeout(shutdown_cfg)),
    )
    for key in COLOR_KEYS:
        form[key] = str(gui_cfg.get(key, _DEFAULT_COLORS[key]) or _DEFAULT_COLORS[key])
    for field, (key, _limits, default) in STAT_BAR_FIELDS.items():
        value = gui_cfg.get(key)
        form[field] = str(default if value is None else value)
    form['text_font'] = str(gui_cfg.get(TEXT_FONT_KEY, '') or '').strip()
    form['ax25_details'] = bool(gui_cfg.get(AX25_DETAILS_KEY, True))
    for field, key in WRAP_KEYS.items():
        form[field] = bool(_normalized_gui(gui_cfg, key))
    form['ask_quit'] = bool(_normalized_gui(gui_cfg, ASK_QUIT_KEY))
    form['map_cache'] = str(_normalized_gui(gui_cfg, MAP_CACHE_KEY))
    for key in LOG_FIELDS:
        form['log_' + key] = str(log_cfg[key])
    form['cmd_log'] = bool(log_cfg['cmd_log'])          # gap audit r53: command log switch
    form['dump_on'] = bool(log_cfg['dump_on'])
    form['dump_min'] = str(log_cfg['dump_min'])
    guestbook = normalize_guestbook_cfg(guestbook_cfg)
    form['gb_on'] = guestbook['on']
    for field, key in GUESTBOOK_FIELDS:
        form[field] = str(guestbook[key])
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


def collect(form: dict, gui_cfg: dict = None, unit_cfg: dict = None, log_cfg: dict = None,
            shutdown_cfg: dict = None, guestbook_cfg: dict = None):
    """ Form -> (result, errors). result holds complete new sub-dicts for gui/unit/log/shutdown/guestbook. """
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
    for field, (key, (low, high), _default) in STAT_BAR_FIELDS.items():
        if field in form:                   # the remote form has no display group: the stored value stays
            gui[key] = _int_field(form, field, low, high, errors)
        else:
            gui[key] = _normalized_gui(gui_cfg or {}, key)
    if 'text_font' in form:                 # the remote form has no display group: the stored value stays
        gui[TEXT_FONT_KEY] = str(form['text_font'] or '').strip()
    else:
        gui[TEXT_FONT_KEY] = _normalized_gui(gui_cfg or {}, TEXT_FONT_KEY)
    if 'ax25_details' in form:              # the remote form has no display group: the stored value stays
        gui[AX25_DETAILS_KEY] = bool(form['ax25_details'])
    else:
        gui[AX25_DETAILS_KEY] = _normalized_gui(gui_cfg or {}, AX25_DETAILS_KEY)
    for field, key in WRAP_KEYS.items():    # the remote form has no such field: the stored value stays
        gui[key] = bool(form[field]) if field in form else _normalized_gui(gui_cfg or {}, key)
    if 'ask_quit' in form:                  # the remote form has no such field: the stored value stays
        gui[ASK_QUIT_KEY] = bool(form['ask_quit'])
    else:
        gui[ASK_QUIT_KEY] = _normalized_gui(gui_cfg or {}, ASK_QUIT_KEY)
    if 'map_cache' in form:                 # a form without the field keeps the stored value (U7-7)
        gui[MAP_CACHE_KEY] = _int_field(form, 'map_cache', MAP_CACHE_LIMITS[0], MAP_CACHE_LIMITS[1], errors)
    else:
        gui[MAP_CACHE_KEY] = _normalized_gui(gui_cfg or {}, MAP_CACHE_KEY)

    unit = dict(unit_cfg or {})
    system = form.get('unit_system', METRIC)
    unit['unit_system'] = system if system in UNIT_SYSTEMS else METRIC
    wind = form.get('wind_unit', '')
    unit['wind_unit'] = wind if wind in WIND_UNITS else ''
    date = form.get('date_fmt', unit.get('date_fmt', 'de'))    # PRIO 184 (rest d)
    unit['date_fmt'] = date if date in DATE_FMTS else 'de'

    log = dict(log_cfg or {})
    for key in LOG_FIELDS:
        _default, low, high = LOG_LIMITS[key]
        log[key] = _int_field(form, 'log_' + key, low, high, errors)
    if 'cmd_log' in form:
        log['cmd_log'] = bool(form['cmd_log'])
    if 'dump_on' in form:                   # a form without the dump fields: the stored values stay
        log['dump_on'] = bool(form['dump_on'])
        log['dump_min'] = _int_field(form, 'dump_min', *DUMP_MIN_LIMITS, errors)

    shutdown = dict(getNew_shutdown_cfg(), **(shutdown_cfg or {}))
    if 'shutdown_timeout' in form:          # a form without the field keeps the stored value
        shutdown['disconnect_timeout'] = _int_field(form, 'shutdown_timeout', *SHUTDOWN_LIMITS, errors)
    else:
        shutdown['disconnect_timeout'] = shutdown_timeout(shutdown_cfg)

    guestbook = normalize_guestbook_cfg(guestbook_cfg)     # keeps unknown keys of a newer PoPT
    if 'gb_on' in form:                     # a form without the fields keeps the stored values
        guestbook['on'] = bool(form['gb_on'])
        for field, key in GUESTBOOK_FIELDS:
            guestbook[key] = _int_field(form, field, *GUESTBOOK_LIMITS[key], errors)

    return dict(gui=gui, unit=unit, log=log, shutdown=shutdown, guestbook=guestbook), errors


def changed_parts(result: dict, gui_cfg: dict, unit_cfg: dict, log_cfg: dict, shutdown_cfg: dict = None,
                  guestbook_cfg: dict = None) -> set:
    """ Names of the parts ('gui', 'unit', 'log', 'shutdown', 'guestbook') whose values differ from the current
    config. """
    parts = set()
    gui_cfg = gui_cfg or {}
    if any(result['gui'].get(key) != _normalized_gui(gui_cfg, key)
           for key in GUI_KEYS + STAT_BAR_KEYS + (TEXT_FONT_KEY, AX25_DETAILS_KEY, ASK_QUIT_KEY, MAP_CACHE_KEY)
           + tuple(WRAP_KEYS.values())):
        parts.add('gui')
    if normalize_unit_cfg(result['unit']) != normalize_unit_cfg(unit_cfg):
        parts.add('unit')
    if normalize_logging_cfg(result['log']) != normalize_logging_cfg(log_cfg):
        parts.add('log')
    if 'shutdown' in result and \
            result['shutdown'].get('disconnect_timeout') != shutdown_timeout(shutdown_cfg):
        parts.add('shutdown')
    if 'guestbook' in result and \
            normalize_guestbook_cfg(result['guestbook']) != normalize_guestbook_cfg(guestbook_cfg):
        parts.add('guestbook')
    return parts


_STAT_BAR_DEFAULTS = {key: default for key, _limits, default in STAT_BAR_FIELDS.values()}


def _normalized_gui(gui_cfg: dict, key: str):
    value = gui_cfg.get(key)
    if value is None and key in _STAT_BAR_DEFAULTS:
        return _STAT_BAR_DEFAULTS[key]      # a config without the key shows the default: no change
    if key == TEXT_FONT_KEY:
        return str(value or '').strip()     # missing = automatic
    if key in (AX25_DETAILS_KEY, ASK_QUIT_KEY, QSO_WRAP_KEY, MON_WRAP_KEY):
        return True if value is None else bool(value)       # missing = on
    if key == MAP_CACHE_KEY:
        try:
            return max(0, int(value))       # as tile_disk_cache.shared_cache reads it
        except (TypeError, ValueError):
            return MAP_CACHE_DEFAULT        # missing or unreadable = the default
    if key == 'gui_cfg_txtWin_pos':
        try:
            return tuple(value)
        except TypeError:
            return value
    return value

