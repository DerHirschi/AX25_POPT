"""
Station text variants (planung/AUTOMATION/SKIZZE_TEXTE_DXMODUS.md §1, step X1).

C-, bye-, info-, long info- and news text of an own station can have variants, chosen when the text
is loaded: e.g. a short C-text on a radio port and a long one over AXIP, a night text after 22:00.
The texts stay files (T1): <Call>.ctx is 'normal', <Call>.<variant>.ctx a variant. A missing or
empty variant file falls through to the next step, so a typo never gives an empty text.

Order (first existing text wins):
  1. active state variant (set_active_variant: DX mode, manual 'TEXT VAR', ...)
  2. schedule (first matching time window; one global schedule per station, T4)
  3. port variant (fixed per port, T4)
  4. normal (<Call>.<ext>, as before)
The user DB C-text of the other station still wins over all of this (T2): cliMain applies it after.
Bye/info/news texts use the same rule as the C-text (T3), unless the configuration names kinds.

Configuration of one station (dict, all keys optional; no configuration = exactly as before):
  {'variants': ['kurz', 'nacht'],                       # known variant names
   'port_variant': {0: 'kurz'},                         # port id -> variant
   'schedule': [{'variant': 'nacht', 'from': '22:00', 'to': '06:00', 'days': 'all'}],
   'kinds': ['ctx', 'btx', 'itx', 'litx', 'atx']}       # text kinds that use variants
'days': 'all' or a list of weekdays 0 (Monday) .. 6; a window over midnight belongs to the day it
starts. Pure code without GUI and without configuration access: the caller passes the dict.
"""
import re
import threading
from datetime import datetime, timedelta

TEXT_KINDS = ('ctx', 'btx', 'itx', 'litx', 'atx')
NORMAL = ''
_NAME_RE = re.compile(r'^[a-z0-9_-]{1,16}$')       # variant names become part of a file name

_active_lock = threading.Lock()
_active = {}            # own station call -> variant of an active state (DX mode, manual)


def valid_variant(name) -> bool:
    """ A variant name is short, lower case letters/digits/_/- only: never a path """
    return isinstance(name, str) and bool(_NAME_RE.match(name))


def _call_key(call) -> str:
    return str(call or '').strip().upper()


def set_active_variant(call, variant=NORMAL) -> bool:
    """ State variant for an own station (DX mode, manual choice); '' or None ends it.
        False: invalid name, nothing changed. Runtime only, never stored (a restart ends it). """
    key = _call_key(call)
    if not key:
        return False
    if not variant:
        with _active_lock:
            _active.pop(key, None)
        return True
    if not valid_variant(variant):
        return False
    with _active_lock:
        _active[key] = variant
    return True


def get_active_variant(call) -> str:
    with _active_lock:
        return _active.get(_call_key(call), NORMAL)


def _minutes(hhmm):
    """ 'HH:MM' -> minutes of the day, None if invalid """
    try:
        hours, mins = str(hhmm).split(':')
        hours, mins = int(hours), int(mins)
    except (ValueError, TypeError):
        return None
    if not (0 <= hours <= 23 and 0 <= mins <= 59):
        return None
    return hours * 60 + mins


def _day_ok(days, weekday: int) -> bool:
    if days in (None, 'all', ''):
        return True
    try:
        return weekday in {int(d) for d in days}
    except (TypeError, ValueError):
        return False


def in_window(entry: dict, now: datetime) -> bool:
    """ now inside the time window of one schedule entry (from inclusive, to exclusive) """
    start, end = _minutes(entry.get('from')), _minutes(entry.get('to'))
    if start is None or end is None or start == end:
        return False
    minute = now.hour * 60 + now.minute
    days = entry.get('days', 'all')
    if start < end:
        return start <= minute < end and _day_ok(days, now.weekday())
    # over midnight: the part after 'from' belongs to today, the part before 'to' to yesterday
    if minute >= start:
        return _day_ok(days, now.weekday())
    if minute < end:
        return _day_ok(days, (now - timedelta(days=1)).weekday())
    return False


def _known(cfg: dict, variant) -> bool:
    if not valid_variant(variant):
        return False
    names = cfg.get('variants')
    return names is None or variant in names


def variant_order(cfg: dict, port_id=None, now: datetime = None, state_variant=NORMAL) -> list:
    """ Variants to try, in order, without duplicates; always ends with NORMAL """
    cfg = cfg if isinstance(cfg, dict) else {}
    order = []

    def add(variant):
        if variant and variant not in order and _known(cfg, variant):
            order.append(variant)

    add(state_variant)
    now = now or datetime.now()
    for entry in cfg.get('schedule') or ():
        if isinstance(entry, dict) and in_window(entry, now):
            add(entry.get('variant'))
            break
    ports = cfg.get('port_variant') or {}
    if isinstance(ports, dict) and port_id is not None:
        add(ports.get(port_id, ports.get(str(port_id))))
    order.append(NORMAL)
    return order


def file_name(call: str, kind: str, variant=NORMAL) -> str:
    """ <Call>.ctx (normal) or <Call>.<variant>.ctx """
    if variant:
        return f'{call}.{variant}.{kind}'
    return f'{call}.{kind}'


def pick_text(cfg: dict, call: str, kind: str, loader, port_id=None, now: datetime = None) -> str:
    """ The text of kind (TEXT_KINDS) for the own station call: the first variant whose file gives
        a text, else the normal file. loader(file_name) -> str ('' = missing). Without configuration
        and without active state, or for a kind not in cfg['kinds'], this is exactly
        loader('<Call>.<kind>') - one file read, as before. """
    cfg = cfg if isinstance(cfg, dict) else {}
    kinds = cfg.get('kinds', TEXT_KINDS)
    if kind not in kinds:
        return loader(file_name(call, kind))
    for variant in variant_order(cfg, port_id, now, get_active_variant(call)):
        text = loader(file_name(call, kind, variant))
        if text or not variant:
            return text
    return ''
