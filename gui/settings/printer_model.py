"""
Tk-free model of the settings page "Printer" (DEV-TNC R40 stage 1, gui/settings/guiPrinterSettings.py).

    TABS                                inner tab -> fields (config key, widget type)
    TARGET_FIELDS                       target -> the fields shown for it (the others are hidden)
    PRESETS                             number fields with a preset list (free number allowed)
    visible_form_fields(control)        own sequences only with control 'custom'
    form_from_cfg(cfg)                  start values for the widgets (str / bool)
    collect(form, old, lang) -> (new printer_cfg, errors)
    has_changes(form, cfg)
    choice_texts(key, lang, current)    {shown text: value} of a choice field (targets this system cannot use
                                        are left out unless current, P15)
    target_hint(target)                 text key of a hint for a target this system cannot use ('' none)

Labels, help texts and choices come from the schema cfg/schema/printer.py (DE/EN), values and limits from
cfg/printer_cfg.py. Errors: (field, string key, args) for SettingsTab.show_errors().
"""
import sys

from cfg.printer_cfg import (CHANNEL_RANGE, COLUMN_PRESETS, HEADER_LINES, LIMITS, LPR_QUEUE_RE, MIN_TEXT_COLUMNS,
                             PAGE_LINE_PRESETS, PATH_MAX, QUEUE_MAX, SEQUENCE_TEXT_MAX, normalize_printer_cfg,
                             parse_sequence)
from cfg.schema.printer import ENTRIES, GROUPS

_PREFIX = 'printer_cfg.'
_ENTRY = {entry['path'][len(_PREFIX):]: entry for entry in ENTRIES}

TABS = {
    'prn_tab_target': (('on', 'bool'), ('target', 'choice'), ('device', 'str'), ('lpr_queue', 'str'),
                       ('file', 'path'), ('serial_port', 'str'), ('serial_baud', 'choice'),
                       ('serial_bits', 'choice'), ('serial_parity', 'choice'), ('serial_stop', 'choice'),
                       ('serial_flow', 'choice')),
    'prn_tab_form': (('codec', 'choice'), ('columns', 'preset'), ('page_lines', 'preset'), ('margin_left', 'int'),
                     ('margin_top', 'int'), ('margin_bottom', 'int'), ('eol', 'choice'), ('form_feed', 'choice'),
                     ('header', 'bool'), ('control', 'choice'), ('custom_init', 'seq'), ('custom_exit', 'seq'),
                     ('condensed', 'bool'), ('bold_own', 'bool')),
    'prn_tab_echo': (('monitor', 'bool'), ('channels', 'channels'), ('timestamp', 'bool'),
                     ('buffer_lines', 'int'), ('flush_s', 'int')),
}
SERIAL_FIELDS = ('serial_port', 'serial_baud', 'serial_bits', 'serial_parity', 'serial_stop', 'serial_flow')
TARGET_FIELDS = {
    'device': ('device',),
    'lpr': ('lpr_queue',),
    'file': ('file',),
    'serial': SERIAL_FIELDS,
}
PRESETS = {'columns': COLUMN_PRESETS, 'page_lines': PAGE_LINE_PRESETS}
SEQUENCE_FIELDS = ('custom_init', 'custom_exit')
NEEDED = {'device': 'device', 'serial': 'serial_port', 'file': 'file'}      # must not be empty when on


def _text(pair, lang: int) -> str:
    """ (DE, EN) of the schema: DE for language index 0, else EN """
    return pair[0] if lang == 0 else pair[1]


def label(key: str, lang: int) -> str:
    return _text(_ENTRY[key]['label'], lang)


def help_text(key: str, lang: int) -> str:
    entry = _ENTRY[key]
    return _text(entry['help'], lang) if entry['help'] else ''


def group_title(group: str, lang: int) -> str:
    return _text(GROUPS[group], lang)


# P15 (platform audit r42 part 3): lpr/lp is the CUPS/BSD print service; Windows has neither, the target always
# ended in prn_err_lpr_missing. Windows prints through the target 'device' (LPT1, \\host\printer).
_NOT_ON = {'win32': {'lpr'}}


def target_offered(value, platform=None) -> bool:
    return value not in _NOT_ON.get(platform or sys.platform, ())


def choice_texts(key: str, lang: int, current=None, platform=None) -> dict:
    """ {shown text: value}; for 'target' without what this system cannot use - the current value stays, the
        user must see what is set (P15) """
    return {_text(names, lang): value for value, names in _ENTRY[key]['choices']
            if key != 'target' or str(value) == str(current) or target_offered(value, platform)}


def target_hint(target, platform=None) -> str:
    """ P15: text key when the chosen target does not work on this system, else '' """
    return '' if target_offered(target, platform) else f'prn_hint_{target}_unavailable'


def unit(key: str) -> str:
    return _ENTRY[key]['unit'] or ''


def visible_fields(target: str) -> set:
    """ fields of the target tab shown for this target ('on' and 'target' always) """
    return {'on', 'target'} | set(TARGET_FIELDS.get(target, ()))


def visible_form_fields(control: str) -> set:
    """ fields of the form tab shown for this control: the own sequences only with 'custom' """
    fields = {key for key, _typ in TABS['prn_tab_form']}
    return fields if control == 'custom' else fields - set(SEQUENCE_FIELDS)


def limits(key: str) -> tuple:
    return LIMITS[key]


def form_from_cfg(cfg: dict) -> dict:
    cfg = normalize_printer_cfg(cfg)
    form = {}
    for fields in TABS.values():
        for key, typ in fields:
            value = cfg[key]
            if typ == 'bool':
                form[key] = bool(value)
            elif typ == 'channels':
                form[key] = ' '.join(str(ch) for ch in value)
            else:
                form[key] = str(value) if not isinstance(value, str) else value
    return form


def _choice_value(key: str, text):
    for value, _names in _ENTRY[key]['choices']:
        if str(value) == str(text):
            return value
    return None


def _int(text):
    try:
        return int(str(text).strip())
    except ValueError:
        return None


def collect(form: dict, old: dict, lang: int = 1):
    """ form -> (new printer_cfg, errors); with errors the result must not be saved """
    new = normalize_printer_cfg(old)
    errors = []
    for fields in TABS.values():
        for key, typ in fields:
            value = form.get(key)
            if typ == 'bool':
                new[key] = bool(value)
            elif typ == 'choice':
                choice = _choice_value(key, value)
                if choice is None:
                    errors.append((key, 'prn_err_field', (label(key, lang),)))
                else:
                    new[key] = choice
            elif typ in ('int', 'preset'):
                low, high = LIMITS[key]
                number = _int(value)
                if number is None or not low <= number <= high:
                    errors.append((key, 'prn_err_range', (label(key, lang), low, high)))
                else:
                    new[key] = number
            elif typ == 'channels':
                low, high = CHANNEL_RANGE
                channels, bad = [], []
                for part in str(value or '').replace(',', ' ').split():
                    number = _int(part)
                    if number is None or not low <= number <= high:
                        bad.append(part)
                    elif number not in channels:
                        channels.append(number)
                if bad:
                    errors.append((key, 'prn_err_channels', (label(key, lang), ' '.join(bad), low, high)))
                new[key] = sorted(channels)
            elif typ == 'seq':
                text = str(value or '')
                if len(text) > SEQUENCE_TEXT_MAX or parse_sequence(text) is None:
                    errors.append((key, 'prn_err_sequence', (label(key, lang),)))
                else:
                    new[key] = text.strip()
            else:
                text = str(value or '').strip()
                limit = QUEUE_MAX if key == 'lpr_queue' else PATH_MAX
                if len(text) > limit or any(ord(ch) < 32 or ord(ch) == 127 for ch in text) or (
                        key == 'lpr_queue' and not LPR_QUEUE_RE.match(text)):
                    errors.append((key, 'prn_err_field', (label(key, lang),)))
                else:
                    new[key] = text
    keys = {f for f, _k, _a in errors}
    if not keys & {'columns', 'margin_left'} and new['columns'] - new['margin_left'] < MIN_TEXT_COLUMNS:
        errors.append(('margin_left', 'prn_err_margin_left', (label('margin_left', lang),
                                                               new['columns'] - MIN_TEXT_COLUMNS)))
    if not keys & {'page_lines', 'margin_top', 'margin_bottom'}:
        room = new['page_lines'] - 1 - (HEADER_LINES if new['header'] else 0)
        if new['margin_top'] + new['margin_bottom'] > room:
            errors.append(('margin_top', 'prn_err_margin_page', (room,)))
    needed = NEEDED.get(new['target'])
    if new['on'] and needed and not new[needed]:
        errors.append((needed, 'prn_err_needed', (label(needed, lang),)))
    return (new if not errors else normalize_printer_cfg(old)), errors


def has_changes(form: dict, cfg: dict) -> bool:
    return form != form_from_cfg(cfg)


def test_cfg(form: dict, old: dict, lang: int = 1):
    """ the settings of the form for a test page (also not saved, also while 'on' is off): (cfg, errors) """
    new, errors = collect(dict(form, on=False), old, lang)
    return new, errors
