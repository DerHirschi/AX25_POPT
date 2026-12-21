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

Invalid parts are dropped, never the whole entry; the limits keep a config file from growing the list
of files read per connect.
"""
import re

STAT_KEY = 'stat_parm_text_variants'
TEXT_KINDS = ('ctx', 'btx', 'itx', 'litx', 'atx')
PORT_NO_CTEXT = '-'
PORT_MODES = ('replace', 'append')
MAX_VARIANTS = 8
MAX_WINDOWS = 8
MAX_PORT_ID = 99
_NAME_RE = re.compile(r'^[a-z0-9_-]{1,16}$')
_HHMM_RE = re.compile(r'^([01][0-9]|2[0-3]):[0-5][0-9]$')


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
    return out
