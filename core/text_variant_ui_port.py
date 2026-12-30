"""
PRIO 184 (rest b1, idea.txt line 53, sketch DEV-GUI/SKIZZE_P184_REST.md, agreed with DEV-Core CORE>GUI-61): the active
station text variant (cli/station_texts: C-, bye-, info-, news text) from the GUI - the menu button in the side frame,
local and remote. The same switch as the CLI command TEXT VAR <name>|AUTO.

    text.variants      query, operator, also from the network: {call} ->
                       {call, stations, variants, active, origin, all}
                       call ''  the first own station (the main station); stations: every own station call
                       variants: the station's known variants (Settings > Station > Texts), active: '' = auto
                       origin: who set the active one - 'cli', 'gui', 'afk', '' (DX mode, automation ...)
                       all: [{call, variants, active, origin}] of every own station (at most STATIONS_MAX) - the
                       menu button of the side frame, one submenu per station (KOORDINATION GUI-602)
    text.variant_set   command, operator, also from the network: {call, variant} - variant '' = auto.
                       Refused (CommandRefused) for a call that is no own station and for a variant the station
                       does not know (with none configured: any valid name, as TEXT VAR). Logged with the client,
                       its account and its origin (the facade also writes its net audit line)
    text_variant       event, operator: {call, variant, origin} after every change (also from the CLI, DX mode,
                       automation, the AFK) - the menu button follows it

Tk-free, Python >= 3.8.
"""
from cfg.logger_config import logger
from core.ui_port.commands import CommandRefused, command
from core.ui_port.queries import query

_events = [None]
STATIONS_MAX = 20           # own stations in the answer's 'all'


def _stations() -> list:
    from cfg.popt_config import POPT_CFG
    return [str(c) for c in POPT_CFG.get_stat_CFG_keys()]


def _station(call: str) -> str:
    """ the own station of call ('' = the first one); CommandRefused for any other """
    stations = _stations()
    call = str(call or '').strip().upper()
    if not call:
        if not stations:
            raise CommandRefused('call: no own station')
        return stations[0]
    for own in stations:
        if own.upper() == call:
            return own
    base = call.split('-', 1)[0]            # the channel's call with SSID: its station without one
    for own in stations:
        if own.upper() == base:
            return own
    raise CommandRefused(f'call: {call[:12]} is no own station')


def _known(call: str):
    """ the station's variant names, None when it has none configured (then any valid name, as TEXT VAR) """
    from cfg.popt_config import POPT_CFG
    get = getattr(POPT_CFG, 'get_station_text_cfg', None)
    cfg = get(call) if callable(get) else {}
    return cfg.get('variants') if isinstance(cfg, dict) else None


def _one(call: str) -> dict:
    from cli import station_texts
    return {'call': call, 'variants': list(_known(call) or ()), 'active': station_texts.get_active_variant(call) or '',
            'origin': station_texts.get_active_origin(call)}


def state(call: str) -> dict:
    stations = _stations()
    return dict(_one(call), stations=stations, all=[_one(c) for c in stations[:STATIONS_MAX]])


@query('text.variants', role='operator', local_only=False, args={'call': (str, '')})
def _variants(core, call):
    """ {call, stations, variants, active, origin, all} - see the module text """
    return state(_station(call))


@command('text.variant_set', role='operator', local_only=False, args={'call': (str, ''), 'variant': (str, '')},
         with_client=True)
def _variant_set(core, client, call, variant):
    """ the active text variant of an own station; '' = auto (schedule and port) """
    from cfg.station_text_cfg import valid_variant
    from cli import station_texts
    call = _station(call)
    name = str(variant or '').strip().lower()
    if name:
        known = _known(call)
        if not valid_variant(name) or (known is not None and name not in known):
            raise CommandRefused('variant: unknown' + (f" ({', '.join(known)})" if known else ''))
    if not station_texts.set_active_variant(call, name, origin='gui'):
        raise CommandRefused('variant: not set')
    from core.ui_port.net_chan import client_rec
    rec = client_rec(core, client)
    who = str(getattr(rec, 'account', '') or client)[:32]
    where = str(getattr(rec, 'origin', '') or '?')[:12]
    logger.info(f"UI: station text variant of {call} set to {name or 'auto'} by {who} ({where})")


def _on_change(call, variant, origin):
    events = _events[0]
    if events is not None:
        events.publish('text_variant', call=call, variant=variant or '', origin=origin or '')


def attach(events):
    """ the core's start (PoPTCore._init_parts): the event text_variant from now on; returns the detach function """
    from cli import station_texts
    _events[0] = events
    station_texts.add_listener(_on_change)

    def detach():
        station_texts.remove_listener(_on_change)
        if _events[0] is events:
            _events[0] = None
    return detach
