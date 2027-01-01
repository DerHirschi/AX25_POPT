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

PRIO 184 (rest b2, idea.txt line 55): AFK by itself.
    text.sysop_active       command, operator, also from the network (a remote GUI as operator or admin counts, user
                       answer 2 of the sketch): the sysop pressed a key or used the mouse in a PoPT window. The GUI
                       sends it at most once a minute. The next one after an AFK gives the station its variant
                       from before the AFK back, with its origin (auto when there was none)
    afk_tick()         the core tasker (30 s, core_tasker._30sec_task): a station with afk_variant gets it active
                       when no text.sysop_active came for afk_min minutes, also over a variant set by hand (CLI, GUI;
                       remembered for the return, KOORDINATION GUI-602). DX mode and automation (origin '') keep
                       their variant: no AFK then. Only after a first text.sysop_active since this start (no GUI,
                       headless: no AFK). The AFK ends only a variant it set itself; one changed during the AFK (TEXT
                       VAR, the GUI, DX mode) stays and the remembered one is forgotten. A start ends every AFK.

Tk-free, Python >= 3.8.
"""
import threading
import time

from cfg.logger_config import logger
from core.ui_port.commands import CommandRefused, command
from core.ui_port.queries import query

_events = [None]
STATIONS_MAX = 20           # own stations in the answer's 'all'
_afk_lock = threading.Lock()
_afk = {'last': None, 'errors': 0.0}        # monotonic time of the last text.sysop_active (None: none since the start)
_before = {}            # station -> (variant, origin) before its AFK (GUI-602): given back by the return
HAND_ORIGINS = ('cli', 'gui')       # set by hand: the AFK may cover it (and gives it back)
AFK_ERROR_S = 600.0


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


def _afk_cfg(call):
    """ (variant, minutes) of the station's AFK, ('', 0) without """
    from cfg.popt_config import POPT_CFG
    get = getattr(POPT_CFG, 'get_station_text_cfg', None)
    cfg = get(call) if callable(get) else {}
    variant = cfg.get('afk_variant') if isinstance(cfg, dict) else ''
    return (variant, int(cfg.get('afk_min') or 0)) if variant else ('', 0)


def _end_afk() -> list:
    """ every station whose variant the AFK set gets the one from before back (auto without); their calls """
    from cli import station_texts
    ended = []
    with _afk_lock:
        before = dict(_before)
        _before.clear()
    for call in _stations():
        if station_texts.get_active_origin(call) == 'afk' and station_texts.get_active_variant(call):
            variant, origin = before.get(call, ('', 'afk'))
            station_texts.set_active_variant(call, variant, origin=origin if variant else 'afk')
            ended.append(call)
    return ended


@command('text.sysop_active', role='operator', local_only=False, args={}, with_client=True)
def _sysop_active(core, client):
    """ the sysop is at a PoPT window (key or mouse); ends an AFK variant """
    with _afk_lock:
        _afk['last'] = time.monotonic()
    ended = _end_afk()
    for call in ended:
        logger.info(f'UI: {call} back from AFK, text variant {station_texts_variant(call)}')
    if ended:
        _audit_afk_end(core, client, ended)


def _audit_afk_end(core, client, calls):
    """ the command's own audit line (commands.AUDIT_OWN_LINE, CORE>GUI-63): a remote GUI sends text.sysop_active
    once a minute - a line each time would use up the audit store (SD cards). Only the end of an AFK variant by a
    remote GUI is written; the local GUI writes none (as any local command). Never raises. """
    try:
        from core.ui_port.net_chan import client_rec
        rec = client_rec(core, client)
        if rec is None or getattr(rec, 'origin', '') != 'net':
            return
        from core.security import get_security
        get_security().audit('gui', 'afk_end', call=str(getattr(rec, 'account', '') or ''),
                             ip=str(getattr(rec, 'peer', '') or ''), stations=','.join(calls)[:120])
    except Exception as ex:     # noqa: BLE001  the variant is back to auto; the audit line is lost, said in the log
        logger.warning(f'UI: audit afk_end failed ({type(ex).__name__})')


def afk_tick(now: float = None) -> list:
    """ core tasker (30 s): the stations that went AFK now; never raises """
    try:
        from cli import station_texts
        with _afk_lock:
            last = _afk['last']
        if last is None:
            return []
        now = time.monotonic() if now is None else now
        went = []
        for call in _stations():
            variant, minutes = _afk_cfg(call)
            if not variant or now - last < minutes * 60.0:
                continue
            active, origin = station_texts.get_active_variant(call) or '', station_texts.get_active_origin(call)
            if active and origin not in HAND_ORIGINS:
                continue                    # DX mode, automation - or already AFK
            with _afk_lock:
                if _afk['last'] != last:
                    break                   # a text.sysop_active came meanwhile (CORE>GUI-64): no AFK now
                _before[call] = (active, origin)
            if station_texts.set_active_variant(call, variant, origin='afk'):
                went.append(call)
                logger.info(f'UI: {call} AFK after {minutes} min, text variant {variant}')
            else:
                with _afk_lock:
                    _before.pop(call, None)
        return went
    except Exception as ex:     # noqa: BLE001 - the core round goes on
        now_m = time.monotonic()
        if now_m - _afk['errors'] >= AFK_ERROR_S:
            _afk['errors'] = now_m
            logger.warning(f'UI: AFK check failed ({type(ex).__name__}: {ex})')
        return []


def station_texts_variant(call) -> str:
    from cli import station_texts
    return station_texts.get_active_variant(call) or 'auto'


def _on_change(call, variant, origin):
    if origin != 'afk':
        with _afk_lock:
            _before.pop(call, None)         # changed during the AFK (or after it): nothing to give back
    events = _events[0]
    if events is not None:
        events.publish('text_variant', call=call, variant=variant or '', origin=origin or '')


def attach(events):
    """ the core's start (PoPTCore._init_parts): the event text_variant from now on; returns the detach function """
    from cli import station_texts
    _events[0] = events
    with _afk_lock:
        _afk['last'] = None                 # a start: no AFK until a GUI reports (CORE>GUI-61)
    station_texts.add_listener(_on_change)
    _end_afk()              # an AFK variant of a start before (in the same process): the one from before, no orphan

    def detach():
        station_texts.remove_listener(_on_change)
        if _events[0] is events:
            _events[0] = None
    return detach
