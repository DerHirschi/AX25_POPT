"""
Station text variants of an own station (PRIO 52, owner DEV-CLI; sketch DEV-CLI/SKIZZE_STATIONSTEXTE_P52.md).
Tk-free core module. Stored in the station config (key STAT_KEY) and with it in backup, export and import.

    POPT_CFG.get_station_text_cfg(call) -> normalized dict, {} = no variants (behaviour as before)

variants      known variant names (a-z 0-9 _ -, 1..16 characters; part of a file name <Call>.<variant>.ctx)
port_variant  port id -> variant, '' = normal text, PORT_NO_CTEXT ('-') = no C-text on this port (TNN)
port_mode     'replace' (default): the port variant replaces the text; 'append': the port text follows
              the text chosen by state/schedule (TNN: CTEXT.TXT, then CTEXT.<port>)
schedule      [{'variant', 'from' 'HH:MM', 'to' 'HH:MM', 'days': 'all' or [0..6]}], first match wins
kinds         text kinds that use variants (default all: ctx btx itx litx atx)
afk_variant   PRIO 184 (rest b2): the variant the core sets when the sysop has been away afk_min minutes (no key and
              no mouse in a PoPT window, local or remote GUI); '' / missing = no AFK. Never over a variant set by hand
afk_min       minutes, AFK_MIN_RANGE (default AFK_MIN_DEFAULT); only with afk_variant

Invalid parts are dropped, never the whole entry; the limits keep a config file from growing the list
of files read per connect.
"""
import re

STAT_KEY = 'stat_parm_text_variants'
# R83-2 D4 (user 02.01., ASCII art must never break): the texts whose notations \033[ / \x1b[ / \e[ go out as
# ESC [ - per text a switch 'ANSI' in Settings > Station; stored in the station config as a list of text keys (the
# file name without '<Call>.': 'ctx', 'utx', '<variant>.ctx' ...); missing / not listed = the text goes out as it is
ANSI_TEXTS_KEY = 'stat_parm_ansi_texts'
ANSI_TEXTS_MAX = 64
TEXT_KINDS = ('ctx', 'btx', 'itx', 'litx', 'atx')
PORT_NO_CTEXT = '-'
PORT_MODES = ('replace', 'append')
MAX_VARIANTS = 8
MAX_WINDOWS = 8
MAX_PORT_ID = 99
AFK_MIN_RANGE = (5, 720)
AFK_MIN_DEFAULT = 30
_NAME_RE = re.compile(r'^[a-z0-9_-]{1,16}\Z')
_HHMM_RE = re.compile(r'^([01][0-9]|2[0-3]):[0-5][0-9]\Z')


def valid_variant(name) -> bool:
    """ A variant name is short, lower case letters/digits/_/- only: never a path """
    return isinstance(name, str) and name != PORT_NO_CTEXT and bool(_NAME_RE.match(name))


def _port_id(value):
    if isinstance(value, bool):
        return None
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    return port if 0 <= port <= MAX_PORT_ID else None


def _days(value):
    if value in (None, '', 'all'):
        return 'all'
    if not isinstance(value, (list, tuple, set)):
        return None
    days = sorted({d for d in value if isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6})
    return days or None


def normalize_station_text_cfg(raw) -> dict:
    """ Config value -> a new, valid dict; {} when there is nothing usable """
    if not isinstance(raw, dict):
        return {}
    out = {}
    names = []
    for name in raw.get('variants') or ():
        if valid_variant(name) and name not in names and len(names) < MAX_VARIANTS:
            names.append(name)
    if names:
        out['variants'] = names
    ports = {}
    for port, variant in (raw.get('port_variant') or {}).items() if isinstance(raw.get('port_variant'), dict) else ():
        port = _port_id(port)
        if port is None:
            continue
        if variant == PORT_NO_CTEXT or variant == '' or (valid_variant(variant) and variant in names):
            ports[port] = variant
    if ports:
        out['port_variant'] = ports
    if raw.get('port_mode') in PORT_MODES and raw.get('port_mode') != 'replace':
        out['port_mode'] = raw['port_mode']
    windows = []
    for entry in raw.get('schedule') or ():
        if not isinstance(entry, dict) or len(windows) >= MAX_WINDOWS:
            continue
        variant, start, end = entry.get('variant'), entry.get('from'), entry.get('to')
        days = _days(entry.get('days', 'all'))
        if (valid_variant(variant) and variant in names and isinstance(start, str) and isinstance(end, str)
                and _HHMM_RE.match(start) and _HHMM_RE.match(end) and days is not None):
            windows.append({'variant': variant, 'from': start, 'to': end, 'days': days})
    if windows:
        out['schedule'] = windows
    kinds = raw.get('kinds')
    if isinstance(kinds, (list, tuple)):
        chosen = [k for k in TEXT_KINDS if k in kinds]
        if chosen != list(TEXT_KINDS):
            out['kinds'] = chosen
    afk = raw.get('afk_variant')
    if valid_variant(afk) and afk in names:
        out['afk_variant'] = afk
        out['afk_min'] = afk_minutes(raw.get('afk_min'))
    return out


def afk_minutes(value) -> int:
    """ PRIO 184 (rest b2): the AFK minutes in AFK_MIN_RANGE, AFK_MIN_DEFAULT for anything that is no number """
    if isinstance(value, bool):
        return AFK_MIN_DEFAULT
    try:
        value = int(value)
    except (TypeError, ValueError):
        return AFK_MIN_DEFAULT
    return max(AFK_MIN_RANGE[0], min(AFK_MIN_RANGE[1], value))


# ---------------------------------------------------------------------------
# Text files of a station (<Call>[.<variant>].<kind> in its user text folder), Tk-free.
# For the TNN switch wizard (DEV-Plan-Wizard, W17 phase 2) and any other non-GUI writer.

def station_text_file(call, kind, variant='') -> str:
    """ Path of a station text file, '' if a part is invalid: the call is a safe directory name,
        kind one of TEXT_KINDS, variant '' (normal text) or a valid variant name. Never a path. """
    from cfg.cfg_fnc import is_safe_call_dirname        # lazy: cfg_fnc imports the config
    from cfg.constant import CFG_data_path, CFG_usertxt_path
    if not is_safe_call_dirname(call) or kind not in TEXT_KINDS:
        return ''
    if variant and not valid_variant(variant):
        return ''
    suffix = f'.{variant}.{kind}' if variant else f'.{kind}'
    return f'{CFG_data_path}{CFG_usertxt_path}{call}/{call}{suffix}'


def write_station_text(call, kind, text, variant='') -> bool:
    """ Writes a station text (the folder is created). False: invalid name or write error.
        Same encoding as the readers (fnc.file_fnc). """
    import os
    from fnc.file_fnc import save_str_to_file
    path = station_text_file(call, kind, variant)
    if not path or not isinstance(text, str):
        return False
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except OSError:
        return False
    return save_str_to_file(path, text) is not False


def delete_station_text(call, kind, variant='') -> bool:
    """ Deletes a station text. True also if there was none; False: invalid name or error. """
    import os
    path = station_text_file(call, kind, variant)
    if not path:
        return False
    try:
        os.remove(path)
    except FileNotFoundError:
        pass            # no file: nothing to delete, the wanted state
    except OSError:
        return False
    return True


def ansi_text_key(call: str, file_name: str) -> str:
    """ the key of a station text file for ANSI_TEXTS_KEY ('<Call>.<variant>.ctx' -> '<variant>.ctx'), '' if the
    file is not one of this station's texts """
    prefix = f'{call}.'
    name = str(file_name or '')
    return name[len(prefix):] if call and name.startswith(prefix) and len(name) > len(prefix) else ''


def ansi_texts(stat_cfg) -> frozenset:
    """ the text keys with the switch 'ANSI' on (station config); anything odd = none """
    value = stat_cfg.get(ANSI_TEXTS_KEY) if isinstance(stat_cfg, dict) else None
    if not isinstance(value, (list, tuple)):
        return frozenset()
    return frozenset(v for v in value[:ANSI_TEXTS_MAX] if isinstance(v, str) and 0 < len(v) <= 40
                     and '/' not in v and '\\' not in v)
