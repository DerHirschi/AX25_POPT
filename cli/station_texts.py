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

from automation.rules import in_window as _rule_window
from cfg.station_text_cfg import PORT_NO_CTEXT, TEXT_KINDS, valid_variant

NORMAL = ''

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


def _days(days):
    """ 'all' -> None (every day), a list of weekdays -> set; anything else -> False (never matches) """
    if days in (None, 'all', ''):
        return None
    if isinstance(days, (list, tuple, set)):
        try:
            return {int(d) for d in days if 0 <= int(d) <= 6} or False
        except (TypeError, ValueError):
            return False
    return False


def in_window(entry: dict, now: datetime) -> bool:
    """ now inside the time window of one schedule entry (from inclusive, to exclusive), same rule as
        scheduler and automation (automation.rules.in_window) """
    days = _days(entry.get('days', 'all'))
    if days is False:
        return False
    start, end = entry.get('from'), entry.get('to')
    if not isinstance(start, str) or not isinstance(end, str):
        return False
    return _rule_window(now, start, end, days)


def _known(cfg: dict, variant) -> bool:
    if not valid_variant(variant):
        return False
    names = cfg.get('variants')
    return names is None or variant in names


def _port_value(cfg: dict, port_id):
    ports = cfg.get('port_variant') or {}
    if not isinstance(ports, dict) or port_id is None:
        return NORMAL
    return ports.get(port_id, ports.get(str(port_id), NORMAL))


def _full_call(call) -> str:
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def _same_port(a, b) -> bool:
    try:
        return a is not None and b is not None and int(a) == int(b)
    except (TypeError, ValueError):
        return False


def is_link_partner(call, host_links, l4=False, port_id=None) -> bool:
    """ This connection is a converse host link: no C-text (TNN send_ctext).
        mode 'l2' on its port, 'l4' over L4 (or a local link), 'accept' (or no mode) either way;
        disabled entries and 'tcp' never. Exact call with SSID, '-0' = without SSID.
        Routing neighbours are not checked here (live fix R39, coordinator U7): their interlink is
        claimed by the routing engine (l3_link) and never reaches the CLI; the same call as a user
        (L2, digi, L4, radio, any port) gets the C-text. """
    call = _full_call(call)
    if not call:
        return False
    for link in host_links or ():
        if not isinstance(link, dict) or link.get('enabled', True) is False:
            continue
        if _full_call(link.get('call')) != call:
            continue
        mode = str(link.get('mode') or 'accept').lower()
        if mode == 'accept' or (mode == 'l4' and l4):
            return True
        if mode == 'l2' and not l4 and _same_port(link.get('port_id'), port_id):
            return True
    return False


def ctext_off(cfg: dict, port_id) -> bool:
    """ True: no C-text on this port (PORT_NO_CTEXT, TNN 'PORT n CTEXT=0') """
    return isinstance(cfg, dict) and _port_value(cfg, port_id) == PORT_NO_CTEXT


def variant_order(cfg: dict, port_id=None, now: datetime = None, state_variant=NORMAL, with_port=True) -> list:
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
    if with_port:
        add(_port_value(cfg, port_id))
    order.append(NORMAL)
    return order


def file_name(call: str, kind: str, variant=NORMAL) -> str:
    """ <Call>.ctx (normal) or <Call>.<variant>.ctx """
    if variant:
        return f'{call}.{variant}.{kind}'
    return f'{call}.{kind}'


def _first_text(call, kind, loader, order) -> str:
    for variant in order:
        text = loader(file_name(call, kind, variant))
        if text or not variant:
            return text
    return ''


def choice(cfg: dict, call: str, kind: str, port_id=None, now: datetime = None, state_variant=None) -> str:
    """ Why which text: 'off', 'state:<v>', 'schedule:<v>', 'port:<v>' or 'normal' (TEXT command).
        Names the configured choice, not whether its file exists. state_variant: None = the active
        state of the station, else this one ('' = none; the preview of the settings tab) """
    cfg = cfg if isinstance(cfg, dict) else {}
    if kind == 'ctx' and ctext_off(cfg, port_id):
        return 'off'
    if kind not in cfg.get('kinds', TEXT_KINDS):
        return 'normal'
    state = get_active_variant(call) if state_variant is None else state_variant
    if state and _known(cfg, state):
        return f'state:{state}'
    for entry in cfg.get('schedule') or ():
        if isinstance(entry, dict) and in_window(entry, now or datetime.now()) and _known(cfg, entry.get('variant')):
            return f"schedule:{entry.get('variant')}"
    port = _port_value(cfg, port_id)
    if port and _known(cfg, port):
        return f'port:{port}'
    return 'normal'


def pick_text(cfg: dict, call: str, kind: str, loader, port_id=None, now: datetime = None,
              state_variant=None) -> str:
    """ The text of kind (TEXT_KINDS) for the own station call: the first variant whose file gives
        a text, else the normal file. loader(file_name) -> str ('' = missing). Without configuration
        and without active state, or for a kind not in cfg['kinds'], this is exactly
        loader('<Call>.<kind>') - one file read, as before. """
    cfg = cfg if isinstance(cfg, dict) else {}
    if kind == 'ctx' and ctext_off(cfg, port_id):
        return ''
    kinds = cfg.get('kinds', TEXT_KINDS)
    if kind not in kinds:
        return loader(file_name(call, kind))
    state = get_active_variant(call) if state_variant is None else state_variant
    if cfg.get('port_mode') != 'append':
        return _first_text(call, kind, loader, variant_order(cfg, port_id, now, state))
    text = _first_text(call, kind, loader, variant_order(cfg, port_id, now, state, False))
    port = _port_value(cfg, port_id)
    if not port or not _known(cfg, port):
        return text
    extra = loader(file_name(call, kind, port))
    if not extra:
        return text
    if text and not text.endswith(('\n', '\r')):
        text += '\n'
    return text + extra
