"""
S2 facade of APRS (core/ui_port/REGISTRIEREN.md, GUI>KOORDINATION-294 Q7): the APRS state the main window shows -
beacon tracer and auto tracer on/off, their timers, the traces and the alarm history count.
Queries only: the APRS events stay closed for clients until U8d, switching stays in the GUI for now.
All local only until DEV-Security releases names for the network (S3). Tk-free (Python >= 3.8).

Big tables come in pages (R75, Testwache TW-P147-4): aprs.rx_buffer, aprs.mon_tables, aprs.msg_pool and
aprs.tracer_rows take offset (int, default 0) and answer the entries from there on, in the same form as before, up to
PAGE_BYTES in the wire form (one entry at least). For {name: [...]} answers offset counts over the lists one after
the other. An answer without entries is the end; the window asks offset += entries got (gui/aprs/aprs_ui.all_pages).
The snapshot aprs.traces (side frame) keeps the newest traces that fit into PAGE_BYTES.
"""
import dataclasses
import itertools
import json
import re
import time

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot


def _ais(core):
    getter = getattr(core, 'get_aprs_ais', None)
    return getter() if callable(getter) else None


def _epoch(value) -> float:
    """ datetime or number -> epoch seconds (float); 0.0 when there is none """
    if hasattr(value, 'timestamp'):
        try:
            return float(value.timestamp())
        except (OverflowError, OSError, ValueError):
            return 0.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return 0.0


PAGE_BYTES = 160 * 1024     # one page in the wire form; below queries.RESULT_MAX_BYTES and wire.MAX_TEXT_BYTES
PAGES_MAX = 1000            # pages the window asks at most for one table (all_pages)


def _offset(offset) -> int:
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError('offset must be an int >= 0')
    return offset


def _size(value) -> int:
    """ bytes of value in the wire form - packed entries are plain JSON already: json directly (a quarter of
    wire.dumps' time, R75), wire.dumps for anything else """
    try:
        return len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    except (TypeError, ValueError):
        from core.ui_port import wire
        return len(wire.dumps(value).encode('utf-8'))


def _page(items, offset: int = 0, build=None, budget: int = PAGE_BYTES) -> list:
    """ the built items from offset on while their wire form fits into budget (one at least); build(item) -> value
    (default: the item itself), called only for the items of the page """
    out, used = [], 2
    for item in itertools.islice(items, _offset(offset), None):
        value = item if build is None else build(item)
        size = _size(value) + 1
        if out and used + size > budget:
            break
        out.append(value)
        used += size
    return out


def _page_parts(parts: dict, offset: int, build=None) -> dict:
    """ {name: [...]} as one page: offset counts over the lists one after the other; every name stays in it """
    offset, out, budget = _offset(offset), {}, PAGE_BYTES
    for name, items in parts.items():
        items = list(items)
        got = []
        if offset < len(items) and budget > 0:
            got = _page(items, offset, build, budget)
            if any(out.values()) and _size(got) > budget:
                got = []                # the next list's first entry waits for the next page
            if offset + len(got) < len(items):
                budget = 0              # this list goes on in the next page: nothing of the lists after it
        offset = max(0, offset - len(items))
        out[name] = got
        budget -= _size(got) if got else 0
    return out


def _count(fnc) -> int:
    try:
        return len(fnc())
    except Exception:       # noqa: BLE001 - APRS stopping: nothing to count
        return 0


@snapshot('aprs.state', role='viewer', local_only=True, refresh_s=2.0)
def _state(core):
    """ APRS state of the main window: available, tracer (beacon tracer on), auto_tracer, auto_tracer_until
    (epoch, 0 = not running), auto_tracer_duration (minutes), tracer_last_send (epoch, 0 = never), traces and
    alarms (counts), wx_version (goes up with new weather data) """
    ais = _ais(core)
    if ais is None:
        return {'available': False, 'tracer': False, 'auto_tracer': False, 'auto_tracer_until': 0.0,
                'auto_tracer_duration': 0, 'tracer_last_send': 0.0, 'traces': 0, 'alarms': 0, 'wx_version': 0}
    tracer = bool(ais.tracer_tracer_get_active())
    auto = bool(ais.tracer_auto_tracer_get_active())
    until = _epoch(ais.tracer_auto_tracer_get_active_timer()) if auto else 0.0
    duration = int(ais.tracer_auto_tracer_get_duration())
    last_send = 0.0
    if tracer:
        try:
            # tracer_get_last_send() is 'seconds ago'; whole seconds keep the value (and its version) still
            last_send = float(round(time.time() - float(ais.tracer_get_last_send())))
        except (TypeError, ValueError):
            last_send = 0.0
    get_wx = getattr(ais, 'get_update_count', None)
    return {'available': True, 'tracer': tracer, 'auto_tracer': auto, 'auto_tracer_until': until,
            'auto_tracer_duration': duration, 'tracer_last_send': last_send,
            'traces': _count(ais.tracer_traces_get), 'alarms': _count(ais.get_be_tracer_alarm_hist),
            'wx_version': int(get_wx()) if callable(get_wx) else 0}


@snapshot('aprs.traces', role='operator', local_only=True, refresh_s=2.0)
def _traces(core):
    """ the beacon tracer's newest trace per station: [{call, port_id, distance, path, rx_time (epoch)}],
    newest first (side frame 'Tracer') """
    ais = _ais(core)
    if ais is None:
        return []
    rows = []
    for key, packs in dict(ais.tracer_traces_get()).items():
        if not packs:
            continue
        pack = packs[-1]
        try:
            distance = float(pack.get('distance', 0) or 0)
        except (TypeError, ValueError):
            distance = 0.0
        rows.append({'call': str(pack.get('call', '') or key), 'port_id': str(pack.get('port_id', '')),
                     'distance': distance, 'path': [str(p) for p in pack.get('path', []) or []],
                     'rx_time': _epoch(pack.get('rx_time'))})
    rows.sort(key=lambda row: row['rx_time'], reverse=True)
    return _page(rows)          # R75: the newest that fit; the count is aprs.state['traces']



# ------------------------------------------------------------------ beacon tracer window (Fern-GUI S2 order 5)
def _ais_or_fail(core):
    ais = _ais(core)
    if ais is None:
        raise JobFailed('APRS is not running')
    return ais


def _float(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


@query('aprs.tracer_rows', role='operator', args={'offset': (int, 0)}, local_only=True)
def _tracer_rows(core, offset=0):
    """ the beacon tracer table (MH window, tab 'Tracer'): the newest trace per station, last traced first:
    [{rx_time (epoch, 0 = none), call, port_id, path [str], rtt, locator, distance, alarm}]. Reading takes the
    alarm marks: alarm is True once, as the window showed them before (only the rows of the page). One page from
    offset (R75) """
    ais = _ais(core)
    if ais is None:
        return []
    traces = dict(ais.tracer_traces_get())
    packs_of = [traces[key][-1] for key in reversed(list(traces.keys()))
                if traces[key] and traces[key][-1].get('call', '')]
    rows = _page(packs_of, offset, _tracer_row)
    for pack in packs_of[offset:offset + len(rows)]:
        pack['tr_alarm'] = False        # the packet of the tracer itself (shallow copies): seen - only those sent
    return rows


def _tracer_row(pack) -> dict:
    alarm = bool(pack.get('tr_alarm', False))
    port_id = pack.get('port_id', -1)
    distance = pack.get('distance', 0)
    return {'rx_time': _epoch(pack.get('rx_time')), 'call': str(pack.get('call', '')),
            'port_id': port_id if isinstance(port_id, int) else str(port_id),
            'path': [str(p) for p in pack.get('path', []) or []], 'rtt': _float(pack.get('rtt', 0)),
            'locator': str(pack.get('locator', '') or ''),
            'distance': distance if isinstance(distance, (int, float)) else _float(distance),
            'alarm': alarm}


@command('aprs.tracer_send', role='operator', local_only=True)
def _tracer_send(core):
    """ sends the tracer beacon now (button SEND; the tracer's own checks apply as before) """
    _ais_or_fail(core).tracer_sendit()


@command('aprs.tracer_active', role='operator', args={'on': bool}, local_only=True)
def _tracer_active(core, on):
    """ beacon tracer on or off (the periodic tracer beacon; interval from the config) """
    _ais_or_fail(core).set_be_tracer_active(bool(on))


AUTO_TRACER_MIN = (5, 1440)  # minutes, as the field in the MH window (gui/guiMH/guiMH.py, parse_int_field)


@command('aprs.auto_tracer', role='operator', args={'on': bool}, local_only=True)
def _auto_tracer(core, on):
    """ auto tracer on or off (KOORDINATION>APRS-52): its timer starts again; stays off while the beacon tracer
    runs (the station's own rule, as the main window's switch). The value: aprs.state auto_tracer """
    _ais_or_fail(core).tracer_auto_tracer_set(bool(on))


@command('aprs.auto_tracer_duration', role='operator', args={'minutes': int}, local_only=True)
def _auto_tracer_duration(core, minutes):
    """ minutes the auto tracer runs (AUTO_TRACER_MIN), stored in the APRS config; aprs.state
    auto_tracer_duration """
    low, high = AUTO_TRACER_MIN
    if not low <= minutes <= high:
        raise ValueError(f'minutes {low}..{high}')
    _ais_or_fail(core).tracer_auto_tracer_duration_set(int(minutes))


@command('aprs.tracer_traces_delete', role='operator', local_only=True)
def _tracer_traces_delete(core):
    """ deletes the traces of the beacon tracer """
    _ais_or_fail(core).tracer_traces_delete()


# ------------------------------------------------------------------ message windows (Fern-GUI S2 order 5)
MSG_TEXT_MAX = 2000         # characters of one send (the core splits it into 67-character messages)
MSG_PATH_MAX = 8            # calls in a path (AX.25 digipeater limit)


def _packed(value):
    """ times and bytes packed (core.ui_port.streams), the recipient keys renamed (ax25aprs/aprs_wire.py) """
    from ax25aprs.aprs_wire import to_wire
    from core.ui_port.streams import pack
    return pack(to_wire(value))


def _check_text(text: str):
    if len(text) > MSG_TEXT_MAX:
        raise ValueError(f'text longer than {MSG_TEXT_MAX} characters')


def _check_path(path: list) -> list:
    if len(path) > MSG_PATH_MAX:
        raise ValueError(f'path: up to {MSG_PATH_MAX} calls')
    return [str(p) for p in path]


# The packets carry the APRS recipient (a call) under 'addresse' / 'address' / 'address_str': on the wire they
# are 'dest' / 'dest_call' / 'dest_str' (ax25aprs/aprs_wire.py), so the leak rule of core/ui_port/leaks.py stays
# as strict as for every area (CORE>APRS-10).
@query('aprs.msg_pool', role='operator', args={'offset': (int, 0)}, local_only=True)
def _msg_pool(core, offset=0):
    """ the message pool {'message': [...], 'bulletin': [...]}, times and bytes packed
    (core.ui_port.streams.pack; the window unpacks it); one page from offset (R75) """
    ais = _ais(core)
    if ais is None:
        return {'message': [], 'bulletin': []}
    pool = ais.get_aprs_msg_pool()
    return _page_parts({'message': list(pool.get('message', [])), 'bulletin': list(pool.get('bulletin', []))},
                       offset, _packed)


@query('aprs.spooler', role='operator', local_only=True)
def _spooler(core):
    """ the outbox (messages with ack still being sent) {msg_no: packet}, packed like aprs.msg_pool """
    ais = _ais(core)
    if ais is None:
        return {}
    return _packed({str(k): v for k, v in dict(ais.get_spooler_buffer()).items()})


@query('aprs.msg_for_call', role='operator', args={'call': str}, local_only=True)
def _msg_for_call(core, call):
    """ the messages sent to call (the chat frame's path choice), packed like aprs.msg_pool """
    ais = _ais(core)
    return _packed(list(ais.get_pn_msg_for_call(call))) if ais is not None else []


@query('aprs.node_position', role='viewer', args={'call': str}, local_only=True)
def _node_position(core, call):
    """ [lat, lon] of a station of the node table (route view), None if unknown """
    ais = _ais(core)
    pos = ais.node_position(call) if ais is not None else None
    return [float(pos[0]), float(pos[1])] if pos else None


@command('aprs.bulletins_mark_read', role='operator', local_only=True)
def _bulletins_mark_read(core):
    """ the bulletin board is shown: its lines are read, the re-sound stops (E6) """
    ais = _ais(core)
    fnc = getattr(ais, 'bulletins_mark_read', None)
    if callable(fnc):
        fnc()


@command('aprs.msg_reply', role='operator', local_only=True,
         args={'from_call': str, 'to_call': str, 'path': list, 'port_id': str, 'text': str, 'ack': (bool, True)})
def _msg_reply(core, from_call, to_call, path, port_id, text, ack):
    """ sends a message in a conversation (the core's send_aprs_text_msg: spooler, retries and limits as before) """
    _check_text(text)
    pack = {'from': from_call, 'addresse': to_call, 'path': _check_path(path), 'port_id': port_id}
    if not _ais_or_fail(core).send_aprs_text_msg(pack, text, bool(ack)):
        raise JobFailed('message not sent')


@command('aprs.msg_send', role='operator', local_only=True, args={'pack': dict, 'text': str, 'ack': (bool, True)})
def _msg_send(core, pack, text, ack):
    """ sends a message from a prepared packet (new message window, chat frame; the core's send_pn_msg as
    before). pack: from, dest, path, port_id ... packed like aprs.msg_pool """
    from ax25aprs.aprs_wire import from_wire
    from core.ui_port.streams import unpack
    _check_text(text)
    pack = from_wire(unpack(pack))
    if not isinstance(pack, dict) or not pack.get('from') or not pack.get('addresse'):
        raise ValueError('pack needs from and dest')
    pack['path'] = _check_path(list(pack.get('path') or []))
    if _ais_or_fail(core).send_pn_msg(pack, text, bool(ack)) is False:
        raise JobFailed('message not sent')


@command('aprs.msg_resend', role='operator', local_only=True, args={'own': str, 'dest': str, 'msg_no': str})
def _msg_resend(core, own, dest, msg_no):
    """ sends an own message again (M2, button 'send again') """
    if not _ais_or_fail(core).resend_aprs_msg(own, dest, msg_no):
        raise JobFailed(f'message {msg_no} could not be sent again')


@command('aprs.spooler_delete', role='operator', local_only=True)
def _spooler_delete(core):
    """ empties the outbox """
    _ais_or_fail(core).del_spooler()


@command('aprs.spooler_reset', role='operator', local_only=True)
def _spooler_reset(core):
    """ starts the retries of the outbox again """
    _ais_or_fail(core).reset_spooler()


@query('aprs.userdb_position', role='operator', args={'call': str}, local_only=True)
def _userdb_position(core, call):
    """ [lat, lon] of a station from the user DB (row menu 'show on the map'), None if unknown """
    getter = getattr(core, 'get_userDB', None)
    db = getter() if callable(getter) else None
    if db is None or not hasattr(db, 'get_location'):
        return None
    try:
        lat, lon, _loc = db.get_location(call)
    except Exception:       # noqa: BLE001 - an unknown call is no position
        return None
    return [float(lat or 0), float(lon or 0)] if (lat or lon) else None


# ------------------------------------------------------------------ settings window (Fern-GUI S2 order 5)
SETTINGS_AREAS = ('aprs_digi', 'aprs_igate', 'aprs_srv')        # replaced as a whole (as the tabs did)


def _apply_live(station, before: dict, after: dict, srv_changed: bool):
    """ what the tabs applied at once, without reinit - only when its values changed (as before) """
    from ax25aprs.aprs_runtime import APRS_NODE_KEEP_DAYS_DEFAULT, APRS_NODE_MAX_DEFAULT
    from ax25aprs.aprs_telemetry import telem_limits
    from ax25aprs.aprs_track import track_limits
    from ax25aprs.aprs_tracer_model import TRACER_DAYS, TRACER_RUNS_MAX, TRACER_WAYS_MAX
    if telem_limits(after) != telem_limits(before):
        store = getattr(station, 'telemetry', None)
        if store is not None:
            store.set_limits(telem_limits(after))
    node = {'aprs_node_keep_days': APRS_NODE_KEEP_DAYS_DEFAULT, 'aprs_node_max': APRS_NODE_MAX_DEFAULT}
    if any(after.get(k, d) != before.get(k, d) for k, d in node.items()) and hasattr(station, 'set_node_limit'):
        station.set_node_limit(after.get('aprs_node_max', APRS_NODE_MAX_DEFAULT))
    if track_limits(after) != track_limits(before) and hasattr(station, 'set_track_limits'):
        station.set_track_limits(track_limits(after))
    tracer = (('be_tracer_runs_max', TRACER_RUNS_MAX), ('be_tracer_keep_days', TRACER_DAYS),
              ('be_tracer_ways_max', TRACER_WAYS_MAX))
    limits = tuple(after.get(k, d) for k, d in tracer)
    if limits != tuple(before.get(k, d) for k, d in tracer) and hasattr(station, 'set_tracer_limits'):
        station.set_tracer_limits(*limits)
    if srv_changed and hasattr(station, 'srv_apply'):
        try:
            station.srv_apply()
        except Exception as ex:     # noqa: BLE001 - as the settings tab: the rest of the save goes on
            from cfg.logger_config import logger
            logger.error(f'APRS server: apply failed: {ex!r}')


def _from_net(cfg, ais: dict, areas: dict):
    """ SECURITY>KOORDINATION-461 S1: from the net the client's copy carries the redact mark '***' (leaks.REDACTED)
    where the core gave it a secret or an address (ais_pass, ais_host, the server's secret, bind ...). As with
    cfg.set (KOORDINATION>CORE-135): the mark means unchanged, the stored value stays. A mark without a stored value:
    refused before anything is written. Local clients: as they are """
    from core.ui_port.commands import current_origin
    if current_origin() != 'net':
        return ais, areas
    from core.ui_port.cfg_port import RedactedLeft, _keep_redacted
    getters = {'aprs_digi': cfg.get_CFG_aprs_digi, 'aprs_igate': cfg.get_CFG_aprs_igate,
               'aprs_srv': cfg.get_CFG_aprs_srv}
    try:
        ais = _keep_redacted(dict(ais), cfg.get_CFG_aprs_ais(), 'aprs_ais')
        areas = {area: _keep_redacted(value, getters[area](), area) for area, value in areas.items()}
    except RedactedLeft as ex:
        raise JobFailed(f'{type(ex).__name__}: {ex}') from None
    return ais, areas


@command('aprs.settings_save', role='admin', local_only=True,
         args={'ais': dict, 'areas': (dict, {}), 'reinit': (bool, False)})
def _settings_save(core, ais, areas, reinit):
    """ the APRS settings window's 'Save', in the order of before: the station's runtime state is saved into the
    config first (save_conf_to_file), then the keys the tabs changed (ais) are written over it, aprs_digi /
    aprs_igate / aprs_srv (areas) replaced, the limits applied at once, and with reinit the station restarts its
    beacons, IGate and tracer (APRSmain.reinit) """
    from cfg.popt_config import POPT_CFG
    unknown = sorted(set(areas) - set(SETTINGS_AREAS))
    if unknown:
        raise ValueError(f"areas: unknown {', '.join(unknown)}")
    if any(not isinstance(v, dict) for v in areas.values()):
        raise ValueError('areas: every value is a dict')
    station = _ais_or_fail(core)
    ais, areas = _from_net(POPT_CFG, ais, areas)
    station.save_conf_to_file()
    before = POPT_CFG.get_CFG_aprs_ais()
    after = dict(before)
    after.update(ais)
    if after != before:
        POPT_CFG.set_CFG_aprs_ais(after)
    setters = {'aprs_digi': POPT_CFG.set_CFG_aprs_digi, 'aprs_igate': POPT_CFG.set_CFG_aprs_igate,
               'aprs_srv': POPT_CFG.set_CFG_aprs_srv}
    for area, value in areas.items():
        setters[area](value)
    POPT_CFG.request_save()         # background writer (R28 S1)
    _apply_live(station, before, after, 'aprs_srv' in areas)
    if reinit:
        station.reinit()


@query('aprs.srv_status', role='operator', local_only=True)
def _srv_status(core):
    """ the built-in APRS server: {running, problem (a code such as 'bind'), clients, exposure}; without APRS not
    running. exposure (R63, system schema): 'local' (only this computer), 'private' (private networks only),
    'public', '' while it does not run - as the running server set it at its start (aprs_server status():
    public, loopback). Only these fields (CORE>APRS-11): no host, port or passcode ever in an
    operator answer """
    ais = _ais(core)
    fnc = getattr(ais, 'srv_status', None)
    state = dict(fnc() if callable(fnc) else {})
    problem = str(state.get('problem') or '')
    running = bool(state.get('running'))
    return {'running': running,
            'problem': problem if re.fullmatch(r'[a-z_]{1,32}', problem) else ('error' if problem else ''),
            'clients': int(state.get('clients') or 0),
            'exposure': _srv_exposure(state) if running else ''}


def _srv_exposure(state) -> str:
    """ from what the running server set at its start (public, loopback), never from the config: a config change
    without restart must not show 'local' while it listens on the LAN; without 'loopback': 'private' """
    if state.get('public'):
        return 'public'
    return 'local' if state.get('loopback') is True else 'private'


# ------------------------------------------------------------------ monitor window (Fern-GUI S2 order 5)
# The packets themselves still reach the window over the local events (aprs_monitor / aprs_tree / aprs_tab,
# closed for clients until U8d); these queries fill it on opening and answer what it looks up on a click.
def _list(fnc) -> list:
    try:
        return list(fnc())
    except Exception:       # noqa: BLE001 - APRS stopping: nothing to show
        return []


@query('aprs.rx_buffer', role='operator', args={'offset': (int, 0)}, local_only=True)
def _rx_buffer(core, offset=0):
    """ the monitor's RX buffer, oldest first, packed (monitor text on opening and after a filter change); None
    without APRS. One page from offset (R75) """
    ais = _ais(core)
    if ais is None:
        return None
    return _page(_list(lambda: ais.ais_rx_buff), offset, _packed)


@query('aprs.mon_tables', role='operator', args={'offset': (int, 0)}, local_only=True)
def _mon_tables(core, offset=0):
    """ the station and object tables on opening: {nodes, objects} (their entries), packed; one page from
    offset (R75) """
    ais = _ais(core)
    nodes = getattr(ais, 'get_node_tab', None)
    objects = getattr(ais, 'get_obj_tab', None)
    return _page_parts({'nodes': list(dict(nodes()).values()) if callable(nodes) else [],
                        'objects': list(dict(objects()).values()) if callable(objects) else []}, offset, _packed)


@query('aprs.rx_packets', role='operator', args={'call': str}, local_only=True)
def _rx_packets(core, call):
    """ the packets of one sender in the RX buffer, oldest first, packed (detail view: newest packet of a
    station row, the same packet seen again) """
    ais = _ais(core)
    if ais is None or not call:
        return []
    return _packed([p for p in _list(lambda: ais.ais_rx_buff) if isinstance(p, dict) and p.get('from') == call])


@query('aprs.decisions', role='operator', args={'text': str}, local_only=True)
def _decisions(core, text):
    """ what the own IGate / digi decided for this RAW line (text): {'igate': [[epoch, code, detail] ...],
    'digi': [...]}, {} without APRS """
    fnc = getattr(_ais(core), 'get_decisions', None)
    return fnc(text) if callable(fnc) else {}


@query('aprs.filter_limited', role='operator', args={'text': str}, local_only=True)
def _filter_limited(core, text):
    """ settings tab APRS-IS: does this login filter limit the feed enough for the network inventory
    (aprs_inventory.is_filter_limited)? None if the inventory catalogue has no APRS-IS limits """
    from ax25aprs.aprs_inventory import is_filter_limited
    try:
        return bool(is_filter_limited(text))
    except Exception:       # noqa: BLE001 - catalogue without the APRS-IS limits (older inventory)
        return None


MON_TEXT_MAX = 500          # packets per aprs.mon_text (the monitor sends 200)


@query('aprs.mon_text', role='operator', args={'packs': list, 'loc': str}, local_only=True, slow=True)
def _mon_text(core, packs, loc):
    """ the monitor text of each packet (packed like aprs.rx_buffer), in order; '' for one that cannot be
    shown. aprs_dec.format_aprs_f_aprs_mon as the monitor window did before R58: a position also updates the
    sender's USER_DB entry (locator, lat/lon, distance, type) """
    from ax25aprs.aprs_dec import format_aprs_f_aprs_mon
    from UserDB.UserDBmain import USER_DB
    from ax25aprs.aprs_wire import from_wire
    from core.ui_port.streams import unpack
    if len(packs) > MON_TEXT_MAX:
        raise ValueError(f'at most {MON_TEXT_MAX} packets')
    out = []
    for pack in from_wire(unpack(packs)):
        try:
            out.append(format_aprs_f_aprs_mon(pack, loc, dist_fn=USER_DB.get_distance)
                       if isinstance(pack, dict) else '')
        except Exception as ex:     # noqa: BLE001 - one odd packet must not cost the batch
            import logging
            from cfg.log_helpers import log_throttled
            from cfg.logger_config import logger
            log_throttled(logger, logging.WARNING, ('aprs_mon_text', type(ex).__name__),
                          f'APRS monitor text: packet not shown: {ex!r}')
            out.append('')
    return out


@query('aprs.read_marks', role='operator', local_only=True)
def _read_marks(core):
    """ the read marks of the messages (aprs_read_marks.READ_MARKS): {'since': ts, 'until': [[own, peer, ts]]} """
    from ax25aprs.aprs_read_marks import READ_MARKS
    return READ_MARKS.to_plain()


@command('aprs.read_mark', role='operator', local_only=True, args={'own': str, 'peer': str, 'ts': (float, 0.0)})
def _read_mark(core, own, peer, ts):
    """ conversation (own, peer) is read up to ts (0: now) - the message window showed it """
    from ax25aprs.aprs_read_marks import READ_MARKS
    if not own or not peer:
        raise ValueError('own and peer needed')
    READ_MARKS.mark((own, peer), ts or None)


@query('aprs.mon_stats', role='operator', local_only=True)
def _mon_stats(core):
    """ the analysis tab: {'10m' / '1h' / 'start': the counters of that window, 'errors': the parse errors},
    None without APRS """
    stats = getattr(_ais(core), 'mon_stats', None)
    if stats is None:
        return None
    from ax25aprs.aprs_mon_stats import WINDOWS
    out = {window: stats.snapshot(window) for window in WINDOWS}
    out['errors'] = stats.parse_errors()
    return out


@query('aprs.telemetry', role='operator', local_only=True)
def _telemetry(core):
    """ the telemetry tab: {stations (newest first), reports {call: [...]}, definitions {call: ...}}, None
    without APRS """
    store = getattr(_ais(core), 'telemetry', None)
    if store is None:
        return None
    stations = store.stations()
    return {'stations': stations, 'reports': {s['call']: store.reports(s['call']) for s in stations},
            'definitions': store.defs_snapshot()}


@query('aprs.digi_mon', role='operator', local_only=True)
def _digi_mon(core):
    """ the digi's monitor buffer (DIGI tab), packed """
    fnc = getattr(_ais(core), 'get_digi_mon', None)
    return _packed(_list(fnc)) if callable(fnc) else []


@query('aprs.igate_mon', role='operator', local_only=True)
def _igate_mon(core):
    """ the own IGate's monitor buffer (IGate tab), packed """
    fnc = getattr(_ais(core), 'get_igate_mon', None)
    return _packed(_list(fnc)) if callable(fnc) else []


@query('aprs.igates', role='operator', local_only=True)
def _igates(core):
    """ the IGate status table {call: entry}, packed """
    fnc = getattr(_ais(core), 'get_igates_tab', None)
    return _packed({str(k): v for k, v in dict(fnc()).items()}) if callable(fnc) else {}


@query('aprs.igate', role='operator', args={'call': str}, local_only=True)
def _igate(core, call):
    """ one entry of the IGate status table (after its event), packed; {} if unknown """
    fnc = getattr(_ais(core), 'get_igates_tab', None)
    return _packed(dict(fnc()).get(call) or {}) if callable(fnc) else {}


@query('aprs.userdb_typ', role='operator', args={'call': str}, local_only=True)
def _userdb_typ(core, call):
    """ the station type of the user DB (BBS / NODE / SYSOP ...; map icon), '' if unknown """
    getter = getattr(core, 'get_userDB', None)
    db = getter() if callable(getter) else None
    fnc = getattr(db, 'get_typ', None)
    return str(fnc(call) or '') if callable(fnc) else ''


@command('aprs.rx_buffer_delete', role='operator', local_only=True)
def _rx_buffer_delete(core):
    """ empty the monitor's RX buffer (button 'delete' of the monitor; nothing is sent) """
    station = _ais_or_fail(core)
    station.del_ais_rx_buff()


# ------------------------------------------------------------------ WX window (Fern-GUI S2 order 5)
# Table and graphs come from the statistics hub (stats.cached of DEV-Statistik); deleting the stored WX packets is
# APRS's own (KOORDINATION>APRS-47).
WX_CALL_MAX = 16


def _wx_db(core, method: str):
    getter = getattr(core, 'get_database', None)
    db = getter() if callable(getter) else None
    fnc = getattr(db, method, None)
    if not callable(fnc):
        raise JobFailed('no database')
    return fnc


@command('aprs.wx_delete_call', role='admin', local_only=True, slow=True, args={'call': str})
def _wx_delete_call(core, call):
    """ delete the stored WX packets of one station (WX window, row menu); runs in the worker thread """
    call = str(call or '').strip()
    if not call or len(call) > WX_CALL_MAX:
        raise ValueError(f'call 1..{WX_CALL_MAX} characters')
    _wx_db(core, 'aprsWX_delete_call')(call)


@command('aprs.wx_delete_all', role='admin', local_only=True, slow=True, key='')
def _wx_delete_all(core):
    """ delete all stored WX packets (WX window, 'delete all'); runs in the worker thread """
    _wx_db(core, 'aprsWX_delete_data')()


# CSV export (KOORDINATION>APRS-48): the core makes the CSV text, the window writes the file the user chose. A slow
# query with a result (KOORDINATION>CORE-94, 896b055db: at most 192 KiB in the wire form), so the rows come in pages;
# the series of one export is kept a short while, so the pages do not ask the DB again.
WX_EXPORT_METRICS = ('wx_temp', 'wx_pressure', 'wx_humidity', 'wx_wind', 'wx_gust', 'wx_wind_dir',
                     'wx_rain_1h', 'wx_rain_24h', 'wx_rain_day', 'wx_lum')     # = gui/aprs/wx_view_model.SERIES_METRICS
WX_EXPORT_LIMIT_MAX = 1000      # rows of one page (worst row ~120 bytes, JSON-escaped line ends included)
WX_EXPORT_KEEP_S = 120.0
_wx_series = {}                 # (call, start, end, resolution) -> (monotonic time, SeriesSet)


def _slow_query(name, role, args):
    """ @query(..., slow=True) where the core has slow queries (from R54); before that the name is not registered
    (the window keeps its direct path, gui/guiMain/ui_access.has_query) """
    import inspect
    if 'slow' not in inspect.signature(query).parameters:
        return lambda fnc: fnc
    return query(name, role=role, local_only=True, slow=True, args=args)


def _wx_export_series(core, call, start, end, resolution):
    key = (call, start, end, resolution)
    now = time.monotonic()
    for old in [k for k, (stamp, _s) in _wx_series.items() if now - stamp > WX_EXPORT_KEEP_S]:
        _wx_series.pop(old, None)
    kept = _wx_series.get(key)
    if kept is not None:
        return kept[1]
    getter = getattr(core, 'get_statistics', None)
    hub = getter() if callable(getter) else None
    if hub is None:
        raise JobFailed('no statistics')
    from core.statistics.types import Query
    data = hub.series('aprs', Query(list(WX_EXPORT_METRICS), start, end, resolution, [call]))
    if data is None:
        raise JobFailed('no WX data')
    while len(_wx_series) >= 4:
        _wx_series.pop(next(iter(_wx_series)))
    _wx_series[key] = (now, data)
    return data


@_slow_query('aprs.wx_export', role='operator',
             args={'call': str, 'start': float, 'end': float, 'resolution': (str, 'auto'), 'offset': (int, 0),
                   'limit': (int, WX_EXPORT_LIMIT_MAX)})
def _wx_export(core, call, start, end, resolution='auto', offset=0, limit=WX_EXPORT_LIMIT_MAX):
    """ CSV of the WX series of one station (as the hub's export, dialect rfc4180), one page of rows:
    {'csv': text (the header only in the first page), 'rows': rows in this page, 'total': all rows} """
    import io
    from core.statistics import csv_export
    from core.statistics.types import SeriesSet
    call = str(call or '').strip()
    if not call or len(call) > WX_CALL_MAX:
        raise ValueError(f'call 1..{WX_CALL_MAX} characters')
    if offset < 0 or not 1 <= limit <= WX_EXPORT_LIMIT_MAX:
        raise ValueError(f'offset >= 0, limit 1..{WX_EXPORT_LIMIT_MAX}')
    data = _wx_export_series(core, call, float(start), float(end), str(resolution or 'auto'))
    buckets = list(data.buckets)[offset:offset + limit]
    page = SeriesSet(data.resolution, buckets, source=data.source,
                     series=[dataclasses.replace(s, values=list(s.values)[offset:offset + limit]) for s in data.series])
    buf = io.StringIO()
    csv_export.write(buf, page)
    text = buf.getvalue()
    if offset:
        text = text.split('\r\n', 1)[1] if '\r\n' in text else ''        # the header only once
    return {'csv': text, 'rows': len(buckets), 'total': len(data.buckets)}


# ------------------------------------------------------------------ own bulletins (N128, aprs_bulletins.md 7.3)
def _bln(core):
    service = getattr(_ais_or_fail(core), 'bln', None)
    if service is None:
        raise JobFailed('bulletins not available')
    return service


def _bln_call(fnc, *args):
    from ax25aprs.aprs_bln_tx import BlnError
    try:
        return fnc(*args)
    except BlnError as ex:
        raise JobFailed(f'bulletin: {ex}')


@query('aprs.bln_tx_list', role='operator', local_only=True)
def _bln_tx_list(core):
    """ own bulletins: [{kind 'sysop'|'user', call ('' for sysop lines), id, group, text, ports [int], active,
    left_s (seconds of lifetime left, 0 when inactive)}]; [] while APRS is not running """
    service = getattr(_ais(core), 'bln', None)
    return service.tx_list() if service is not None else []


@command('aprs.bln_tx_set', role='operator', args={'lines': list}, local_only=True, key='', result=True)
def _bln_tx_set(core, lines):
    """ the whole list of sysop lines [{id, group, text, ports, interval_min, duration_min, active}], checked in
    the core (3.1, 3.2, 4.1, RF ports only, at most 10 active); a bad line refuses the whole list """
    return {'lines': _bln_call(_bln(core).sysop_set, lines)}


@command('aprs.bln_tx_start', role='operator', args={'id': str}, local_only=True, key='')
def _bln_tx_start(core, id):        # noqa: A002 - the name of the argument
    """ switches a sysop line on ('3', '2CLUB', 'A'); its lifetime counts from now """
    _bln_call(_bln(core).sysop_line_active, id, True)


@command('aprs.bln_tx_stop', role='operator', args={'id': str, 'call': (str, '')}, local_only=True, key='')
def _bln_tx_stop(core, id, call=''):     # noqa: A002
    """ stops a line: call '' = the sysop line, else the user line of that call """
    service = _bln(core)
    if call:
        from ax25aprs.aprs_bln_tx import parse_id
        bid, group = _bln_call(parse_id, id)
        _bln_call(service.sysop_stop, call, bid, group)
    else:
        _bln_call(service.sysop_line_active, id, False)


@command('aprs.bln_tx_delete', role='operator', args={'id': str, 'call': (str, '')}, local_only=True, key='')
def _bln_tx_delete(core, id, call=''):   # noqa: A002
    """ deletes a stopped line: call '' = the sysop line, else the user line of that call """
    service = _bln(core)
    if call:
        from ax25aprs.aprs_bln_tx import parse_id
        bid, group = _bln_call(parse_id, id)
        _bln_call(service.sysop_delete, call, bid, group)
    else:
        _bln_call(service.sysop_line_delete, id)
