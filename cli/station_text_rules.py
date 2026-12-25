"""
The pure rules of the station text variants (R61): which variant, which file, why. Moved from
cli/station_texts.py, which keeps every name and adds the runtime state (set_active_variant,
get_active_variant, _active_lock). choice and pick_text here take the state variant from the caller
('' = none); station_texts.choice / pick_text with state_variant None look up the active state first.
The settings preview (gui/settings/station_text_model.py) uses this module without the runtime state.
Pure at import (tests/test_import_allowed_pure.py), Python >= 3.8. The rules: see cli/station_texts.py.
"""
from datetime import datetime

from automation.rules import in_window as _rule_window
from cfg.station_text_cfg import PORT_NO_CTEXT, TEXT_KINDS, valid_variant

NORMAL = ''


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


def choice(cfg: dict, call: str, kind: str, port_id=None, now: datetime = None, state_variant=NORMAL) -> str:
    """ Why which text: 'off', 'state:<v>', 'schedule:<v>', 'port:<v>' or 'normal' (TEXT command).
        Names the configured choice, not whether its file exists. state_variant: the state variant
        ('' = none; the preview of the settings tab). cli.station_texts.choice: None = the active state """
    cfg = cfg if isinstance(cfg, dict) else {}
    if kind == 'ctx' and ctext_off(cfg, port_id):
        return 'off'
    if kind not in cfg.get('kinds', TEXT_KINDS):
        return 'normal'
    state = state_variant or NORMAL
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
              state_variant=NORMAL) -> str:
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
    state = state_variant or NORMAL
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
