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
