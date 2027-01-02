"""
Tk-free model of the settings tab "Text variants" of a station (PRIO 52 P52-4, DEV-CLI; tab:
gui/settings/guiStationTextTab.py). The configuration is cfg/station_text_cfg.py, the selection
cli/station_texts.py; this model only turns the form into both and back.

    form = form_from_cfg(text_cfg, load)        # load(file name) -> str or None
    add_variant(form, name) / rename_variant(form, old, new) / remove_variant(form, name)
    cfg, writes, deletes, errors = collect(form, call)
    text, reason = preview(form, call, 'ctx', port_id, now, state, normal_text)

form:
    variants   [{'name', 'texts': {kind: str}}], in order
    ports      {port_id: '' (normal) | '-' (no C-text) | variant name}
    port_mode  'replace' | 'append'
    schedule   [{'variant', 'from', 'to', 'days': [0..6]}]
    orig       variant names when the form was made (their files are deleted on save when gone)

Nothing is written here: the tab writes `writes` and deletes `deletes` only when the station is
saved, so Cancel leaves files and configuration as they were. An empty text means: the variant
has no such text (the next step applies), its file is deleted.
errors: list of (field, string key, format args) like gui/settings/port_settings.
"""
import re
from datetime import datetime

from cfg.station_text_cfg import (AFK_MIN_DEFAULT, AFK_MIN_RANGE, MAX_VARIANTS, MAX_WINDOWS, PORT_NO_CTEXT,
                                  TEXT_KINDS, ansi_text_key, normalize_station_text_cfg, valid_variant)
import cli.station_text_rules as station_texts     # pure rules, no runtime state (R61)
from fnc.ansi_notation import ansi_notation_to_esc
from fnc.text_vars import replace_vars   # the CLI's '$name' pass (pure; not the sensor store)
from cfg.constant import VER

PREVIEW_ESC = '\u241b'       # R83-2 D4: an ESC in the preview (the text widget shows no ANSI)

ALL_DAYS = list(range(7))
_HHMM_RE = re.compile(r'^([01][0-9]|2[0-3]):[0-5][0-9]\Z')


def file_name(call: str, variant: str, kind: str) -> str:
    return station_texts.file_name(call, kind, variant)


def form_from_cfg(text_cfg, load, call: str) -> dict:
    cfg = normalize_station_text_cfg(text_cfg)
    variants = []
    for name in cfg.get('variants', []):
        texts = {}
        for kind in TEXT_KINDS:
            texts[kind] = load(file_name(call, name, kind)) or ''
        variants.append({'name': name, 'texts': texts})
    schedule = []
    for entry in cfg.get('schedule', []):
        days = entry.get('days', 'all')
        schedule.append({'variant': entry['variant'], 'from': entry['from'], 'to': entry['to'],
                         'days': list(ALL_DAYS) if days == 'all' else list(days)})
    return {'variants': variants, 'ports': dict(cfg.get('port_variant', {})),
            'port_mode': cfg.get('port_mode', 'replace'), 'schedule': schedule,
            'orig': list(cfg.get('variants', [])), 'kinds': cfg.get('kinds'),
            # PRIO 184 (rest b2): the AFK variant ('' = off) and its minutes
            'afk_variant': cfg.get('afk_variant', ''), 'afk_min': cfg.get('afk_min', AFK_MIN_DEFAULT)}


def names(form) -> list:
    return [v['name'] for v in form['variants']]


def _name_error(form, name, old=None):
    if not valid_variant(name):
        return 'stx_err_name'
    if name != old and name in names(form):
        return 'stx_err_dup'
    return ''


def add_variant(form, name: str) -> str:
    """ '' = added; else the string key of the error """
    name = str(name or '').strip().lower()
    if len(form['variants']) >= MAX_VARIANTS:
        return 'stx_err_max'
    err = _name_error(form, name)
    if err:
        return err
    form['variants'].append({'name': name, 'texts': {kind: '' for kind in TEXT_KINDS}})
    return ''


def rename_variant(form, old: str, new: str) -> str:
    new = str(new or '').strip().lower()
    err = _name_error(form, new, old)
    if err or new == old:
        return err
    for variant in form['variants']:
        if variant['name'] == old:
            variant['name'] = new
    for port, value in form['ports'].items():
        if value == old:
            form['ports'][port] = new
    for row in form['schedule']:
        if row['variant'] == old:
            row['variant'] = new
    if form.get('afk_variant') == old:
        form['afk_variant'] = new
    return ''


def remove_variant(form, name: str):
    """ Out of the form; ports that used it go back to normal, its time windows go too. Its files are
        only deleted when the station is saved (collect -> deletes). """
    form['variants'] = [v for v in form['variants'] if v['name'] != name]
    for port, value in list(form['ports'].items()):
        if value == name:
            form['ports'][port] = ''
    form['schedule'] = [row for row in form['schedule'] if row['variant'] != name]
    if form.get('afk_variant') == name:
        form['afk_variant'] = ''                # the AFK of a removed variant is off


def add_window(form) -> str:
    if len(form['schedule']) >= MAX_WINDOWS:
        return 'stx_err_max_win'
    if not form['variants']:
        return 'stx_err_no_variant'
    form['schedule'].append({'variant': form['variants'][0]['name'], 'from': '22:00', 'to': '06:00',
                             'days': list(ALL_DAYS)})
    return ''


def validate(form) -> list:
    errors = []
    known = names(form)
    for i, row in enumerate(form['schedule']):
        if row.get('variant') not in known:
            errors.append((f'schedule.{i}.variant', 'stx_err_win_variant', (i + 1,)))
        for key in ('from', 'to'):
            if not _HHMM_RE.match(str(row.get(key, '')).strip()):
                errors.append((f'schedule.{i}.{key}', 'stx_err_win_time', (i + 1,)))
        if not row.get('days'):
            errors.append((f'schedule.{i}.days', 'stx_err_win_days', (i + 1,)))
    for port, value in form['ports'].items():
        if value not in ('', PORT_NO_CTEXT) and value not in known:
            errors.append((f'ports.{port}', 'stx_err_port_variant', (port,)))
    afk = form.get('afk_variant') or ''
    if afk and afk not in known:
        errors.append(('afk_variant', 'stx_err_afk_variant', ()))
    if afk and not _afk_minutes_ok(form.get('afk_min')):
        errors.append(('afk_min', 'stx_err_afk_min', AFK_MIN_RANGE))
    return errors


def _afk_minutes_ok(value) -> bool:
    try:
        value = int(str(value).strip())
    except (TypeError, ValueError):
        return False
    return AFK_MIN_RANGE[0] <= value <= AFK_MIN_RANGE[1]


def to_cfg(form) -> dict:
    """ The configuration of the form (normalized; invalid rows are not in it - check validate first) """
    schedule = []
    for row in form['schedule']:
        days = sorted(set(row.get('days') or ()))
        schedule.append({'variant': row.get('variant'), 'from': str(row.get('from', '')).strip(),
                         'to': str(row.get('to', '')).strip(), 'days': 'all' if days == ALL_DAYS else days})
    raw = {'variants': names(form), 'port_variant': {p: v for p, v in form['ports'].items() if v},
           'port_mode': form.get('port_mode', 'replace'), 'schedule': schedule}
    if form.get('kinds') is not None:
        raw['kinds'] = form['kinds']
    if form.get('afk_variant'):
        raw['afk_variant'] = form['afk_variant']
        raw['afk_min'] = str(form.get('afk_min', '')).strip()
    return normalize_station_text_cfg(raw)


def collect(form, call: str):
    """ -> (cfg, writes {file name: text}, deletes [file names], errors). With errors the tab saves nothing
        of the text variants (like an invalid call: the station window does not take it). """
    errors = validate(form)
    if errors:
        return None, {}, [], errors
    writes, deletes = {}, []
    for variant in form['variants']:
        for kind in TEXT_KINDS:
            text = variant['texts'].get(kind, '')
            if text.strip():
                writes[file_name(call, variant['name'], kind)] = text
            else:
                deletes.append(file_name(call, variant['name'], kind))
    for old in form['orig']:
        if old not in names(form):
            deletes += [file_name(call, old, kind) for kind in TEXT_KINDS]
    return to_cfg(form), writes, deletes, []


def ansi_keys(form, normal=()) -> list:
    """ R83-2 D4: the text keys with the switch 'ANSI' on (cfg/station_text_cfg.ANSI_TEXTS_KEY): the normal tabs'
    kinds (normal) and '<variant>.<kind>' of each variant of the form (its set 'ansi') """
    keys = [k for k in normal]
    for variant in form['variants']:
        keys += [f"{variant['name']}.{k}" for k in TEXT_KINDS if k in variant.get('ansi', ())]
    return keys


def preview(form, call: str, kind: str, port_id, now: datetime = None, state: str = '',
            normal_texts: dict = None, normal_ansi=()):
    """ (text, reason) as the CLI would choose it with the unsaved form: reason 'off', 'state:<v>',
        'schedule:<v>', 'port:<v>' or 'normal'. normal_texts: {kind: text of the normal tabs}; normal_ansi: their
        kinds with the switch 'ANSI' on (the variants' switches are in the form). """
    cfg = to_cfg(form)
    texts = {file_name(call, '', k): t for k, t in (normal_texts or {}).items()}
    for variant in form['variants']:
        for k, text in variant['texts'].items():
            texts[file_name(call, variant['name'], k)] = text if text.strip() else ''
    now = now or datetime.now()
    state = state if state in names(form) else ''
    on = set(ansi_keys(form, normal_ansi))

    def load(name):
        # R83-2 D4: as the CLI sends it - with 'ANSI' on an ESC notation before '[' is ESC (shown as PREVIEW_ESC)
        text = texts.get(name, '')
        return ansi_notation_to_esc(text) if ansi_text_key(call, name) in on else text
    text = station_texts.pick_text(cfg, call, kind, load, port_id=port_id, now=now, state_variant=state)
    return text, station_texts.choice(cfg, call, kind, port_id, now, state_variant=state)


# ---------------------------------------------------------------------------------------------------------------------
# R83-2 D6 (user 02.01., KOORDINATION>CORE-377): the preview of one station text as it would go out - the variables of
# cli/StringVARS with fixed example values (never real user data or calls), the ESC notations only with the text's
# switch 'ANSI' (D4). The window is the reusable gui/text_preview (KOORDINATION>CORE-378).
EXAMPLE_VARS = {
    '$ver': VER, '$time': '12:34:56', '$uptime': '3d 04:05', '$date': '02.01.2027', '$channel': '1',
    '$portNr': '0', '$destName': 'Beispiel', '$destCall': 'MD2XXX', '$lastConnDate': '01.01.2027',
    '$lastConnTime': '18:30:00', '$distance': '42.5', '$connNr': '7', '$fwdPartner': 'MD3XXX',
    '$shout': 'MD2XXX: Hallo',
}


def example_text(text: str, own_call: str = '', max_frame=0, pac_len=0, ansi: bool = False) -> str:
    """ text with the example values of the variables ($ownCall = own_call, $parmMaxFrame / $parmPacLen the
    station's values or 3 / 128 when 0) and - with ansi - ESC for the notations; an unknown $word stays """
    values = dict(EXAMPLE_VARS)
    values['$ownCall'] = str(own_call or 'MD1XXX')
    values['$parmMaxFrame'] = str(max_frame or 3)
    values['$parmPacLen'] = str(pac_len or 128)
    text = str(text or '')
    if ansi:
        text = ansi_notation_to_esc(text)
    return replace_vars(text, lambda name: values.get('$' + name))
