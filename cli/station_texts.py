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
starts, from == to is the whole day (the rule of scheduler and automation: automation.rules.in_window).
PRIO 52 (DEV-CLI/SKIZZE_STATIONSTEXTE_P52.md): the configuration comes from the station config
(cfg/station_text_cfg.py, POPT_CFG.get_station_text_cfg). A port with PORT_NO_CTEXT ('-') gets no C-text
at all (TNN port switch; cliMain also skips the user DB C-text there). 'port_mode' 'append': the port
text follows the text chosen by state/schedule/normal instead of replacing it (TNN: CTEXT.TXT + CTEXT.<port>).
Pure code without GUI and without configuration access: the caller passes the dict.
"""
import threading
from datetime import datetime

from cfg.station_text_cfg import valid_variant
from cli import station_text_rules as _rules
from cli.station_text_rules import (  # noqa: F401  (the pure rules moved there, R61; the names stay here)
    NORMAL, PORT_NO_CTEXT, TEXT_KINDS, _days, _first_text, _full_call, _known, _port_value, _rule_window, _same_port,
    ctext_off, file_name, in_window, is_link_partner, variant_order)

_active_lock = threading.Lock()
_active = {}            # own station call -> variant of an active state (DX mode, manual)
_origin = {}            # own station call -> who set it (PRIO 184 rest b): 'cli', 'gui', 'afk', '' = other (DX ...)
_listeners = []         # fnc(call, variant, origin) after every change (PRIO 184 rest b: event text_variant)
ORIGINS = ('', 'cli', 'gui', 'afk')


def _call_key(call) -> str:
    return str(call or '').strip().upper()


def add_listener(fnc):
    """ fnc(call, variant, origin) after each change of an active variant; called outside the lock, its errors are
    logged and never reach the setter """
    if fnc not in _listeners:
        _listeners.append(fnc)


def remove_listener(fnc):
    if fnc in _listeners:
        _listeners.remove(fnc)


def _changed(key, variant, origin):
    for fnc in list(_listeners):
        try:
            fnc(key, variant, origin)
        except Exception as ex:     # noqa: BLE001 - a listener never stops the switch
            from cfg.logger_config import logger
            logger.warning(f'Station texts: listener failed ({type(ex).__name__})')


def set_active_variant(call, variant=NORMAL, origin: str = '') -> bool:
    """ State variant for an own station (DX mode, manual choice); '' or None ends it.
        False: invalid name, nothing changed. Runtime only, never stored (a restart ends it).
        origin (PRIO 184 rest b): who set it - 'cli' (TEXT VAR), 'gui' (side frame), 'afk' (the core's AFK), ''
        for the others (DX mode, automation); the AFK only ever ends a variant of its own """
    key = _call_key(call)
    if not key:
        return False
    origin = origin if origin in ORIGINS else ''
    if not variant:
        with _active_lock:
            had = _active.pop(key, None)
            _origin.pop(key, None)
        if had is not None:
            _changed(key, NORMAL, origin)
        return True
    if not valid_variant(variant):
        return False
    with _active_lock:
        changed = _active.get(key) != variant or _origin.get(key, '') != origin
        _active[key] = variant
        _origin[key] = origin
    if changed:
        _changed(key, variant, origin)
    return True


def get_active_variant(call) -> str:
    with _active_lock:
        return _active.get(_call_key(call), NORMAL)


def get_active_origin(call) -> str:
    """ who set the active variant ('' also when none is active) """
    with _active_lock:
        return _origin.get(_call_key(call), '')


def choice(cfg: dict, call: str, kind: str, port_id=None, now: datetime = None, state_variant=None) -> str:
    """ Why which text (cli/station_text_rules.choice). state_variant: None = the active state of the
        station, else this one ('' = none; the preview of the settings tab) """
    state = get_active_variant(call) if state_variant is None else state_variant
    now = now or datetime.now()             # here, so a test can fix cli.station_texts.datetime
    return _rules.choice(cfg, call, kind, port_id, now, state_variant=state)


def pick_text(cfg: dict, call: str, kind: str, loader, port_id=None, now: datetime = None,
              state_variant=None) -> str:
    """ The text of kind for the own station call (cli/station_text_rules.pick_text); state_variant None =
        the active state of the station. Without configuration and without active state this is exactly
        loader('<Call>.<kind>') - one file read, as before. """
    state = get_active_variant(call) if state_variant is None else state_variant
    now = now or datetime.now()             # here, so a test can fix cli.station_texts.datetime
    return _rules.pick_text(cfg, call, kind, loader, port_id, now, state_variant=state)
